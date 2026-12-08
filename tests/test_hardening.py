"""Robustness fixes: malformed input from the TFT or the dongle must never stop the box."""
import pytest

from tftpush import ice, ice_dialog
from tftpush.fake_tft import FakeIceTft


def _exchange(phone, tft, to_phone, to_tft, rounds=20):
    events = []
    for _ in range(rounds):
        while to_phone:
            events += phone.receive(to_phone.pop(0))
        while to_tft:
            tft.receive(to_tft.pop(0))
        if any(isinstance(e, ice_dialog.WifiDirect) for e in events):
            break
    return events


@pytest.mark.parametrize("bad", [
    ice.frame(0, b"\x01"),                       # a request cut short
    ice.frame(0, b"\x01\x00\x00\x00\x05\xff\xfe\xfd\xfc\xfb"),  # non-UTF-8 identity name
])
def test_a_malformed_ice_frame_does_not_stop_the_dialog(bad):
    to_tft, to_phone = [], []
    phone = ice_dialog.IceDialog(send=to_tft.append)
    tft = FakeIceTft(send=to_phone.append)
    tft.open()
    to_phone.insert(0, bad)
    events = _exchange(phone, tft, to_phone, to_tft)
    assert any(isinstance(e, ice_dialog.Note) and "malformed" in e.text for e in events)
    assert [e for e in events if isinstance(e, ice_dialog.WifiDirect)] == [
        ice_dialog.WifiDirect("BMW-TFT-FAKE", "12345670")]


# --- mySPIN ------------------------------------------------------------------

import asyncio
import socket

from tftpush import myspin, session
from tftpush.fake_tft import client_init
from tftpush.myspin import Packet


def _v2_ready_protocol():
    sent = []
    p = myspin.Protocol(sent.append, clock=lambda: 0)
    p.receive(Packet(myspin.T_CLIENT_VERSION, myspin.Writer().u16(2).u16(0).u16(0).build()))
    p.receive(Packet(myspin.T_CLIENT_INIT, client_init(800, 480)))
    p.receive(Packet(myspin.T_CLIENT_READY, b"\x01"))
    return p


def _frame_request(width, height):
    w = myspin.Writer().i32(0).u16(0).u16(0).u16(width).u16(height).u8(0)
    return Packet(myspin.T_FRAME_REQUEST, w.build())


@pytest.mark.parametrize("width,height", [(30000, 30000), (65535, 1), (4096, 4096)])
def test_an_oversized_frame_request_falls_back_to_the_screen_size(width, height):
    p = _v2_ready_protocol()
    events = p.receive(_frame_request(width, height))
    req = events[0].data
    assert (req.width, req.height) == (800, 480)  # the whole screen, as ClientInit described it


def test_a_normal_frame_request_is_kept():
    p = _v2_ready_protocol()
    req = p.receive(_frame_request(640, 480))[0].data
    assert (req.width, req.height) == (640, 480)


def test_a_non_utf8_string_does_not_raise():
    raw = b"\xff\xfeAB"
    data = myspin.Writer().u8(1).u16(len(raw)).bytes(raw).build()
    assert myspin.Reader(data).string().endswith("AB")


def test_the_mySPIN_socket_gives_up_on_unacknowledged_data():
    """A dead Wi-Fi Direct link with frames still unacknowledged must not leave drain()
    blocked for the ~15 minutes of TCP retries: the kernel drops the socket much sooner."""
    seen = {}

    async def go():
        async def handle(reader, writer):
            await asyncio.sleep(5)
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        s = session.Session(lambda scr: None)
        orig = asyncio.open_connection

        async def spy(*a, **kw):
            r, w = await orig(*a, **kw)
            seen["sock"] = w.get_extra_info("socket")
            return r, w
        asyncio.open_connection = spy
        try:
            task = asyncio.create_task(s.run("127.0.0.1", port, idle_timeout=0.3))
            await asyncio.sleep(0.1)
            seen["timeout"] = seen["sock"].getsockopt(socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT)
            seen["keepalive"] = seen["sock"].getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            task.cancel()
        finally:
            asyncio.open_connection = orig
            server.close()

    asyncio.run(go())
    assert 0 < seen["timeout"] <= session.TCP_USER_TIMEOUT_MS
    assert seen["keepalive"] == 1


# --- frozen CarPlay picture ------------------------------------------------------

from tftpush.carlinkit.dongle import DongleNotFound
from tftpush.carplay import CarPlay, CarPlaySettings


def _cp_with_picture(stale_after=20.0):
    now = [1000.0]

    def nothing():
        raise DongleNotFound("none")

    cp = CarPlay(CarPlaySettings(stale_after=stale_after), open_transport=nothing)
    cp.clock = lambda: now[0]
    cp.state = "connected"
    cp.video._latest = object()          # a decoded picture is on screen
    cp.video.last_frame_at = now[0]
    return cp, now


def test_a_picture_that_stops_updating_is_replaced_by_a_frozen_card():
    cp, now = _cp_with_picture()
    src = cp.source()
    assert cp.live
    v = src.version
    now[0] += 19
    assert not cp.check_stale() and cp.live
    now[0] += 2
    assert cp.check_stale()              # changed: the sessions must re-send
    assert not cp.live and src.version != v
    assert cp.screen().title == "CarPlay picture frozen"


def test_the_picture_comes_back_when_frames_resume():
    cp, now = _cp_with_picture()
    now[0] += 30
    cp.check_stale()
    assert not cp.live
    cp.video.last_frame_at = now[0]      # the decoder got a new frame
    assert cp.check_stale() and cp.live


def test_the_frozen_check_can_be_switched_off():
    cp, now = _cp_with_picture(stale_after=0)
    now[0] += 3600
    assert not cp.check_stale() and cp.live


