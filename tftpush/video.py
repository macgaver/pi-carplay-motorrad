"""Live H.264 from the dongle -> newest decoded picture -> JPEG at whatever size a TFT screen
asks for.

Decoding runs in its own thread (PyAV/libavcodec releases the GIL). Every packet is decoded,
because H.264 pictures depend on earlier ones, but only the newest picture is kept. JPEGs are
made ahead: an encoder thread turns each new picture into a JPEG for every screen size the
TFT asked for lately, so a FrameRequest finds the newest picture encoded or nearly so instead
of starting the RGB conversion + JPEG (~35-45 ms on the Pi 4) only then. Cached per size and
picture version. Always the newest picture: handing out a JPEG made ahead but one TFT cycle
old (100-150 ms) looked fluid-then-frozen on the bike (2026-12-15), though fps was similar.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

from PIL import Image

from .frames import JpegEncoder
from .myspin import KeyInput

log = logging.getLogger("tftpush.video")

_RESET = object()


def nal_types(data: bytes) -> set[int]:
    types = set()
    i = 0
    while True:
        i = data.find(b"\x00\x00\x01", i)
        if i < 0 or i + 3 >= len(data):
            return types
        types.add(data[i + 3] & 0x1F)
        i += 3


def has_keyframe(data: bytes) -> bool:
    return 5 in nal_types(data)


# A screen size the TFT has not asked for in this long is no longer made ahead (the rider
# switched screens, or the status cards are showing).
AHEAD_FOR = 2.0


def rgb_image(frame, width: int | None = None, height: int | None = None) -> Image.Image:
    """Decoded picture -> RGB Image, scaled if asked. Same pixels as frame.to_image(), with one
    copy less: the Image reads the converted frame's memory (~4 ms less at 1920x464 on the Pi)."""
    if width is None or (width, height) == (frame.width, frame.height):
        f = frame.reformat(format="rgb24")
    else:
        f = frame.reformat(width=width, height=height, format="rgb24")
    p = f.planes[0]
    return Image.frombuffer("RGB", (f.width, f.height), p, "raw", "RGB", p.line_size, 1)


def map_center(pic: Image.Image) -> int:
    """x of the middle of CarPlay's map area, for the small square nav cut.

    Full-screen apps (Maps, Waze) fill the width: the middle of the picture. The CarPlay
    dashboard puts the map on the left and widgets on the right, separated by a dark gap
    of the wallpaper (x 1442-1448 of 1920, measured 2026-11-22); the map, and its position
    arrow, are centred between the dock (to x 101) and that gap.
    """
    w, h = pic.size
    x0 = int(w * 0.6)
    band = pic.crop((x0, 0, int(w * 0.85), h)).convert("L").resize((int(w * 0.85) - x0, 16), Image.NEAREST)
    px = band.load()
    for x in range(band.width):
        if sum(1 for y in range(16) if px[x, y] < 60) >= 14:
            return (round(w * 101 / 1920) + x0 + x) // 2
    return w // 2


