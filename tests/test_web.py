"""Real TLS and boot-file writes on loopback, with simulated NetworkManager and journal."""
import asyncio
import base64
from http.client import HTTPSConnection
from ipaddress import IPv4Interface
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import threading
from unittest.mock import AsyncMock, Mock

import pytest

from tftpush import web

SECRET = "example-access-code"
CONF = f"WEB_PASSWORD={SECRET}\nWIFI_PASSWORD=super-private\nWIFI2_PASSWORD=phone-secret\n"


@pytest.mark.parametrize("profile", [
    "", "bmw-carplay-wifi2:802-11-wireless:activated:wlan0",
    "bmw-carplay-wifi:802-11-wireless:activating:wlan0",
    "bmw-carplay-wifi:802-3-ethernet:activated:eth0",
    "Wi-Fi Direct:p2p:activated:p2p-wlan0-0",
])
def test_no_other_network(monkeypatch, profile):
    monkeypatch.setattr(web, "command", Mock(return_value=profile))
    assert web.home_address() is None


def test_home_ip_and_lease_loss(monkeypatch):
    active = "other:ethernet:activated:eth0\nbmw-carplay-wifi:802-11-wireless:activated:wlan1"
    cmd = Mock(side_effect=[active, "2: wlan1 inet 192.0.2.15/24 brd 192.0.2.255",
                            active, "", active, "bad", active, OSError()])
    monkeypatch.setattr(web, "command", cmd)
    assert web.home_address() == ("wlan1", IPv4Interface("192.0.2.15/24"))
    assert "wlan1" in cmd.call_args.args
    for _ in range(3):
        assert web.home_address() is None


def test_password_must_be_separate_and_explicit(monkeypatch, tmp_path):
    path = tmp_path / "boot"
    monkeypatch.setattr(web, "CONFIG", path)
    network = Mock(return_value=None)
    monkeypatch.setattr(web, "home_address", network)
    for val in ["", "abc", "super-private", "phone-secret", "👀" * 14, "a" * 129]:
        path.write_text(CONF + f"WEB_PASSWORD={val}\n")
        web.main()
    network.assert_not_called()
    path.write_text(CONF)
    web.main()
    network.assert_called_once()


def test_edit_keeps_unchanged_bytes_and_daemon_can_read_it():
    raw = b'\xef\xbb\xbfZoom=small\r\n# My box\r\n zoom ="normal"\r\nWIFI_PASSWORD=a=b#c'
    assert web.edit(raw, {"ZOOM": "normal"}) == raw
    updated = web.edit(raw, {"ZOOM": "large", "BT_NAME": "Ride", "CARPLAY_NIGHT": "auto",
                            "LOCATION": "51,-0.1"})
    assert updated.startswith(raw.replace(b'"normal"', b'large') + b"\r\nBT_NAME=Ride\r\n")
    assert web.parse_config(updated.decode())["ZOOM"] == "large"
    assert web.edit(b"ZOOM=small", {"ZOOM": "large"}) == b"ZOOM=large"
    assert web.edit(b"", {"RTC": "off"}) == b"RTC=off\n"


@pytest.mark.parametrize("changes", [
    {"WIFI_PASSWORD": "new"}, {"WEB_PASSWORD": "attempt"}, {"CARPLAY_AUDIO_CMD": "ignored"},
    {"ZOOM": "tiny"}, {"BT_NAME": "test\nNEW=1"}, {"BT_NAME": ""}, {"BT_NAME": '"bad"'},
    {"PAIRING_WINDOW": -1}, {"PAIRING_WINDOW": "100000"}, {"CARPLAY_STALE": "1.2"},
    {"LOCATION": "91,30"}, {"CARPLAY_NIGHT": "auto"}, {"LOCATION": ""}, [], None,
])
def test_reject_bad_edits(changes):
    initial = b"CARPLAY_NIGHT=auto\nLOCATION=50,3\n" if changes == {"LOCATION": ""} else b""
    with pytest.raises(ValueError):
        web.edit(initial, changes)


def test_atomic_save_failure_and_race(monkeypatch, tmp_path):
    path = tmp_path / "boot"
    path.write_bytes(b"ZOOM=large")
    with pytest.raises(FileExistsError):
        web.save(path, b"ZOOM=normal", {"ZOOM": "small"})
    monkeypatch.setattr(web.os, "replace", Mock(side_effect=OSError("read-only")))
    with pytest.raises(OSError):
        web.save(path, path.read_bytes(), {"ZOOM": "small"})
    assert path.read_bytes() == b"ZOOM=large" and list(tmp_path.iterdir()) == [path]
    assert web.save(path, b"ZOOM=large", {}) == b"ZOOM=large"


def test_journal_levels_bad_records_and_secrets(monkeypatch):
    cfg = web.parse_config(CONF)
    def entry(message, priority=6):
        return json.dumps(dict(MESSAGE=message, PRIORITY=str(priority), __REALTIME_TIMESTAMP="1000000"))
    lines = ["invalid", "{}", entry([1, 2]), entry("tftpush INFO ready"), entry("network", 4),
             entry("tftpush.auto WARNING " + SECRET + " super-private phone-secret"),
             entry("tftpush ERROR PIN 9182"), entry("tftpush-update: BAD SIGNATURE"),
             entry("USB lost", 3), entry("tftpush.auto CRITICAL " + "x" * 999)]
    cmd = Mock(side_effect=["\n".join(lines), "\n".join(lines * 6), OSError()])
    monkeypatch.setattr(web, "command", cmd)
    events = web.recent_errors(cfg)
    assert [e["level"] for e in events] == ["WARNING", "WARNING", "ERROR", "ERROR", "ERROR", "CRITICAL"]
    assert events[1]["message"] == "[hidden] [hidden] [hidden]"
    assert "9182" not in str(events) and len(events[-1]["message"]) == 360
    assert len(web.recent_errors(cfg)) == 20
    assert web.recent_errors(cfg) is None


