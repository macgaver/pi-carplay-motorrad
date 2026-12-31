"""Simulate the clock, BlueZ, sysfs and shutdown command. Never power off the test host."""
import asyncio
import fcntl
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from tftpush import auto, bike_shutdown as shutdown, cli, rides, wifi

TFT = "00:11:22:33:44:55"


@pytest.fixture
def rig(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=shutdown.log.name)
    cfg = tmp_path / "boot"
    cfg.write_text("BIKE_SHUTDOWN=auto\nBIKE_SHUTDOWN_DELAY=15\n")
    daemon = auto.Daemon(cfg, tmp_path)
    daemon.tft = TFT
    daemon._bluez_owner = ":1.5"
    daemon._show_led = Mock()
    bz = daemon._bz = auto.Bluez(None, "hci0")
    bz.owner = AsyncMock(return_value=daemon._bluez_owner)
    device = {"Connected": SimpleNamespace(value=False), "Paired": SimpleNamespace(value=True)}
    adapter = {"Powered": SimpleNamespace(value=True)}
    bz.objects = AsyncMock(return_value={bz.adapter_path: {"org.bluez.Adapter1": adapter},
                                        bz.device_path(TFT): {"org.bluez.Device1": device}})
    monkeypatch.setattr(wifi, "SYS_NET", tmp_path)
    radio = tmp_path / "wlan0"
    radio.mkdir()
    (radio / "operstate").write_text("down")
    monkeypatch.setattr(shutdown, "UPDATE_LOCK", tmp_path / "update/lock")
    power = Mock()
    monkeypatch.setattr(shutdown, "subprocess", SimpleNamespace(run=power))
    state = SimpleNamespace(now=0, daemon=daemon, device=device, adapter=adapter, power=power, radio=radio,
                            tick=lambda: None)
    monkeypatch.setattr(shutdown, "time", SimpleNamespace(monotonic=lambda: state.now))

    async def sleep(seconds):
        state.now += seconds
        state.tick()
        await asyncio.sleep(0)

    monkeypatch.setattr(shutdown, "asyncio", SimpleNamespace(sleep=sleep, timeout=asyncio.timeout,
                                                           CancelledError=asyncio.CancelledError))
    return state


def run_watch(rig):
    async def run():
        d = rig.daemon
        d._display_ended(TFT, "wlan0")
        if d._shutdown_watch:
            await asyncio.gather(d._shutdown_watch, return_exceptions=False)
    asyncio.run(run())


@pytest.mark.parametrize("text", ["", "BIKE_SHUTDOWN=off", "BIKE_SHUTDOWN=yes",
                                  "BIKE_SHUTDOWN=auto\nBIKE_SHUTDOWN_DELAY=1",
                                  "BIKE_SHUTDOWN=auto\nBIKE_SHUTDOWN_DELAY=invalid"])
def test_never_arm_by_default_or_on_invalid_input(rig, text):
    rig.daemon.cfg = auto.parse_config(text)
    run_watch(rig)
    assert rig.daemon._shutdown_watch is None
    rig.daemon._bz.objects.assert_not_called()
    rig.power.assert_not_called()


@pytest.mark.parametrize("delay", shutdown.DELAYS)
def test_wait_from_loss_of_both_links(rig, delay):
    rig.daemon.config_path.write_text(f"BIKE_SHUTDOWN=auto\nBIKE_SHUTDOWN_DELAY={delay}")
    rig.daemon.cfg = auto.load_config(rig.daemon.config_path)
    rig.device["Connected"].value = True
    rig.tick = lambda: setattr(rig.device["Connected"], "value", rig.now < 4)
    run_watch(rig)
    assert rig.now == 4 + int(delay)
    rig.power.assert_called_once_with(["systemctl", "--no-block", "poweroff"], check=True, timeout=3)


def test_monitor_reports_decision_without_power_action(rig, caplog):
    rig.daemon.config_path.write_text("BIKE_SHUTDOWN=monitor")
    rig.daemon.cfg = auto.load_config(rig.daemon.config_path)
    run_watch(rig)
    assert rig.now == 15
    rig.power.assert_not_called()
    events = [event for record in caplog.records for event in rides.classify(
        f"{record.name} {record.levelname} {record.getMessage()}", False)]
    assert events == [("Bike links lost · shutdown countdown started", False),
                      ("Monitor only · would shut down now", False)]


