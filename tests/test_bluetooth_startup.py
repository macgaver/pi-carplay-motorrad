"""A Bluetooth startup failure must not tear down the dongle connection."""
import asyncio
from unittest.mock import AsyncMock, Mock, call

import pytest
from dbus_next.errors import DBusError

from tftpush import auto


def adapter(owner=":1.2"):
    bz = AsyncMock(bus=Mock(), cycling=False)
    bz.owner.return_value = owner
    bz.paired.return_value = []
    return bz


@pytest.fixture
def daemon(tmp_path):
    config = tmp_path / "settings"
    config.write_text("BT_NAME=Garage\nTFT_ADDR=AA:BB:CC:DD:EE:FF\nLED=\n")
    return auto.Daemon(config, tmp_path)


@pytest.mark.parametrize("stage", ["power", "agent"])
def test_recover_during_startup_without_restarting_carplay(daemon, monkeypatch, stage):
    first, second = adapter(":1.1"), adapter()
    failure = DBusError("org.bluez.Error.Failed", "Failed")
    if stage == "power":
        first.ensure_powered.side_effect = failure
    else:
        first.register_agent.side_effect = failure
    connect = AsyncMock(side_effect=[first, second])
    monkeypatch.setattr(auto.Bluez, "connect", connect)
    for name in ("_give_back_onboard_wifi", "_check_update", "_start_phone_status"):
        monkeypatch.setattr(daemon, name, AsyncMock())
    monkeypatch.setattr(auto.thermal, "watch", AsyncMock())
    advertise = AsyncMock()
    monkeypatch.setattr(auto.bt, "advertise", advertise)
    phone = []

    def start_phone():
        daemon._carplay_task = asyncio.create_task(asyncio.Event().wait())
        phone.append(daemon._carplay_task)

    monkeypatch.setattr(daemon, "_start_carplay", start_phone)
    sleep = asyncio.sleep

    async def tick(delay):
        await sleep(0)
        if second.register_agent.await_count:
            assert len(phone) == 1 and not phone[0].done()
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", tick)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(daemon.run())
    assert connect.await_count == 2
    first.bus.disconnect.assert_called_once()
    second.bus.disconnect.assert_not_called()
    assert daemon._bz is second and daemon._bluez_owner == ":1.2"
    assert daemon.gate.known == "AA:BB:CC:DD:EE:FF"
    second.ensure_powered.assert_awaited_once()
    second.set_adapter.assert_has_awaits([
        call("Alias", "s", "Garage"),
        call("DiscoverableTimeout", "u", 0), call("PairableTimeout", "u", 0),
    ])
    second.register_agent.assert_awaited_once_with(daemon.cfg["BT_AGENT"], daemon.gate)
    advertise.assert_awaited_once()
    daemon._check_update.assert_awaited_once()


def test_repeated_failure_falls_back_to_systemd(daemon, monkeypatch, caplog):
    attempts = [adapter() for _ in range(3)]
    for bz in attempts:
        bz.ensure_powered.side_effect = DBusError("org.bluez.Error.NotReady", "Not ready")
    monkeypatch.setattr(auto.Bluez, "connect", AsyncMock(side_effect=attempts))
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    with pytest.raises(DBusError, match="Not ready"):
        asyncio.run(daemon._start_bluetooth())
    assert sleep.await_args_list == [call(1), call(2)]
    assert "power on adapter failed (org.bluez.Error.NotReady)" in caplog.text
    for bz in attempts:
        bz.bus.disconnect.assert_called_once()
        bz.register_agent.assert_not_awaited()
    assert daemon._bluez_owner is None


@pytest.mark.parametrize("error", [
    DBusError("org.freedesktop.DBus.Error.AccessDenied", "denied"),
    DBusError("org.bluez.Error.InvalidArguments", "bad alias"),
    asyncio.CancelledError(),
])
def test_no_retry_on_permanent_error_or_cancellation(daemon, monkeypatch, error):
    bz = adapter()
    bz.register_agent.side_effect = error
    connect = AsyncMock(return_value=bz)
    monkeypatch.setattr(auto.Bluez, "connect", connect)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    with pytest.raises(type(error)) as raised:
        asyncio.run(daemon._start_bluetooth())
    assert raised.value is error
    connect.assert_awaited_once()
    bz.bus.disconnect.assert_called_once()


