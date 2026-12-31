"""The automatic updater yields the radio even before a p2p-* device exists."""
import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from tftpush import auto, update, wifi

UPDATER = Path(__file__).resolve().parents[1] / "image/rootfs/usr/local/sbin/tftpush-update"


@pytest.fixture
def bike(tmp_path, monkeypatch):
    cfg = tmp_path / "settings"
    cfg.write_text("WIFI_SSID=Home\n")
    monkeypatch.setattr(wifi, "RUN_DIR", tmp_path / "run")
    monkeypatch.setattr(wifi, "list_ifaces", lambda: [wifi.WifiIface("wlan0", "sdio")])
    monkeypatch.setattr(wifi, "prepare", AsyncMock(return_value="wlan0"))
    monkeypatch.setattr(wifi, "release", AsyncMock())
    return auto.Daemon(cfg, tmp_path)


@pytest.mark.parametrize("seen", [True, False])
def test_late_update_cannot_prompt_or_install_over_carplay(bike, monkeypatch, seen):
    result = asyncio.Event()

    async def late(cfg):
        await result.wait()
        return "99.0"

    monkeypatch.setattr(update, "check_at_power_up", late)
    install = Mock()
    monkeypatch.setattr(update, "start_install", install)
    bike.carplay = Mock()
    if seen:
        bike._bike_showed_picture()

    async def ride():
        bike._update_check = asyncio.create_task(bike._check_update())
        await asyncio.sleep(0)
        assert await asyncio.wait_for(bike._wifi_prepare(), 1) == "wlan0"
        result.set()
        await bike._update_check
        await bike._wifi_release("wlan0")

    asyncio.run(ride())
    bike.carplay.ask.assert_not_called()
    install.assert_not_called()


@pytest.fixture
def updater(tmp_path, bike):
    if not shutil.which("flock"):
        pytest.skip("Pi updater needs flock")

    def stub(name, body):
        path = tmp_path / name
        path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
        path.chmod(0o755)

    stub("id", "echo 0")
    stub("nmcli", "echo bmw-carplay-wifi:802-11-wireless:activated")
    stub("curl", """
url=${!#}
echo "${url##*/}" >> calls
if [[ ${url##*/} == "$STALL" ]]; then
    echo $$ > stalled
    exec sleep 30
fi
if [[ $url == */latest ]]; then
    echo '{"tag_name":"v3.0"}'
else
    while [[ $1 != -o ]]; do shift; done
    echo partial > "$2"
fi""")
    (tmp_path / "VERSION").write_text("1.0")
    (tmp_path / "pub").touch()
    (tmp_path / "synced").touch()
    ready = tmp_path / "state/ready"
    ready.mkdir(parents=True)
    (ready / "VERSION").write_text("2.0")
    (ready / "auto-update.pkg").write_bytes(b"previous")
    env = dict(PATH=f"{tmp_path}:{os.environ['PATH']}", CONF="settings", STATE="state", APP=".",
               SYS_NET="net", RUN_DIR=str(wifi.RUN_DIR), PUBKEY="pub", SYNCED_FLAG="synced")

    def run(stall="", action="--download"):
        return subprocess.Popen(["bash", UPDATER, action], env=dict(env, STALL=stall), cwd=tmp_path,
                                start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)
    return run


@pytest.mark.parametrize("stage", ["latest", "auto-update.pkg", "auto-update.pkg.sig"])
def test_stalled_transfer_yields_and_keeps_previous_package(bike, updater, tmp_path, stage):
    proc = updater(stage)
    try:
        until = time.monotonic() + 3
        while not (tmp_path / "stalled").exists():
            assert time.monotonic() < until and proc.poll() is None
            time.sleep(0.01)
        assert asyncio.run(bike._wifi_prepare()) == "wlan0"
        output, _ = proc.communicate(timeout=2)
        assert proc.returncode == 0 and "TFT" in output
        assert not (tmp_path / "state/download").exists()
        assert (tmp_path / "state/ready/auto-update.pkg").read_bytes() == b"previous"
        assert update.ready_version(tmp_path / "state", current="1.0") == "2.0"
        subprocess.run(["flock", "-n", tmp_path / "state/lock", "true"], check=True)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, 9)
            proc.wait()
        asyncio.run(bike._wifi_release("wlan0"))


def test_no_other_automatic_check_until_the_radio_is_released(bike, updater, tmp_path, monkeypatch):
    monkeypatch.setattr(wifi, "list_ifaces", lambda: [wifi.WifiIface("wlan1", "usb")])

    def check(action):
        proc = updater(action=action)
        output, _ = proc.communicate(timeout=4)
        assert proc.returncode == 0, output
        return output

    asyncio.run(bike._wifi_prepare())
    assert "TFT" in check("--download")
    assert not (tmp_path / "calls").exists()
    assert "update available" in check("--check")
    wifi.release.side_effect = OSError("lost radio")
    with pytest.raises(OSError):
        asyncio.run(bike._wifi_release("wlan1"))
    (tmp_path / "VERSION").write_text("3.0")
    assert "up to date" in check("--download")


def test_cancelled_handshake_does_not_cancel_radio_reset(bike):
    async def run():
        reset = asyncio.Event()
        bike._wifi_reset = asyncio.create_task(reset.wait())
        attempt = asyncio.create_task(bike._wifi_prepare())
        await asyncio.sleep(0)
        attempt.cancel()
        with pytest.raises(asyncio.CancelledError):
            await attempt
        await bike._wifi_release(None)
        assert not (wifi.RUN_DIR / "tft-active").exists()
        assert not bike._wifi_reset.done()
        reset.set()
        await bike._wifi_reset
        assert await bike._wifi_prepare() == "wlan0"
        await bike._wifi_release("wlan0")

    asyncio.run(run())


def test_wifi_polling_ends_when_bike_answers(bike):
    calls = []

    async def run(*cmd):
        calls.append(cmd)
        return 0, ""

    async def connect(_):
        await bike._wifi_prepare()

    async def ride():
        assert not await asyncio.wait_for(update.wait_for_network(bike.cfg, run, sleep=connect), 1)
        assert len(calls) == 2
        await bike._wifi_release("wlan0")

    asyncio.run(ride())


@pytest.mark.parametrize("cancel", [False, True])
def test_interrupted_check_does_not_leave_a_child_holding_the_lock(tmp_path, cancel):
    if not shutil.which("flock"):
        pytest.skip("Pi updater needs flock")
    lock = tmp_path / "lock"
    started = tmp_path / "started"
    command = 'exec 9>"$1"; flock 9; sleep 10 & touch "$2"; wait'

    async def go():
        task = asyncio.create_task(update._run("bash", "-c", command, "test", str(lock), str(started),
                                               timeout=5 if cancel else 0.5))
        if cancel:
            while not started.exists() and not task.done():
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert await task == (124, "")
        assert started.exists()

    asyncio.run(asyncio.wait_for(go(), 3))
    subprocess.run(["flock", "-w", "1", lock, "true"], check=True)