@pytest.fixture
def client(tmp_path, monkeypatch):
    if not shutil.which("openssl") or not hasattr(socket, "SO_BINDTODEVICE"):
        pytest.skip("requires Linux with openssl")
    path = tmp_path / "settings"
    path.write_text(CONF)
    monkeypatch.setattr(web, "REBOOT_MARKER", tmp_path / "reboot-required")
    monkeypatch.setattr(web, "CONFIG", path)
    monkeypatch.setattr(web, "command", Mock(return_value=""))
    monkeypatch.setattr(web.backgrounds, "PHOTO", tmp_path / "background.jpg")
    monkeypatch.setattr(web.web_health, "HWMON", tmp_path / "hwmon")
    monkeypatch.setattr(web.web_health.thermal, "POWER_SAMPLE", tmp_path / "power")
    monkeypatch.setattr(web.web_health.thermal, "THROTTLED_PATH", tmp_path / "firmware")
    monkeypatch.setattr(web.wifi, "SYS_NET", tmp_path / "net")
    web.wifi.SYS_NET.mkdir()
    monkeypatch.setattr(web, "UPDATE_LOCK", tmp_path / "update-lock")
    monkeypatch.setattr(web.Bluez, "connect", AsyncMock(side_effect=OSError("no adapter")))
    home = ("lo", IPv4Interface("127.0.0.1/8"))
    monkeypatch.setattr(web, "home_address", lambda: home)
    web.tls_context(tmp_path, str(home[1].ip))
    tls = web.tls_context(tmp_path, str(home[1].ip))
    context = ssl.create_default_context(cafile=str(tmp_path / "cert.pem"))
    with web.WebServer(home, tls, 0) as server:
        assert server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16) == b"lo\0"
        assert server.verify_request(None, ("127.0.0.5", 8080))
        assert not server.verify_request(None, ("192.0.2.50", 8080))
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()

        def request(url="/api", body=None, **headers):
            conn = HTTPSConnection(server.host, context=context, timeout=4)
            defaults = {"Authorization": "Basic " + base64.b64encode(f"pi:{SECRET}".encode()).decode(),
                        "Origin": "https://" + server.host, "Content-Type": "application/json"}
            data = json.dumps(body) if body is not None and not isinstance(body, str) else body
            conn.request("GET" if data is None else "POST", url, data, defaults | headers)
            reply = conn.getresponse()
            content = reply.read()
            conn.close()
            assert reply.getheader("Cache-Control") == "no-store"
            assert not any(x.encode() in content for x in [SECRET, "super-private", "phone-secret"])
            return reply.status, content
        request.url = "https://" + server.host
        try:
            yield request
        finally:
            server.shutdown()
            thread.join(5)


def test_authenticated_page_and_network_change(client, monkeypatch):
    for resource in ["/", "/api", "/clock", "/health", "/errors", "/web.js", "/web.css", "/logo.png", "/sunset.jpg", "/mobile.jpg"]:
        assert client(resource, Authorization="")[0] == 401
        status, content = client(resource)
        assert status == 200 and content
        if resource == "/":
            assert b"Pi CarPlay" in content
    assert client("/other")[0] == 404
    assert client(Host="not-the-pi")[0] == 403
    monkeypatch.setattr(web, "home_address", lambda: None)
    assert client()[0] == 403


def test_authenticated_save_reload_and_reject_stale_tabs(client):
    data = json.loads(client()[1])
    assert set(data["settings"]) == set(web.FIELDS)
    request = dict(revision=data["revision"], changes={"ZOOM": "large", "PAIRING_WINDOW": "60"})
    assert client(body=request, Origin="https://other.invalid")[0] == 403
    assert client(body=request, **{"Content-Type": "text/plain"})[0] == 403
    assert client(body=request, Authorization="")[0] == 401
    assert client(body=request | {"changes": {"ZOOM": "invalid"}})[0] == 400
    for invalid in ["[", [], "x" * 4100]:
        assert client(body=invalid)[0] == 400
    assert web.CONFIG.read_text() == CONF
    status, saved = client(body=request)
    assert status == 200
    new = json.loads(client()[1])
    assert new["revision"] == json.loads(saved)["revision"] != data["revision"]
    assert new["settings"]["ZOOM"] == "large"
    assert client(body=request)[0] == 409
    assert web.CONFIG.read_text() == CONF + "ZOOM=large\nPAIRING_WINDOW=60\n"
    web.CONFIG.unlink()
    assert client()[0] == 503


def test_dispatcher_follows_home_connections_only(tmp_path):
    hook = Path(__file__).resolve().parents[1] / "image/rootfs/etc/NetworkManager/dispatcher.d/91-tftpush-web"
    stub = tmp_path / "systemctl"
    stub.write_text('#!/bin/sh\necho "$@"\n')
    stub.chmod(0o755)

    def dispatch(event, name="bmw-carplay-wifi"):
        return subprocess.check_output([hook, "wlan0", event], text=True,
                                       env=dict(PATH=str(tmp_path), CONNECTION_ID=name)).strip()

    assert dispatch("up", "bmw-carplay-wifi2") == dispatch("dns-change") == ""
    assert dispatch("dhcp4-change") == dispatch("up") == "restart --no-block tftpush-web.service"
    assert dispatch("down") == "stop --no-block tftpush-web.service"


def test_service_starts_on_home_address_only(tmp_path, monkeypatch):
    path = tmp_path / "settings"
    path.write_text(CONF)
    monkeypatch.setattr(web, "CONFIG", path)
    home = ("wlan0", IPv4Interface("192.0.2.5/24"))
    monkeypatch.setattr(web, "home_address", lambda: home)
    tls = Mock()
    monkeypatch.setattr(web, "tls_context", tls)
    from unittest.mock import MagicMock
    server = MagicMock()
    monkeypatch.setattr(web, "WebServer", server)
    web.main()
    tls.assert_called_once_with(web.STATE, str(home[1].ip))
    server.assert_called_once_with(home, tls.return_value)
    server.return_value.__enter__.return_value.serve_forever.assert_called_once()


