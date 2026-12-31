"""Synthetic sidebar icons only. No captured phone screens."""
import asyncio
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from tftpush import indicators
from tftpush.carplay import CarPlay, CarPlaySettings
from tftpush.phone_status import PhoneStatus, Reading


def frame(signal=2, battery=50, right=False, light=False, scale=1):
    av = pytest.importorskip("av")
    bg, fg, dim = (220, 10, 175) if light else (30, 250, 70)
    im = Image.new("L", (800, 480), bg)
    d = ImageDraw.Draw(im)
    x = 711 if right else 7
    for i in range(4):
        d.rectangle((x+i*8, 64-i*4, x+i*8+4, 70), fill=fg if i < signal else dim)
    if battery is not None:
        d.rectangle((x+8, 83, x+44, 101), outline=dim, width=1)
        d.rectangle((x+46, 89, x+48, 95), fill=dim)
        d.rectangle((x+10, 85, x+9+round(.33*battery), 99), fill=fg)
    image = im.resize((800*scale, 480*scale), resample=Image.Resampling.NEAREST)
    return av.VideoFrame.from_image(image.convert("RGB")).reformat(format="yuv420p")


@pytest.mark.parametrize("right,light", [(False, False), (True, False), (False, True), (True, True)])
@pytest.mark.parametrize("bars", range(1, 5))
def test_day_night_and_both_sidebar_positions(right, light, bars):
    reading = indicators.estimate(frame(bars, 50, right, light))
    assert reading == Reading(50, bars * 25)


def test_missing_battery_and_unsupported_layouts():
    assert indicators.estimate(frame(4, None)) == Reading(signal=100)
    assert indicators.estimate(frame(0, None)) == Reading()
    assert indicators.estimate(frame().reformat(format="rgb24")) == Reading()
    assert indicators.estimate(frame().reformat(width=320, height=80)) == Reading()


def test_opt_in_and_native_values_take_precedence():
    assert not CarPlaySettings.from_config({}).phone_icons
    assert CarPlaySettings.from_config({"PHONE_ICONS": "on"}).phone_icons
    status = PhoneStatus()
    status.update_icons(Reading(50, 75))
    status.update(Reading(33))
    assert (status.battery, status.signal) == (33, 75)
    status.update(Reading(signal=25))
    status.update_icons(Reading(90, 100))
    assert (status.battery, status.signal) == (33, 25)
    status.phone_gone()
    assert status.icons == status.phone == Reading()


def test_estimate_stability_expiry_and_disconnect(monkeypatch):
    status = PhoneStatus()
    cp = CarPlay(CarPlaySettings(phone_icons=True), phone_status=status)
    cp.clock = lambda: 30
    cp.state = "connected"
    cp.video._latest = object()
    cp.video.last_frame_at = 30
    sample = Mock(return_value=Reading(20, 50))
    monkeypatch.setattr(indicators, "estimate", sample)

    async def run():
        await cp._sample_icons()
        assert status.icons == Reading()
        await cp._sample_icons()
        assert status.icons == Reading(20, 50)
        cp.video.last_frame_at = 0
        await cp._sample_icons()
        assert status.icons == Reading()
        cp.video.last_frame_at = 30
        await cp._sample_icons()
        # A slow sample from an old connection must never reach a new phone.
        async def disconnect(func, frame):
            cp._on_state("absent")
            cp._on_state("connected")
            return Reading(20, 50)
        monkeypatch.setattr(asyncio, "to_thread", disconnect)
        await cp._sample_icons()
        assert status.icons == Reading()
    asyncio.run(run())


@pytest.mark.parametrize("level", [10, 30, 50, 70, 90, 100])
@pytest.mark.parametrize("scale", [1, 2])
def test_battery_estimates(level, scale):
    assert indicators.estimate(frame(3, level, scale=scale)) == Reading(level, 75)