def test_stale_after_comes_from_the_config():
    assert CarPlaySettings.from_config({}).stale_after == 60.0
    assert CarPlaySettings.from_config({"CARPLAY_STALE": "0"}).stale_after == 0
    assert CarPlaySettings.from_config({"CARPLAY_STALE": "45"}).stale_after == 45


# --- dongle and audio --------------------------------------------------------------

import struct
import threading
import time

from tftpush import carplay_audio
from tftpush.carlinkit import protocol as P
from tftpush.carlinkit.dongle import Dongle
from tftpush.carplay_audio import AudioOut


def test_an_error_in_the_event_handler_does_not_reach_the_dongle_loop():
    """Any exception out of _handle() resets the USB dongle; one bad audio chunk or a full
    SD card must not do that over and over."""
    def boom(ev):
        raise KeyError("x")

    d = Dongle(P.DongleConfig(width=320, height=80, fps=30), boom, open_transport=lambda: None)
    d._handle(P.Message(P.MsgType.AUDIO, struct.pack("<IfI", 4, 1.0, 1) + b"\x01\x02"))
    assert d.handler_errors == 1


def test_a_bad_custom_audio_command_does_not_raise(tmp_path):
    out = AudioOut("tee {x}")       # {x} is not a known field
    head = struct.pack("<IfI", 4, 1.0, 1)
    out.handle(P.parse(P.Message(P.MsgType.AUDIO, head + b"\x01\x02" * 50)))
    out.close()
    assert out.chunks == 0


def test_the_volume_check_runs_off_the_event_loop(monkeypatch):
    """wpctl can take up to 2 x 5 s; the asyncio loop also serves the bike's frames and keys."""
    started = threading.Event()
    release = threading.Event()

    def slow():
        started.set()
        release.wait(2)

    monkeypatch.setattr(carplay_audio, "ensure_volume", slow)
    t0 = time.monotonic()
    carplay_audio.ensure_volume_soon()
    assert started.wait(1)
    assert time.monotonic() - t0 < 0.5
    carplay_audio.ensure_volume_soon()    # one at a time: no second thread while one runs
    release.set()


# --- handlebar keys --------------------------------------------------------------

from tftpush.carplay_input import KeyRelay
from tftpush.myspin import Key, KeyAction, KeyInput


def test_a_session_drop_mid_press_releases_select():
    sent = []
    r = KeyRelay(sent.append)
    r.handle(KeyInput(Key.RIGHT, KeyAction.PRESS))
    assert sent == [P.Cmd.SELECT_DOWN]
    assert r.release_all() == [P.Cmd.SELECT_UP]
    assert sent == [P.Cmd.SELECT_DOWN, P.Cmd.SELECT_UP]
    # nothing held any more: a late RELEASE sends nothing, a second release_all neither
    assert r.handle(KeyInput(Key.RIGHT, KeyAction.RELEASE)) == []
    assert r.release_all() == []


def test_release_all_forgets_a_held_back_key():
    sent = []
    now = [0.0]
    r = KeyRelay(sent.append, clock=lambda: now[0])
    r.handle(KeyInput(Key.LEFT, KeyAction.PRESS))
    r.release_all()
    now[0] += 5
    # the RELEASE of a press from the previous session must not count as a long press (home)
    assert r.handle(KeyInput(Key.LEFT, KeyAction.RELEASE)) == [P.Cmd.BACK]


def test_carplay_releases_keys_when_the_bike_session_ends():
    cp, _ = _cp_with_picture()
    sent = []
    cp.keys = KeyRelay(sent.append)
    cp.on_key(KeyInput(Key.RIGHT, KeyAction.PRESS))
    cp.session_ended()
    assert sent == [P.Cmd.SELECT_DOWN, P.Cmd.SELECT_UP]


# --- capture logs ------------------------------------------------------------------

import os

from tftpush.capture import Capture


def test_old_capture_logs_are_removed(tmp_path):
    for i in range(30):
        f = tmp_path / f"session-2026{i:04d}-000000.log"
        f.write_text("x")
        os.utime(f, (i, i))
        h = f.with_suffix(".h264")
        h.write_text("y")
        os.utime(h, (i, i))
    (tmp_path / "dongle-old.log").write_text("other prefix")
    os.utime(tmp_path / "dongle-old.log", (0, 0))
    c = Capture(tmp_path, keep=10)
    c.close()
    logs = sorted(p.name for p in tmp_path.glob("session-*.log"))
    assert len(logs) == 10 and c.path.name in logs
    assert "session-20260029-000000.log" in logs and "session-20260000-000000.log" not in logs
    assert len(list(tmp_path.glob("session-*.h264"))) <= 10
    assert (tmp_path / "dongle-old.log").exists()   # each prefix keeps its own


@pytest.mark.parametrize("cmd", ["tee {rate.x}", "tee {rate[0]}"])
def test_other_bad_audio_templates_do_not_raise(cmd):
    out = AudioOut(cmd)
    out.handle(P.parse(P.Message(P.MsgType.AUDIO, struct.pack("<IfI", 4, 1.0, 1) + b"\x01\x02" * 50)))
    out.close()
    assert out.chunks == 0


def test_the_stale_flag_clears_when_the_phone_leaves():
    cp, now = _cp_with_picture()
    now[0] += 30
    cp.check_stale()
    assert cp.stale
    cp._on_state("waiting")
    assert not cp.stale and not cp.check_stale()


def test_a_reset_does_not_leave_an_old_frame_time():
    cp, _ = _cp_with_picture()
    cp.video.last_frame_at = 0.0
    cp.video.reset()
    assert cp.video.last_frame_at > 0