def test_web_in_update_package(tmp_path):
    import tarfile
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["bash", root / "tools/make-update-pkg.sh", tmp_path], check=True)
    with tarfile.open(tmp_path / "auto-update.pkg") as pkg:
        for suffix in ["html", "css", "js", "py"]:
            asset = f"tftpush/web.{suffix}"
            assert pkg.extractfile(f"./app/{asset}").read() == (root / asset).read_bytes()
        assert pkg.extractfile("./app/tftpush/web_health.py").read() == (root / "tftpush/web_health.py").read_bytes()
        for name in ("backgrounds.py", "rides.py", "bike_shutdown.py"):
            assert pkg.extractfile("./app/tftpush/" + name).read() == (root / "tftpush" / name).read_bytes()
        units = "./rootfs/etc/systemd/system/"
        assert b"CAP_SYS_TIME" not in pkg.extractfile(units + "tftpush-web.service").read()
        helper = pkg.extractfile(units + "tftpush-clock@.service").read()
        assert b"CapabilityBoundingSet=CAP_SYS_TIME" in helper
        assert b"ExecStart=/usr/bin/date --utc --set=@%i" in helper
        hook = pkg.getmember("./rootfs/etc/NetworkManager/dispatcher.d/91-tftpush-web")
        assert hook.mode & 0o111 == 0o111
        assert not any("bmw-carplay.txt" in f for f in pkg.getnames())


def test_network_command_output_and_address_filter(monkeypatch, tmp_path):
    for name, response in [
        ("nmcli", "bmw-carplay-wifi:802-11-wireless:activated:wlan0"),
        ("ip", "2: wlan0 inet 0.0.0.0/32\n2: wlan0 inet 192.0.2.50/24"),
    ]:
        tool = tmp_path / name
        tool.write_text("#!/bin/sh\necho '" + response + "'\n")
        tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert web.home_address() == ("wlan0", IPv4Interface("192.0.2.50/24"))


def reboot_data(client):
    return {"revision": json.loads(client()[1])["revision"], "confirm": "reboot"}


def clock_data(client):
    return {"revision": json.loads(client()[1])["revision"], "confirm": "sync-time", "unix_ms": 1800000000007}


def test_read_clock_and_sync_without_changing_config(client, monkeypatch):
    from types import SimpleNamespace

    # Simulate 250 ms checking the radios, then 40 ms to run the helper.
    monotonic = Mock(side_effect=[0, 250_000_000, 290_000_000])
    monkeypatch.setattr(web, "clock_ms", Mock(side_effect=[1600000000000, 1800000000297, 1800000000297]))
    assert json.loads(client("/clock")[1]) == {"unix_ms": 1600000000000}
    web.command.assert_not_called()
    web.Bluez.connect.assert_not_called()
    data = clock_data(client)
    monkeypatch.setattr(web, "time", SimpleNamespace(monotonic_ns=monotonic))
    monkeypatch.setattr(web, "bike_idle", AsyncMock(return_value=True))
    status, response = client("/clock", data)
    assert status == 200 and json.loads(response) == {"unix_ms": 1800000000297}
    web.command.assert_called_once_with("systemctl", "start", "tftpush-clock@1800000000.257.service")
    assert web.CONFIG.read_text() == CONF


def test_sync_requires_current_authenticated_confirmation(client):
    data = clock_data(client)
    assert client("/clock", data, Authorization="")[0] == 401
    assert client("/clock", data, Origin="https://other.invalid")[0] == 403
    assert client("/clock", data, **{"Content-Type": "text/plain"})[0] == 403
    assert client("/clock", data | {"revision": "old"})[0] == 409
    assert client("/clock", data | {"confirm": "reboot"})[0] == 400
    assert client("/clock", data | {"changes": {"ZOOM": "large"}})[0] == 400
    for invalid in [None, False, -1, 1800000000, 4102444800000, 1800000000000.5, "1800000000000", []]:
        assert client("/clock", data | {"unix_ms": invalid})[0] == 400
    web.command.assert_not_called()
    web.Bluez.connect.assert_not_called()


def test_sync_does_not_report_success_on_helper_failure_or_wrong_time(client, monkeypatch):
    monkeypatch.setattr(web, "bike_idle", AsyncMock(return_value=True))
    monkeypatch.setattr(web, "clock_ms", lambda: 1600000000000)
    web.command.side_effect = [subprocess.CalledProcessError(1, "systemctl"), ""]
    data = clock_data(client)
    assert client("/clock", data)[0] == 503
    assert client("/clock", data)[0] == 503
    assert web.CONFIG.read_text() == CONF


def test_reboot_requires_current_authenticated_confirmation(client):
    data = reboot_data(client)
    assert client("/reboot")[0] == 404
    assert client("/reboot", data, Authorization="")[0] == 401
    assert client("/reboot", data, Origin="https://other.invalid")[0] == 403
    assert client("/reboot", data, **{"Content-Type": "text/plain"})[0] == 403
    assert client("/reboot", data | {"revision": "old"})[0] == 409
    assert client("/reboot", {"revision": data["revision"]})[0] == 400
    assert client("/reboot", data | {"confirm": False})[0] == 400
    assert client("/reboot", data | {"changes": {"ZOOM": "large"}})[0] == 400
    web.Bluez.connect.assert_not_called()
    web.command.assert_not_called()
    assert web.CONFIG.read_text() == CONF


@pytest.mark.parametrize("connection", ["p2p", "usb", "bluetooth", "unavailable", "updating"])
@pytest.mark.parametrize("endpoint", ["/clock", "/reboot", "/shutdown"])
def test_device_action_blocked_while_busy_or_unknown(client, connection, endpoint):
    import fcntl

    data = clock_data(client) if endpoint == "/clock" else reboot_data(client) | {"confirm": endpoint[1:]}
    if connection == "p2p":
        (web.wifi.SYS_NET / "p2p-wlan1-0").mkdir()
    if connection == "usb":
        (web.wifi.SYS_NET / "wlan1/wireless").mkdir(parents=True)
        (web.wifi.SYS_NET / "wlan1/operstate").write_text("up\n")
    if connection in ("bluetooth", "updating"):
        bluez = Mock(adapter_path="/adapter", objects=AsyncMock(return_value={
            "/adapter": {}, "/bike": {"org.bluez.Device1": {"Connected": Mock(value=connection == "bluetooth")}}
        }))
        web.Bluez.connect.side_effect = None
        web.Bluez.connect.return_value = bluez
    with web.UPDATE_LOCK.open("wb") as lock:
        if connection == "updating":
            fcntl.flock(lock, fcntl.LOCK_EX)
        status, response = client(endpoint, data)
    assert status == (503 if connection == "unavailable" else 409)
    assert json.loads(response)["error"]
    web.command.assert_not_called()
    if connection in ("bluetooth", "updating"):
        bluez.bus.disconnect.assert_called_once()
    if connection in ("usb", "p2p"):
        web.Bluez.connect.assert_not_called()


