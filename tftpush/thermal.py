"""Pi temperature and power health, for reading after a ride.

Under the seat on a hot day a Pi 4 slows itself down (choppier picture), and a weak
12 V -> 5 V converter or battery shows as under-voltage (random resets, SD corruption).
Neither is visible on the bike. This logs a line when something changes, plus the ride's
maximum every few minutes:   journalctl -u tftpush | grep thermal
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path
from typing import Callable

log = logging.getLogger("tftpush.thermal")

TEMP_PATH = Path("/sys/class/thermal/thermal_zone0/temp")
THROTTLED_PATH = Path("/sys/devices/platform/soc/soc:firmware/get_throttled")

# get_throttled bits: 0-3 happening now, 16-19 happened since boot
FLAGS = {0: "under-voltage", 1: "ARM frequency capped", 2: "throttled", 3: "soft temperature limit"}
WARN_AT = 75.0  # deg C; the Pi 4 starts slowing down at 80-85


def read_temp(path: Path = TEMP_PATH) -> float | None:
    try:
        return int(path.read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def read_throttled(path: Path = THROTTLED_PATH,
                   run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> int | None:
    """The firmware's throttle bits, from sysfs or else `vcgencmd get_throttled`."""
    try:
        return int(path.read_text().strip(), 16)
    except (OSError, ValueError):
        pass
    try:
        out = run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5).stdout
        return int(out.strip().split("=", 1)[1], 16)
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return None


def describe(bits: int, now: bool = True) -> list[str]:
    shift = 0 if now else 16
    return [name for bit, name in FLAGS.items() if bits & (1 << (bit + shift))]


class ThermalWatch:
    def __init__(self, warn_at: float = WARN_AT,
                 temp: Callable[[], float | None] = read_temp,
                 throttled: Callable[[], int | None] = read_throttled) -> None:
        self.warn_at = warn_at
        self._temp = temp
        self._throttled = throttled
        self.max_temp: float | None = None
        self.hot = False
        self.now_flags: frozenset[str] = frozenset()
        self.seen_flags: frozenset[str] = frozenset()

    def sample(self) -> list[str]:
        """Read once; returns the warnings to log (only what changed since the last sample)."""
        out: list[str] = []
        t = self._temp()
        if t is not None:
            self.max_temp = t if self.max_temp is None else max(self.max_temp, t)
            if t >= self.warn_at and not self.hot:
                self.hot = True
                out.append(f"Pi is hot: {t:.1f} C (it slows down from about 80 C; give it air or a heatsink)")
            elif t < self.warn_at - 5 and self.hot:
                self.hot = False
                out.append(f"Pi cooled down to {t:.1f} C")
        bits = self._throttled()
        if bits is not None:
            now = frozenset(describe(bits))
            started = sorted(now - self.now_flags)
            if started:
                hint = " (power supply too weak: check the converter or battery, 3 A or more)" \
                    if "under-voltage" in started else ""
                out.append("now: " + ", ".join(started) + hint)
            self.now_flags = now
            self.seen_flags = self.seen_flags | now | frozenset(describe(bits, now=False))
        return out

    def summary(self) -> str:
        temp = f"max {self.max_temp:.1f} C" if self.max_temp is not None else "temperature unknown"
        seen = ", ".join(sorted(self.seen_flags)) or "no throttling or under-voltage"
        return f"{temp}; since power-up: {seen}"


async def watch(w: ThermalWatch | None = None, every: float = 30.0, summary_every: int = 20) -> None:
    """Sample every `every` s; log changes at once and a summary every `summary_every` samples."""
    w = w or ThermalWatch()
    n = 0
    while True:
        try:
            for msg in w.sample():
                log.warning("thermal: %s", msg)
            if n % summary_every == 0:
                log.info("thermal: %s", w.summary())
        except Exception as exc:  # noqa: BLE001 - a health log must never stop the box
            log.warning("thermal: check failed: %s", exc)
        n += 1
        await asyncio.sleep(every)