def test_bus_timeout_and_bluez_restart_during_registration(daemon, monkeypatch):
    stale, current = adapter(), adapter(":1.3")
    stale.owner.side_effect = [":1.1", ":1.2"]
    connect = AsyncMock(side_effect=[TimeoutError(), stale, current])
    monkeypatch.setattr(auto.Bluez, "connect", connect)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    assert asyncio.run(daemon._start_bluetooth()) is current
    assert daemon._bluez_owner == ":1.3"
    stale.bus.disconnect.assert_called_once()
    current.bus.disconnect.assert_not_called()


def test_late_adapter_waits_on_the_same_bus(monkeypatch):
    bz = auto.Bluez(Mock(), "hci0")
    waiting = DBusError("org.freedesktop.DBus.Error.ServiceUnknown", "starting")
    bz.objects = AsyncMock(side_effect=[waiting, {}, {bz.adapter_path: {}}])
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    asyncio.run(bz.wait_adapter())
    assert sleep.await_args_list == [call(3), call(3)]


def test_connection_cancelled_before_hello_closes_socket(monkeypatch):
    bus = Mock(connect=AsyncMock(side_effect=asyncio.CancelledError()))
    monkeypatch.setattr("dbus_next.aio.MessageBus", Mock(return_value=bus))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(auto.Bluez.connect())
    bus.disconnect.assert_called_once()


def controller(powered, state=None):
    from dbus_next import Variant

    props = {"Powered": Variant("b", powered)}
    if state:
        props["PowerState"] = Variant("s", state)
    return {"/org/bluez/hci0": {"org.bluez.Adapter1": props}}


@pytest.fixture
def radio(tmp_path, monkeypatch):
    monkeypatch.setattr(auto, "RFKILL", tmp_path)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    bz = auto.Bluez(Mock(), "hci0")
    bz.objects = AsyncMock()
    bz.set_adapter = AsyncMock()
    return bz


def test_already_powered_skips_sleep_and_write(radio):
    radio.objects.return_value = controller(True)
    asyncio.run(radio.ensure_powered())
    radio.set_adapter.assert_not_awaited()
    asyncio.sleep.assert_not_awaited()


def test_automatic_power_on_during_boot(radio):
    radio.objects.side_effect = ([controller(False, "off-blocked")] * 5 +
                                 [controller(False, "off-enabling")] * 4 + [controller(True, "on")])
    asyncio.run(radio.ensure_powered())
    radio.set_adapter.assert_not_awaited()
    assert asyncio.sleep.await_count == 9


@pytest.mark.parametrize("flag", ["soft", "hard"])
def test_older_bluez_waits_for_rfkill_and_checks_power_after_write(radio, flag):
    for number in (0, 1):
        path = auto.RFKILL / f"rfkill{number}"
        path.mkdir()
        (path / "name").write_text(f"hci{number}\n")
        (path / "soft").write_text("0")
        (path / flag).write_text("1")
    blocked = auto.RFKILL / "rfkill0" / flag

    async def tick(delay):
        if asyncio.sleep.await_count == 8:
            radio.set_adapter.assert_not_awaited()
            blocked.write_text("0")

    asyncio.sleep.side_effect = tick
    radio.objects.side_effect = [controller(False)] * 10 + [controller(True)]
    asyncio.run(radio.ensure_powered())
    radio.set_adapter.assert_awaited_once_with("Powered", "b", True)
    assert radio.objects.await_count == 11


@pytest.mark.parametrize("state,writes", [("off-blocked", 0), ("off-enabling", 0), (None, 1)])
def test_stalled_power_on_is_bounded(radio, state, writes):
    radio.objects.return_value = controller(False, state)
    with pytest.raises(TimeoutError):
        asyncio.run(radio.ensure_powered())
    assert radio.set_adapter.await_count == writes


def test_controller_lost_mid_setup(radio):
    radio.objects.side_effect = [controller(True, "on-disabling"), {}]
    with pytest.raises(ConnectionError):
        asyncio.run(radio.ensure_powered())
    radio.set_adapter.assert_not_awaited()


def test_autoenable_with_only_powered_property(radio):
    radio.objects.side_effect = [controller(False)] * 6 + [controller(True)]
    asyncio.run(radio.ensure_powered())
    radio.set_adapter.assert_not_awaited()