def test_reboot_can_retry_on_failure_and_only_queues_once(client):
    bluez = Mock(adapter_path="/adapter", objects=AsyncMock(return_value={"/adapter": {}}))
    web.Bluez.connect.side_effect = None
    web.Bluez.connect.return_value = bluez
    data = reboot_data(client)
    web.command.side_effect = [OSError("unavailable"), ""]
    assert client("/reboot", data)[0] == 503
    web.UPDATE_LOCK.touch()
    assert client("/reboot", data)[0] == 202
    assert client("/clock", clock_data(client))[0] == 409
    assert client("/reboot", data)[0] == 409
    assert client("/api", {"revision": data["revision"], "changes": {"ZOOM": "large"}})[0] == 409
    assert web.command.call_count == 2
    web.command.assert_called_with("systemctl", "--no-block", "reboot")
    assert web.CONFIG.read_text() == CONF


def test_web_requests_during_carplay_video_and_keys(client, paired_adapter):
    """Concurrent HTTPS and fake dongle -> decoder -> mySPIN -> fake TFT."""
    pytest.importorskip("av")
    from tftpush import session
    from tftpush.carlinkit import protocol
    from tftpush.carlinkit.fake_dongle import FakeDongle
    from tftpush.carplay import CarPlay, CarPlaySettings
    from tftpush.fake_tft import FakeMySpinTft

    (web.wifi.SYS_NET / "p2p-wlan1-0").mkdir()
    fake = FakeDongle(phone_after=0.05)
    cp = CarPlay(CarPlaySettings(width=320, height=80, fps=30, jpeg_max_bytes=12000),
                 open_transport=lambda: fake)
    cp.dongle.connect_delay = 0.05

    def use_dashboard():
        data = reboot_data(client)
        assert client("/reboot", data)[0] == 409
        assert client("/shutdown", data | {"confirm": "shutdown"})[0] == 409
        assert client("/clock", clock_data(client))[0] == 409
        assert client("/errors")[0] == 200
        assert client("/health")[0] == 200
        assert client("/rides")[0] == 200
        pin = json.loads(client("/pairings")[1])["tfts"][0]["id"]
        changes = {"ZOOM": "large", "TFT_PIN": pin}
        assert client("/api", {"revision": data["revision"], "changes": changes})[0] == 200
        saved = json.loads(client()[1])["settings"]
        assert saved["ZOOM"] == "large" and saved["TFT_PIN"] == pin and saved["PAIRING"] == "off"
        paired_adapter.set_adapter.assert_not_awaited()

    async def run():
        tft = FakeMySpinTft(width=1280, height=480, frames_wanted=16, request_every=0.05,
                            keys=[(21, 1), (12, 1), (12, 2), (14, 4)], max_frame_bytes=12000)
        port = await tft.start()
        tasks = [asyncio.create_task(cp.run())]
        try:
            while not cp.live:
                await asyncio.sleep(0.02)
            tasks.append(asyncio.create_task(session.Session(cp.source, on_key=cp.on_key).run("127.0.0.1", port)))
            while not tft.frames:
                await asyncio.sleep(0.01)
            await asyncio.to_thread(use_dashboard)
            assert cp.live and cp.settings.zoom == "normal" and not tft.done.is_set()
            await tft.done.wait()
            assert len(tft.frames) == 16 and len(set(tft.frames)) >= 5 and tft.dropped == 0
            assert [c for c in fake.commands if 100 <= c < 1000] == [
                protocol.Cmd.LEFT, protocol.Cmd.SELECT_DOWN, protocol.Cmd.SELECT_UP, protocol.Cmd.BACK]
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            tft.close()

    asyncio.run(asyncio.wait_for(run(), 20))
    assert [call.args[:2] for call in web.command.call_args_list] == [
        ("journalctl", "-r"), ("systemctl", "show"), ("busctl", "--auto-start=no"), ("journalctl", "-k"),
        ("journalctl", "-k"), ("journalctl", "-r")]


def test_health_is_read_only_authenticated_and_cached(client, monkeypatch):
    snapshot = Mock(return_value={"service": "Running"})
    monkeypatch.setattr(web.web_health, "snapshot", snapshot)
    assert client("/health", Authorization="")[0] == 401
    assert client("/health", Host="wrong-host")[0] == 403
    assert client("/health", body={})[0] == 403
    snapshot.assert_not_called()
    for _ in range(2):
        assert json.loads(client("/health")[1]) == {"service": "Running"}
    snapshot.assert_called_once()
    monkeypatch.setattr(web, "home_address", lambda: None)
    assert client("/health")[0] == 403
    assert web.CONFIG.read_text() == CONF


