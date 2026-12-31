"""The first TFT check can run as soon as BlueZ accepts the service record."""
import asyncio
from unittest.mock import AsyncMock, Mock

import dbus_next.aio
import pytest

from tftpush import bt


@pytest.fixture
def profile(monkeypatch):
    manager = AsyncMock()
    bus = Mock(introspect=AsyncMock())
    bus.get_proxy_object.return_value.get_interface.return_value = manager
    monkeypatch.setattr(dbus_next.aio, "MessageBus", Mock(return_value=Mock(connect=AsyncMock(return_value=bus))))
    return manager, bus


def test_only_release_startup_after_bluez_reply(profile):
    manager, bus = profile

    async def run():
        registering, accept = asyncio.Event(), asyncio.Event()

        async def register(*args):
            registering.set()
            await accept.wait()

        manager.call_register_profile.side_effect = register
        start = asyncio.create_task(bt.start_advertising(timeout=60))
        await asyncio.wait_for(registering.wait(), 1)
        await asyncio.sleep(0)
        assert not start.done()
        accept.set()
        task = await asyncio.wait_for(start, 0.5)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    manager.call_unregister_profile.assert_awaited_once_with("/tftpush/bmw")
    bus.disconnect.assert_called_once()


def test_slow_registration_continues_on_same_task(profile):
    manager, bus = profile

    async def run():
        accept = asyncio.Event()

        async def register(*args):
            await accept.wait()

        manager.call_register_profile.side_effect = register
        task = await asyncio.wait_for(bt.start_advertising(timeout=0), 0.5)
        assert not task.done()
        accept.set()
        await asyncio.sleep(0)
        manager.call_register_profile.assert_awaited_once()
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    manager.call_unregister_profile.assert_awaited_once()
    bus.disconnect.assert_called_once()


def test_failed_registration_returns_failed_task_for_daemon_retry(profile):
    manager, bus = profile
    manager.call_register_profile.side_effect = OSError("BlueZ unavailable")

    async def run():
        task = await asyncio.wait_for(bt.start_advertising(timeout=60), 0.5)
        assert task.done() and isinstance(task.exception(), OSError)

    asyncio.run(run())
    bus.disconnect.assert_called_once()


def test_cancel_during_registration_releases_bus(profile):
    manager, bus = profile

    async def run():
        registering = asyncio.Event()

        async def register(*args):
            registering.set()
            await asyncio.Future()

        manager.call_register_profile.side_effect = register
        start = asyncio.create_task(bt.start_advertising())
        await asyncio.wait_for(registering.wait(), 1)
        start.cancel()
        with pytest.raises(asyncio.CancelledError):
            await start
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())
    bus.disconnect.assert_called_once()