@pytest.mark.parametrize("reason", ["paired", "adapter", "owner", "radio", "p2p", "connected", "unknown",
                                    "missing", "busy", "gap", "error", "disabled", "tft", "cycling"])
def test_uncertainty_or_reconnection_at_deadline_vetoes_shutdown(rig, reason, tmp_path, monkeypatch):
    d = rig.daemon
    def change():
        if rig.now != 15:
            return
        if reason == "paired":
            rig.device["Paired"].value = False
        elif reason == "adapter":
            rig.adapter["Powered"].value = False
        elif reason == "owner":
            d._bz.owner.return_value = ":1.6"
        elif reason == "radio":
            (rig.radio / "operstate").unlink()
        elif reason == "p2p":
            (tmp_path / "p2p-wlan0-0").mkdir()
        elif reason == "connected":
            rig.device["Connected"].value = True
        elif reason == "unknown":
            (rig.radio / "operstate").write_text("unknown")
        elif reason == "missing":
            del rig.device["Connected"]
        elif reason == "busy":
            fcntl.flock(lock, fcntl.LOCK_EX)
        elif reason == "gap":
            rig.now += 5
        elif reason == "error":
            d._bz.objects.side_effect = TimeoutError
        elif reason == "disabled":
            d.config_path.write_text("BIKE_SHUTDOWN=off")
        elif reason == "tft":
            d.tft = None
        elif reason == "cycling":
            d._bz.cycling = True
    rig.tick = change
    shutdown.UPDATE_LOCK.parent.mkdir()
    with shutdown.UPDATE_LOCK.open("a") as lock:
        run_watch(rig)
    assert rig.now >= 15
    rig.power.assert_not_called()


def test_parent_interface_only_allowed_on_home_wifi(rig, monkeypatch):
    (rig.radio / "operstate").write_text("up")
    status = AsyncMock(return_value=(0, "DIRECT-bike"))
    monkeypatch.setattr(wifi, "_sh", status)
    run_watch(rig)
    rig.power.assert_not_called()
    status.return_value = (0, "bmw-carplay-wifi\n")
    run_watch(rig)
    rig.power.assert_called_once()


def test_new_tft_session_cancels_pending_timer(rig):
    rig.tick = lambda: rig.daemon._stage("credentials") if rig.now == 14 else None
    with pytest.raises(asyncio.CancelledError):
        run_watch(rig)
    assert rig.daemon._shutdown_watch is None
    rig.power.assert_not_called()


@pytest.mark.parametrize("frames", [0, 1])
def test_only_session_with_picture_reports_end(tmp_path, monkeypatch, frames):
    async def run():
        link = Mock()
        link.writer.drain = AsyncMock()
        link.read_frame = AsyncMock(side_effect=[b"hello", None])
        async def heartbeat():
            await asyncio.sleep(3600)
        link.heartbeat = heartbeat
        monkeypatch.setattr(cli.bt, "connect_tft", AsyncMock())
        monkeypatch.setattr(cli.bt.IceLink, "over_socket", AsyncMock(return_value=link))
        dialog = Mock()
        dialog.receive.return_value = [cli.ice_dialog.WifiDirect("TFT", "00000000")]
        dialog.start.return_value = []
        monkeypatch.setattr(cli.ice_dialog, "IceDialog", Mock(return_value=dialog))
        monkeypatch.setattr(cli.p2p, "join", AsyncMock(return_value=Mock(interface="p2p-wlan0-0")))
        monkeypatch.setattr(cli.p2p, "leave", AsyncMock())
        monkeypatch.setattr(cli.session, "await_announcement", AsyncMock(return_value=Mock()))
        session = Mock(frames_sent=frames, run=AsyncMock(side_effect=ConnectionError("lost display")))
        monkeypatch.setattr(cli.session, "Session", Mock(return_value=session))
        ended = Mock()
        with pytest.raises(ConnectionError, match="lost display"):
            await cli.run_once(TFT, advertise=False, set_class=False, capture_dir=tmp_path,
                               wifi="p2p-dev-wlan0", on_display_end=ended)
        if frames:
            ended.assert_called_once_with("wlan0")
        else:
            ended.assert_not_called()
    asyncio.run(run())