def test_parallel_page_load_rechecks_home_without_overlapping_nmcli(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import time

    network = web.home_address
    busy = threading.Lock()

    def limited_network():
        # Simulate a Pi unable to launch another nmcli under the web unit's
        # task limit. Subsequent requests must still notice a network change.
        if not busy.acquire(blocking=False):
            return None
        try:
            time.sleep(0.04)
            return network()
        finally:
            busy.release()

    probe = Mock(side_effect=limited_network)
    monkeypatch.setattr(web, "home_address", probe)
    urls = ["/web.css", "/web.js", "/health", "/api", "/errors"]
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        statuses = [reply[0] for reply in pool.map(client, urls)]
    assert statuses == [200] * len(urls)
    assert probe.call_count == len(urls)
    probe.side_effect = lambda: None
    assert client("/health")[0] == 403


@pytest.fixture
def paired_adapter(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "REMEMBERED", tmp_path / "tft-address")
    adapter = AsyncMock(bus=Mock())
    adapter.owner.return_value = ":1.2"
    adapter.paired.return_value = [
        ("/bike", "AA:BB:CC:DD:EE:FF", "BMW Motorrad 123", True),
        ("/bike2", "10:20:30:40:50:60", "ICC 42", True),
        ("/phone", "11:22:33:44:55:66", "Personal phone", True),
    ]
    monkeypatch.setattr(web.Bluez, "connect", AsyncMock(return_value=adapter))
    return adapter


def test_pin_and_unpin_existing_bond_only_on_save(client, paired_adapter):
    raw = (CONF + "# Bike\nTFT_ADDR=\nPAIRING=auto\n").replace("\n", "\r\n").encode()
    web.CONFIG.write_bytes(raw)
    assert client("/pairings", Authorization="")[0] == 401
    assert client("/pairings", Host="another")[0] == 403
    old = json.loads(client()[1])
    assert old["settings"]["TFT_PIN"] == ""
    paired_adapter.paired.assert_not_awaited()
    status, result = client("/pairings")
    tfts = json.loads(result)["tfts"]
    assert status == 200 and [t["suffix"] for t in tfts] == ["EE:FF", "50:60"]
    assert not any(value in result for value in [b"AA:BB", b"Motorrad", b"Personal", b"phone", b"55:66"])
    assert web.CONFIG.read_bytes() == raw
    pin = tfts[0]["id"]
    body = {"revision": old["revision"], "changes": {"TFT_PIN": pin, "PAIRING": "off"}}
    assert client(body=body)[0] == 200
    assert web.CONFIG.read_bytes() == raw.replace(b"TFT_ADDR=", b"TFT_ADDR=AA:BB:CC:DD:EE:FF").replace(
        b"PAIRING=auto", b"PAIRING=off")
    assert client(body=body)[0] == 409
    status, result = client()
    assert b"AA:BB:CC" not in result
    saved = json.loads(result)
    assert saved["settings"]["TFT_PIN"] == pin
    assert saved["settings"]["PAIRING"] == "off"
    assert paired_adapter.bus.disconnect.call_count == 2
    paired_adapter.set_adapter.assert_not_awaited()
    paired_adapter.remove.assert_not_awaited()
    paired_adapter.paired.side_effect = TimeoutError()
    assert client("/pairings")[0] == 503
    assert client(body={"revision": saved["revision"], "changes": {"PAIRING": "always"}})[0] == 400
    assert client(body={"revision": saved["revision"], "changes": {"TFT_PIN": ""}})[0] == 200
    assert web.CONFIG.read_bytes() == raw


def test_pin_revalidates_bond_and_rejects_arbitrary_addresses(client, paired_adapter):
    revision = json.loads(client()[1])["revision"]
    pin = json.loads(client("/pairings")[1])["tfts"][0]["id"]
    for changes in [{"TFT_ADDR": "AA:BB:CC:DD:EE:FF"}, {"TFT_PIN": "AA:BB:CC:DD:EE:FF"},
                    {"TFT_PIN": web.pin_id("11:22:33:44:55:66")}, {"TFT_PIN": pin, "PAIRING": "always"},
                    {"TFT_PIN": ""}, {"TFT_PIN": []}]:
        assert client(body={"revision": revision, "changes": changes})[0] == 400
    paired_adapter.paired.return_value = []
    request = {"revision": revision, "changes": {"TFT_PIN": pin, "ZOOM": "large"}}
    assert client(body=request)[0] == 400
    paired_adapter.owner.return_value = None
    assert client(body=request)[0] == 503
    assert web.CONFIG.read_text() == CONF


def test_remembered_tft_requires_existing_pairing(client, paired_adapter):
    web.REMEMBERED.write_text("aa-bb-cc-dd-ee-ff\n")
    paired_adapter.paired.return_value = []
    assert json.loads(client("/pairings")[1]) == {"tfts": []}
    paired_adapter.paired.return_value = [("/bike", "AA:BB:CC:DD:EE:FF", "", True)]
    assert json.loads(client("/pairings")[1])["tfts"][0]["suffix"] == "EE:FF"


def test_manual_address_unchanged_when_saving_other_fields(client, paired_adapter):
    raw = CONF + "TFT_ADDR=aa-bb-cc-dd-ee-ff\nPAIRING=off\n"
    web.CONFIG.write_text(raw)
    current = json.loads(client()[1])
    assert current["settings"]["TFT_PIN"]
    assert client(body={"revision": current["revision"], "changes": {"ZOOM": "small"}})[0] == 200
    assert web.CONFIG.read_text() == raw + "ZOOM=small\n"
    paired_adapter.paired.assert_not_awaited()


def test_ride_history_is_lazy_authenticated_and_shared_between_tabs(client, monkeypatch):
    from tftpush import rides
    from concurrent.futures import ThreadPoolExecutor

    lookup = Mock(return_value=[])
    monkeypatch.setattr(rides, "snapshot", lookup)
    assert client("/")[0] == 200
    assert client("/rides", Authorization="")[0] == 401
    assert client("/rides", Host="other")[0] == 403
    assert client("/rides", body={})[0] == 403
    lookup.assert_not_called()
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(json.loads(body) == {"rides": []} for code, body in pool.map(client, ["/rides"] * 3))
    lookup.assert_called_once_with(web.command)
    monkeypatch.setattr(web, "home_address", lambda: None)
    assert client("/rides")[0] == 403


def test_ride_date_follows_clock_sync_even_when_journal_is_cached(client, monkeypatch):
    from tftpush import rides

    current = dict(current=True, date=1000, events=[{"at": 23}])
    previous = dict(current=False, date=800, events=[{"at": 18}])
    lookup = Mock(return_value=[current, previous])
    monkeypatch.setattr(rides, "snapshot", lookup)
    monkeypatch.setattr(web, "time", Mock(wraps=web.time))
    web.time.monotonic.return_value = 40.0
    monkeypatch.setattr(web, "clock_ms", Mock(side_effect=[1040000, 1800000040000]))

    assert json.loads(client("/rides")[1])["rides"] == [current, previous]
    assert json.loads(client("/rides")[1])["rides"] == [dict(current, date=1800000000), previous]
    assert current["date"] == 1000
    lookup.assert_called_once_with(web.command)


def test_history_failure_does_not_break_settings(client, monkeypatch):
    monkeypatch.setattr("tftpush.rides.snapshot", Mock(return_value=None))
    assert client("/rides")[0] == 503
    assert client("/api")[0] == 200


def photo_request(client, colour="red"):
    from PIL import Image
    from io import BytesIO

    buf = BytesIO()
    Image.new("RGB", (1000, 500), colour).save(buf, "JPEG", comment=b"private-location")
    return dict(revision=json.loads(client()[1])["revision"], changes={"TFT_BACKGROUND": "custom"},
                photo=base64.b64encode(buf.getvalue()).decode())


def test_photo_upload_is_private_idle_and_replaces_one_slot(client, monkeypatch):
    from tftpush.carplay import CarPlaySettings

    idle = AsyncMock(return_value=False)
    monkeypatch.setattr(web, "bike_idle", idle)
    data = photo_request(client)
    assert client("/photo", data, Authorization="")[0] == 401
    assert client("/photo", data, Origin="https://another")[0] == 403
    assert client("/photo", data)[0] == 409
    assert not web.backgrounds.PHOTO.exists()
    idle.return_value = True
    assert client("/photo", data)[0] == 200
    assert client("/photo", data)[0] == 409
    assert web.CONFIG.read_text() == CONF + "TFT_BACKGROUND=custom\n"
    assert b"private-location" not in web.backgrounds.PHOTO.read_bytes()
    current = CarPlaySettings.from_config(web.parse_config(web.CONFIG.read_text()))
    assert current.background == web.backgrounds.PHOTO.read_bytes()
    assert client("/preview/custom", Authorization="")[0] == 401
    assert client("/preview/custom")[0] == 200
    replacement = photo_request(client, "blue")
    assert client("/photo", replacement)[0] == 200
    assert client("/photo", replacement)[0] == 409
    assert web.backgrounds.PHOTO.read_bytes() != current.background
    assert list(web.backgrounds.PHOTO.parent.glob("*.jpg")) == [web.backgrounds.PHOTO]


def test_reject_invalid_photos_and_paths(client, monkeypatch):
    from PIL import Image
    from io import BytesIO

    monkeypatch.setattr(web, "bike_idle", AsyncMock(return_value=True))
    data = photo_request(client)
    invalid = BytesIO()
    Image.new("RGB", (1921, 64)).save(invalid, "JPEG")
    assert client("/photo", {}, **{"Content-Length": "750000"})[0] == 400
    for value in ["not base64", 0, "", base64.b64encode(invalid.getvalue()).decode()]:
        assert client("/photo", data | {"photo": value})[0] == 400
    for name in ["custom", "../web.css", "missing", "custom?file=foo"]:
        assert client("/preview/" + name)[0] == 404
        assert client("/api", {"revision": data["revision"], "changes": {"TFT_BACKGROUND": name}})[0] == 400
    assert client("/photo", data | {"changes": {"TFT_BACKGROUND": "custom", "FILE": "x"}})[0] == 400
    assert web.CONFIG.read_text() == CONF and not web.backgrounds.PHOTO.exists()


def test_art_defaults_and_rendering(client):
    from tftpush import backgrounds, cards
    from tftpush.carplay import CarPlaySettings

    assert CarPlaySettings.from_config({}).background == "sunset"
    assert backgrounds.selected("custom") == backgrounds.selected("unknown") == "sunset"
    for w, h in [(1920, 464), (640, 640)]:
        card = cards.Card("Connect your iPhone", ("Choose the dongle",))
        original = cards.render(card, w, h)
        assert cards.render(card, w, h, b"invalid").tobytes() == original.tobytes()
        outputs = set()
        for name in backgrounds.PRESETS:
            assert client("/preview/" + name)[0] == 200
            rendered = cards.render(card, w, h, name)
            assert rendered.size == (w, h)
            outputs.add(rendered.tobytes())
        assert len(outputs) == len(backgrounds.PRESETS)
        assert original.tobytes() in outputs


def test_dashboard_and_boot_file_share_handlebar_controls(client):
    web.CONFIG.write_text(CONF + "KEYMAP=WHEEL+=left,WHEEL-=right,up=123,LEFT_LONG=siri,OTHER=private\n")
    data = json.loads(client()[1])
    settings = data["settings"]
    assert settings["MAP_WHEEL+"] == "left" and settings["MAP_WHEEL-"] == "right"
    assert settings["MAP_UP"] == "custom" and settings["MAP_LEFT_LONG"] == "siri"
    assert "private" not in str(settings)
    for changes in ({"KEYMAP": "UP=left"}, {"MAP_UP": "123"}, {"MAP_DOWN": "select_down"},
                    {"MAP_LEFT": "left,BACK=none"}, {"MAP_UP": "left\nRTC=off"}, {"MAP_UNKNOWN": ""}):
        assert client(body=dict(revision=data["revision"], changes=changes))[0] == 400
    changes = {"MAP_RIGHT_LONG": "siri", "MAP_WHEEL+": "", "MAP_WHEEL-": "", "MAP_DOWN": "playpause"}
    assert client(body=dict(revision=data["revision"], changes=changes))[0] == 200
    assert web.CONFIG.read_text() == CONF + "KEYMAP=up=123,LEFT_LONG=siri,OTHER=private,DOWN=playpause,RIGHT_LONG=siri\n"
    saved = json.loads(client()[1])["settings"]
    assert saved["MAP_UP"] == "custom" and saved["MAP_RIGHT_LONG"] == "siri"
    assert saved["MAP_WHEEL+"] == saved["MAP_WHEEL-"] == ""


def test_keymap_reset_and_unrelated_edits_keep_file_format():
    before = b'\xef\xbb\xbf# KEYMAP=UP=next\r\nKEYMAP=UP=none\r\nkeymap="up=prev,UP=left,BACK=home"\r\n'
    assert web.edit(before, {"ZOOM": "large"}) == before + b"ZOOM=large\r\n"
    raw = web.edit(before, {"MAP_UP": "", "MAP_BACK": ""})
    assert raw == before.split(b"keymap=")[0] + b"keymap=\r\n"
    assert web.parse_config(raw.decode())["KEYMAP"] == ""
    assert web.edit(b"", {"MAP_UP": "left", "MAP_DOWN": "right"}) == b"KEYMAP=UP=left,DOWN=right\n"


def test_shutdown_is_explicit_authenticated_and_exclusive(client):
    data = reboot_data(client) | {"confirm": "shutdown"}
    assert client("/shutdown")[0] == 404
    assert client("/shutdown", data, Authorization="")[0] == 401
    assert client("/shutdown", data, Origin="https://other.invalid")[0] == 403
    assert client("/shutdown", data | {"revision": "stale"})[0] == 409
    assert client("/shutdown", reboot_data(client))[0] == 400
    assert client("/shutdown", data | {"command": "reboot"})[0] == 400
    assert client("/reboot", data)[0] == 400
    web.command.assert_not_called()
    web.Bluez.connect.side_effect = None
    web.Bluez.connect.return_value = Mock(adapter_path="/adapter", objects=AsyncMock(return_value={"/adapter": {}}))
    web.command.side_effect = [OSError("failure"), ""]
    assert client("/shutdown", data)[0] == 503
    assert client("/shutdown", data)[0] == 202
    assert client("/shutdown", data)[0] == 409
    assert client("/reboot", reboot_data(client))[0] == 409
    assert client("/api", {"revision": data["revision"], "changes": {"ZOOM": "large"}})[0] == 409
    assert web.command.call_count == 2
    web.command.assert_called_with("systemctl", "--no-block", "poweroff")
    assert web.CONFIG.read_text() == CONF


def test_reboot_reminder_follows_successful_writes_and_survives_reconnect(client):
    data = json.loads(client()[1])
    assert not data["rebootRequired"]
    for value, status in (("invalid", 400), (data["settings"]["ZOOM"], 200), ("large", 200)):
        code, reply = client(body=dict(revision=data["revision"], changes={"ZOOM": value}))
        assert code == status
        if status == 200:
            assert json.loads(reply)["rebootRequired"] == (value == "large")
        assert json.loads(client()[1])["rebootRequired"] == (value == "large")
    assert web.REBOOT_MARKER.read_bytes() == b""
    with web.WebServer(web.home_address(), None, 0) as restarted:
        assert restarted.reboot_required
    web.REBOOT_MARKER.unlink()  # /run is cleared on reboot
    with web.WebServer(web.home_address(), None, 0) as rebooted:
        assert not rebooted.reboot_required


def test_replacing_only_the_photo_needs_reboot(client, monkeypatch):
    monkeypatch.setattr(web, "bike_idle", AsyncMock(return_value=True))
    initial = CONF + "TFT_BACKGROUND=custom\n"
    web.CONFIG.write_text(initial)
    assert client("/photo", photo_request(client))[0] == 200
    assert web.CONFIG.read_text() == initial
    assert json.loads(client()[1])["rebootRequired"]


@pytest.mark.skipif(not os.getenv("TFTPUSH_CHROMIUM"), reason="set TFTPUSH_CHROMIUM for the Playwright test")
def test_mobile_wheel_and_settings_transfer(client):
    playwright = pytest.importorskip("playwright.sync_api")
    web.CONFIG.write_text(CONF + "BT_NAME=Private\nLOCATION=51,-2\nKEYMAP=UP=42,OK=next,RIGHT_LONG=siri\n")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["TFTPUSH_CHROMIUM"])
        page = browser.new_page(ignore_https_errors=True, http_credentials={"username": "pi", "password": SECRET},
                                viewport={"width": 375, "height": 667}, is_mobile=True, has_touch=True)
        page.set_default_timeout(5000)
        page.goto(client.url)
        page.tap("#tab-controls")
        assert page.locator("#bindings select:visible").count() == 6
        assert page.input_value("#gesture-roll-up") == "custom"
        assert page.input_value("#gesture-hold-right") == "siri"
        assert page.is_hidden("#reboot-required")
        page.select_option("#gesture-push-left", "home")
        page.tap("button[type=submit]")
        page.wait_for_selector("#notice.saved")
        assert "UP=42,OK=next,RIGHT_LONG=siri,LEFT=home" in web.CONFIG.read_text()
        page.reload()
        page.wait_for_selector("#reboot-required")
        page.tap("#tab-system")
        assert page.is_hidden("#shutdown-delay")
        page.select_option("[name=BIKE_SHUTDOWN]", "auto")
        assert "while riding" in page.inner_text("#shutdown-note")
        page.select_option("[name=BIKE_SHUTDOWN]", "monitor")
        page.select_option("[name=BIKE_SHUTDOWN_DELAY]", "20")
        assert "20 seconds" in page.inner_text("#shutdown-note")
        page.tap("button[type=submit]")
        page.wait_for_selector("#notice.saved")
        page.reload()
        page.tap("#tab-system")
        assert page.input_value("[name=BIKE_SHUTDOWN]") == "monitor"
        assert page.input_value("[name=BIKE_SHUTDOWN_DELAY]") == "20"
        with page.expect_download() as download:
            page.tap("#export-settings")
        data = json.loads(download.value.path().read_text())
        assert data["settings"]["MAP_LEFT"] == "home"
        assert not {"MAP_UP", "BT_NAME", "LOCATION", "TFT_PIN", "WEB_PASSWORD", "WIFI_PASSWORD",
                    "BIKE_SHUTDOWN", "BIKE_SHUTDOWN_DELAY", "PAIRING", "PAIRING_WINDOW",
                    "WIFI2_PASSWORD"} & data["settings"].keys()

        def choose(settings):
            contents = json.dumps(dict(data, settings=settings)).encode()
            page.set_input_files("#settings-file", dict(name="settings.json", mimeType="application/json",
                                                       buffer=contents))

        choose({"BIKE_SHUTDOWN": "auto"})
        page.locator("#transfer-note", has_text="Incompatible").wait_for()
        assert page.input_value("[name=BIKE_SHUTDOWN]") == "monitor"
        page.evaluate('document.querySelector("#transfer-note").textContent = ""')
        choose({"ZOOM": "small", "WEB_PASSWORD": "different-password"})
        page.locator("#transfer-note", has_text="Incompatible").wait_for()
        assert page.is_disabled("button[type=submit]")
        initial = web.CONFIG.read_bytes()
        changes = {"ZOOM": "large", "MAP_RIGHT_LONG": "playpause"}
        choose(changes)
        page.tap("#cancel-import")
        assert page.is_disabled("button[type=submit]")
        choose(changes)
        page.tap("#confirm-import")
        assert page.is_disabled("#reboot") and web.CONFIG.read_bytes() == initial
        page.tap("#tab-controls")
        assert page.input_value("#gesture-hold-right") == "playpause"
        page.tap("#reverse-wheel")
        page.tap("button[type=submit]")
        page.wait_for_selector("#notice.saved")
        config = web.parse_config(web.CONFIG.read_text())
        assert config["ZOOM"] == "large" and config["WEB_PASSWORD"] == SECRET
        assert web.overrides(config["KEYMAP"]) == {"LEFT": "home", "RIGHT_LONG": "playpause", "OK": "next",
                                                   "WHEEL+": "left", "UP": "left", "WHEEL-": "right", "DOWN": "right"}
        browser.close()