class LiveVideo:
    """decoder: "sw" (libavcodec h264, low delay: the default), "hw" (h264_v4l2m2m, the
    Pi 4's /dev/video10, software if it can't open), or "auto" (same as hw).

    Measured on the Pi 4 (2026-11-19, 1920x480): software 3.4 ms/frame and one frame of
    delay (that delay was the stream parser, gone since 2026-12-15, see _packets); hardware 6.9 ms/frame and it holds back up to 22 frames before giving any out.
    CarPlay only sends frames when the screen changes, so the hardware decoder would leave
    the TFT on an old picture. Keep "sw"."""

    def __init__(self, request_keyframe: Callable[[], object] = lambda: None, decoder: str = "sw",
                 encoder: JpegEncoder | None = None, max_backlog: int = 30,
                 sharp_encoder: JpegEncoder | None = None, settle: float = 0.4,
                 narrow_view: str = "center", narrow_cut: float = 1.0, ahead: bool = True) -> None:
        self._request_keyframe = request_keyframe
        # A screen much narrower than the picture (the bike's small 640x640 nav box, the
        # CarPlay picture is 4:1): cut a piece of that shape out of the picture, full height,
        # at the left / center / right, instead of shrinking all of it into a thin strip.
        # "fit" keeps the whole picture, letterboxed.
        self.narrow_view = narrow_view
        self.narrow_cut = narrow_cut  # height of the cut / picture height (smaller = bigger)
        self.decoder_pref = decoder
        self.encoder = encoder or JpegEncoder()
        # Small frames while the picture moves (fps), then -- once nothing new has come for
        # `settle` s -- the same picture once more from `sharp_encoder` (up to the TFT's cap):
        # at the fast size CarPlay was quality ~22, banded gradients (bike, 2026-11-20).
        self.sharp_encoder = sharp_encoder
        self.settle = settle
        self.sharp = False
        self.max_backlog = max_backlog
        self.version = 0
        self.last_frame_at = 0.0
        self.size: tuple[int, int] | None = None
        self.decoder_name = ""
        self.frames_decoded = 0
        self.errors = 0
        self._latest = None  # av.VideoFrame
        self._stream = 0  # reset invalidates work already running outside the lock
        self._lock = threading.Lock()
        self._q: queue.Queue = queue.Queue()
        self._listeners: list[Callable[[], None]] = []
        self._thread: threading.Thread | None = None
        self._need_key = True
        self._last_key_request = 0.0
        self._cache: dict[tuple[int, int], tuple[int, bytes]] = {}
        self._held = b""  # a dongle message with no picture yet, decoded with the next one
        # Encode-ahead (see the module docstring). _cv shares _lock: picture, cache, sizes and
        # in-flight encodes change together. _inflight: size -> version being encoded, so a
        # FrameRequest waits for that encode instead of doing the same work again.
        self.ahead = ahead
        self._cv = threading.Condition(self._lock)
        self._wanted: dict[tuple[int, int], float] = {}
        self._inflight: dict[tuple[int, int], int] = {}
        self._ahead_dirty = False
        self._closed = False
        self._ahead_thread: threading.Thread | None = None
        # size -> picture version of the JPEG last handed out by jpeg()
        self._served: dict[tuple[int, int], int] = {}
        self.encodes = 0
        self.encode_seconds = 0.0
        self._stats_decoded = 0

    # -- input (any thread) ------------------------------------------------------------------

    def feed(self, data: bytes) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="video-decode", daemon=True)
            self._thread.start()
        if self._q.qsize() >= self.max_backlog:
            # Decoder can't keep up: throw the backlog away and restart from a keyframe.
            self._drain(keep_reset=True)
            self._need_key = True
            self._ask_keyframe("decoder backlog")
        if self._need_key:
            if not has_keyframe(data):
                self._ask_keyframe("waiting for a keyframe")
                return
            self._need_key = False
        self._q.put(data)

    def reset(self) -> None:
        """The phone went away: forget the picture; the next stream starts from a keyframe."""
        self._drain()
        with self._lock:
            self._stream += 1
            self._need_key = True
            self._latest = None
            self.size = None
            self.version += 1
            self.last_frame_at = time.monotonic()  # a new stream is not "frozen" yet
            self._cache.clear()
            self._served.clear()
        self._q.put(_RESET)
        self._notify()

    def close(self) -> None:
        self._q.put(None)
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    def add_listener(self, cb: Callable[[], None]) -> None:
        self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[], None]) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    def _drain(self, *, keep_reset: bool = False) -> None:
        # Dropping a backlog must still leave the next stream a clean decoder.
        pending_reset = False
        try:
            while True:
                if self._q.get_nowait() is _RESET:
                    pending_reset = True
        except queue.Empty:
            if keep_reset and pending_reset:
                self._q.put(_RESET)

    def _ask_keyframe(self, why: str) -> None:
        now = time.monotonic()
        if now - self._last_key_request >= 1.0:
            self._last_key_request = now
            log.debug("asking for a keyframe: %s", why)
            self._request_keyframe()

    def _notify(self) -> None:
        """New picture (or picture state): wake the encode-ahead thread first, so it starts
        the JPEG before the session's listener asks for it."""
        with self._cv:
            self._ahead_dirty = True
            self._cv.notify_all()
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                log.exception("video listener failed")

    # -- decoding thread --------------------------------------------------------------------

    def _open(self, prefer_hw: bool):
        import av

        names = (["h264_v4l2m2m"] if prefer_hw else []) + ["h264"]
        for name in names:
            try:
                ctx = av.CodecContext.create(name, "r")
                if name == "h264":
                    ctx.flags |= getattr(av.codec.context.Flags, "low_delay", 0) or 0
                    ctx.thread_count = 1
                ctx.open()
                if name != self.decoder_name:
                    log.info("H.264 decoder: %s", name)
                self.decoder_name = name
                return ctx
            except Exception as exc:  # noqa: BLE001 - try the next decoder
                log.warning("H.264 decoder %s unavailable: %s", name, exc)
        raise RuntimeError("no H.264 decoder available")

    def _packets(self, data: bytes) -> list:
        """One dongle message = one whole picture: decode it as one packet. Not through
        ctx.parse(): the parser only ends a picture when the next one starts, so every picture
        came out one dongle message late. CarPlay sends nothing while the screen is still, so
        a joystick move stayed invisible until the next move, then the menu seemed to jump
        (bike, 2026-12-15). A message with no picture in it (stream settings only) is held and
        sent with the next one."""
        import av

        data = self._held + data
        if not nal_types(data) & {1, 5}:      # no coded slice (non-IDR / IDR) yet
            self._held = data
            return []
        self._held = b""
        return [av.Packet(data)]

    def _run(self) -> None:
        prefer_hw = self.decoder_pref in ("hw", "auto")
        ctx = self._open(prefer_hw)
        errors_in_row = 0
        while True:
            # Snapshot before dequeue so even a reset just after get() is detected.
            stream = self._stream
            waiting = self.sharp_encoder is not None and not self.sharp and self._latest is not None
            try:
                item = self._q.get(timeout=self.settle if waiting else None)
            except queue.Empty:
                with self._lock:
                    if stream != self._stream:
                        continue
                    self.sharp = True
                    self.version += 1
                self._notify()
                continue
            if item is None:
                return
            if item is _RESET:
                ctx = self._open(prefer_hw)
                self._held = b""
                errors_in_row = 0
                continue
            try:
                for pkt in self._packets(item):
                    for frame in ctx.decode(pkt):
                        with self._lock:
                            if stream != self._stream:
                                break
                            self._latest = frame
                            self.sharp = False
                            self.size = (frame.width, frame.height)
                            self.version += 1
                            self.last_frame_at = time.monotonic()
                            self.frames_decoded += 1
                        self._notify()
                errors_in_row = 0
            except Exception as exc:  # noqa: BLE001 - corrupt or partial data
                with self._lock:
                    if stream != self._stream:
                        continue
                    self._need_key = True
                self.errors += 1
                errors_in_row += 1
                log.debug("decode error: %s", exc)
                self._ask_keyframe("decode error")
                if errors_in_row >= 5 and self.decoder_name != "h264":
                    log.warning("hardware decoder keeps failing; using software decoding")
                    prefer_hw = False
                    ctx = self._open(False)
                    errors_in_row = 0

    # -- output (session worker threads) ------------------------------------------------------

    @property
    def has_picture(self) -> bool:
        return self._latest is not None

    def add_key(self, key: KeyInput) -> None:
        pass

    def image(self, w: int, h: int) -> Image.Image | None:
        with self._lock:
            frame = self._latest
        if frame is None:
            return None
        return self._picture(frame, w, h)

    def _picture(self, frame, w: int, h: int) -> Image.Image:
        fw, fh = frame.width, frame.height
        if self.narrow_view != "fit" and w / h < 0.75 * fw / fh:
            return self._cut(frame, w, h)
        scale = min(w / fw, h / fh)
        tw, th = max(2, round(fw * scale)) & ~1, max(2, round(fh * scale)) & ~1
        pic = rgb_image(frame, tw, th)
        if pic.size == (w, h):
            return pic
        out = Image.new("RGB", (w, h), (0, 0, 0))
        out.paste(pic, ((w - pic.width) // 2, (h - pic.height) // 2))
        return out

    def _cut(self, frame, w: int, h: int) -> Image.Image:
        fw, fh = frame.width, frame.height
        ch = max(2, min(fh, round(fh * self.narrow_cut)))
        cw = min(fw, round(ch * w / h))
        pic = rgb_image(frame)
        if self.narrow_view == "left":
            x = 0
        elif self.narrow_view == "right":
            x = fw - cw
        else:
            x = min(max(0, map_center(pic) - cw // 2), fw - cw)
        y = (fh - ch) // 2
        return pic.crop((x, y, x + cw, y + ch)).resize((w, h), Image.BILINEAR)

    def _make(self, size: tuple[int, int]) -> None:
        """Encode the newest picture for `size` into the cache, unless it is there already or
        another thread is encoding it. Called by the ahead thread and by jpeg()."""
        with self._lock:
            stream = self._stream
            frame, version, sharp = self._latest, self.version, self.sharp
            cached = self._cache.get(size)
            if frame is None or (cached and cached[0] >= version) or self._inflight.get(size, -1) >= version:
                return
            self._inflight[size] = version
        data = None
        t0 = time.perf_counter()
        try:
            img = self._picture(frame, *size)
            enc = self.sharp_encoder if sharp and self.sharp_encoder is not None else self.encoder
            data = enc.encode(img, size)
        finally:
            with self._cv:
                if self._inflight.get(size) == version:
                    del self._inflight[size]
                cached = self._cache.get(size)
                if data is not None:
                    self.encodes += 1
                    self.encode_seconds += time.perf_counter() - t0
                    if stream == self._stream and (cached is None or cached[0] < version):
                        self._cache[size] = (version, data)
                self._cv.notify_all()

    def _ahead_run(self) -> None:
        while True:
            with self._cv:
                while not self._ahead_dirty and not self._closed:
                    self._cv.wait()
                if self._closed:
                    return
                self._ahead_dirty = False
                now = time.monotonic()
                sizes = [s for s, t in self._wanted.items() if now - t < AHEAD_FOR]
            for size in sizes:
                try:
                    self._make(size)
                except Exception:  # noqa: BLE001 - the next request encodes it in jpeg()
                    log.exception("encode-ahead failed for %dx%d", *size)

    def jpeg(self, w: int | None = None, h: int | None = None) -> bytes | None:
        """JPEG of the newest picture at w x h: from the cache when the ahead thread already
        made it, after waiting for it when it is being made, else encoded here."""
        w, h = w or (self.size or (1280, 480))[0], h or (self.size or (1280, 480))[1]
        size = (w, h)
        deadline = time.monotonic() + 1.0
        with self._cv:
            self._wanted[size] = time.monotonic()
            if self.ahead and not self._closed and (self._ahead_thread is None or not self._ahead_thread.is_alive()):
                self._ahead_thread = threading.Thread(target=self._ahead_run, name="video-encode", daemon=True)
                self._ahead_thread.start()
            version = self.version
            while self._inflight.get(size, -1) >= version and time.monotonic() < deadline:
                self._cv.wait(0.05)
            cached = self._cache.get(size)
            if cached and cached[0] >= version:
                self._served[size] = cached[0]
                return cached[1]
            if self._latest is None:
                return None
        self._make(size)
        with self._lock:
            cached = self._cache.get(size)
            if cached:
                self._served[size] = cached[0]
            return cached[1] if cached else None

    def served_version(self, w: int, h: int) -> int | None:
        """Picture version of the JPEG jpeg(w, h) last handed out (older than `version` if a
        new picture came while it was encoded: the session then sends again)."""
        with self._lock:
            return self._served.get((w, h))

    def take_stats(self) -> tuple[int, int, float]:
        """(pictures decoded, JPEGs encoded, seconds spent encoding) since the last call."""
        with self._lock:
            out = (self.frames_decoded - self._stats_decoded, self.encodes, self.encode_seconds)
            self._stats_decoded = self.frames_decoded
            self.encodes, self.encode_seconds = 0, 0.0
        return out
