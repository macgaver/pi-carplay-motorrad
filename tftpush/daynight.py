"""Day or night from the sun's height at a fixed place, worked out offline.

CARPLAY_NIGHT=auto + LOCATION=lat,lon in bmw-carplay.txt: CarPlay goes dark after sunset
and light after sunrise. Dark maps are easier on the eyes at dusk and compress much better
on the TFT (sharper picture).

The Pi 4 has no battery clock: it knows the time only after syncing over the internet
(home Wi-Fi at power-up) or from an RTC module (DS3231). Started away from home without
one, it runs on the last saved time, so the switch can be off by however long it was
switched off. The log says which it is.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from pathlib import Path

SYNCED_FLAG = Path("/run/systemd/timesync/synchronized")  # systemd-timesyncd, this boot
RTC = Path("/sys/class/rtc/rtc0")                          # a battery clock module, if fitted

# Night below NIGHT_BELOW degrees, day above DAY_ABOVE; in between keep the current mode,
# so it doesn't flicker while the sun sits on the horizon.
NIGHT_BELOW = -1.0
DAY_ABOVE = 1.0


def sun_elevation(lat: float, lon: float, when: datetime) -> float:
    """Sun height above the horizon in degrees (no refraction): the Astronomical
    Almanac's low-precision formulas, good to a few hundredths of a degree."""
    if when.tzinfo is None:
        raise ValueError("when must be timezone-aware")
    t = when.astimezone(timezone.utc)
    jd = t.timestamp() / 86400.0 + 2440587.5
    n = jd - 2451545.0                                   # days since J2000.0
    mean_lon = (280.460 + 0.9856474 * n) % 360
    anomaly = math.radians((357.528 + 0.9856003 * n) % 360)
    ecl_lon = math.radians(mean_lon + 1.915 * math.sin(anomaly) + 0.020 * math.sin(2 * anomaly))
    obliquity = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(obliquity) * math.sin(ecl_lon), math.cos(ecl_lon))
    dec = math.asin(math.sin(obliquity) * math.sin(ecl_lon))
    gmst_hours = (18.697374558 + 24.06570982441908 * n) % 24
    hour_angle = math.radians(gmst_hours * 15 + lon) - ra
    phi = math.radians(lat)
    s = math.sin(phi) * math.sin(dec) + math.cos(phi) * math.cos(dec) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, s))))


def is_night(elevation: float, previous: bool | None) -> bool:
    if elevation < NIGHT_BELOW:
        return True
    if elevation > DAY_ABOVE:
        return False
    return previous if previous is not None else elevation < 0


def parse_location(text: str) -> tuple[float, float] | None:
    """'49.28,-123.12' (or space-separated) -> (lat, lon); None if not a valid place."""
    parts = [p for p in re.split(r"[,\s]+", (text or "").strip()) if p]
    if len(parts) != 2:
        return None
    try:
        lat, lon = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def clock_synced(flag: Path = SYNCED_FLAG) -> bool:
    """Has the clock been set from the internet since power-up?"""
    return flag.exists()


def clock_source(flag: Path = SYNCED_FLAG, rtc: Path = RTC) -> str:
    """For the log: how far to trust the time the switch is based on."""
    if clock_synced(flag):
        return "clock synced from the internet"
    if rtc.exists():
        return "clock from the RTC module"
    return "clock NOT synced (no internet since power-up, no RTC): the switch may be off"