def test_bike_shutdown_settings_are_opt_in_and_validated(client):
    data = json.loads(client()[1])
    assert data["settings"]["BIKE_SHUTDOWN"] == "off"
    assert data["settings"]["BIKE_SHUTDOWN_DELAY"] == "15"
    for invalid in ({"BIKE_SHUTDOWN": "yes"}, {"BIKE_SHUTDOWN_DELAY": "0"}, {"BIKE_SHUTDOWN_DELAY": "60"}):
        assert client(body=dict(revision=data["revision"], changes=invalid))[0] == 400
    changes = {"BIKE_SHUTDOWN": "monitor", "BIKE_SHUTDOWN_DELAY": "20"}
    assert client(body=dict(revision=data["revision"], changes=changes))[0] == 200
    cfg = web.parse_config(web.CONFIG.read_text())
    assert web.bike_shutdown.policy(cfg) == ("monitor", 20)
    assert web.password(cfg) == SECRET


def test_app_metadata_requires_home_login(client, monkeypatch):
    import io
    from PIL import Image

    paths = ["/app.webmanifest", "/icon-180.png", "/icon-192.png", "/icon-512.png"]
    for path in paths:
        assert client(path, Authorization="")[0] == 401
        assert client(path, Host="other")[0] == 403
    manifest = json.loads(client(paths[0])[1])
    assert manifest["start_url"] == manifest["scope"] == manifest["id"] == "/"
    assert manifest["display"] == "standalone"
    assert [icon["src"] for icon in manifest["icons"]] == paths[2:]
    for path, size in zip(paths[1:], [180, 192, 512]):
        with Image.open(io.BytesIO(client(path)[1])) as image:
            assert image.format == "PNG" and image.size == (size, size)
    assert client("/icon-4096.png")[0] == 404
    monkeypatch.setattr(web, "home_address", lambda: None)
    for path in paths:
        assert client(path)[0] == 403


@pytest.mark.skipif(not os.getenv("TFTPUSH_CHROMIUM"), reason="set TFTPUSH_CHROMIUM for the Playwright test")
def test_install_and_boot_comparison(client, monkeypatch):
    from tftpush import rides

    playwright = pytest.importorskip("playwright.sync_api")
    sample = dict(date=0, attempts=0, warnings=0, events=[], total=0)
    history = Mock(return_value=[
        dict(sample, current=True, boot_ms={"Bluetooth checks started": 22100, "CarPlay service started": 19600,
                                           "Clock check started": 9100, "BlueZ ready": 11300,
                                           "Clock check finished": 12100, "TFT service launched": 13400}),
        dict(sample, current=False, boot_ms={"Bluetooth checks started": 23100}),
    ])
    monkeypatch.setattr(rides, "snapshot", history)
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["TFTPUSH_CHROMIUM"])
        page = browser.new_page(ignore_https_errors=True, http_credentials={"username": "pi", "password": SECRET},
                                viewport={"width": 320, "height": 640}, is_mobile=True, has_touch=True)
        page.set_default_timeout(5000)
        page.goto(client.url)
        cdp = page.context.new_cdp_session(page)
        manifest = cdp.send("Page.getAppManifest")
        assert not manifest["errors"] and json.loads(manifest["data"]) == web.MANIFEST
        page.tap("#tab-system")
        page.tap("#install summary")
        assert "Safari" in page.inner_text("#install") and "Chrome" in page.inner_text("#install")
        assert page.is_hidden("#install-app")
        page.evaluate("""() => {
          const offer = new Event("beforeinstallprompt", {cancelable:true});
          offer.prompt = () => { window.prompted = true; };
          window.dispatchEvent(offer);
        }""")
        assert not page.evaluate("window.prompted")
        page.tap("#install-app")
        assert page.evaluate("window.prompted") and page.is_hidden("#install-app")
        page.evaluate("window.dispatchEvent(new Event('appinstalled'))")
        assert page.is_hidden("#install")
        history.assert_not_called()
        page.tap("#rides > summary")
        page.wait_for_selector("#boot-times")
        assert page.locator("#boot-times tbody tr").all_inner_texts() == [
            "Clock check started\t9.1 s\t—", "BlueZ ready\t11.3 s\t—",
            "Clock check finished\t12.1 s\t—", "TFT service launched\t13.4 s\t—",
            "CarPlay service started\t19.6 s\t—", "Bluetooth checks started\t22.1 s\t23.1 s"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_download() as download:
            page.tap("#export-ride")
        assert "Bluetooth checks started  22.1 s  23.1 s" in download.value.path().read_text()
        page.select_option("#ride-picker", "1")
        assert "Earlier boot" not in page.inner_text("#boot-times")
        page.add_init_script("Object.defineProperty(navigator, 'standalone', {value:true})")
        page.reload()
        page.tap("#tab-system")
        assert page.is_hidden("#install")
        browser.close()
