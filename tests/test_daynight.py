"""Automatic CarPlay night mode: sun position, hysteresis, config, and the dongle commands."""
from datetime import datetime, timedelta, timezone

import pytest

from tftpush import daynight
from tftpush.carlinkit import protocol as P
from tftpush.carlinkit.dongle import DongleNotFound
from tftpush.carplay import CarPlay, CarPlaySettings

UTC = timezone.utc
VANCOUVER = (49.28, -123.12)


def test_noon_elevation_matches_the_textbook_value():
    # June solstice, local solar noon at 123.12 W is about 20:12 UTC: 90 - 49.28 + 23.44
    noon = datetime(2026, 6, 21, 20, 12, tzinfo=UTC)
    assert daynight.sun_elevation(*VANCOUVER, noon) == pytest.approx(64.16, abs=0.5)
    # Equator, March equinox, solar noon at Greenwich: sun nearly overhead
    assert daynight.sun_elevation(0.0, 0.0, datetime(2026, 3, 20, 12, 7, tzinfo=UTC)) > 89


@pytest.mark.parametrize("when", [
    datetime(2026, 6, 22, 4, 21, tzinfo=UTC),    # Vancouver sunset 21:21 PDT, June solstice
    datetime(2026, 12, 22, 0, 16, tzinfo=UTC),   # Vancouver sunset 16:16 PST, December
])
def test_elevation_is_about_zero_at_published_sunset(when):
    assert daynight.sun_elevation(*VANCOUVER, when) == pytest.approx(-0.8, abs=1.0)


def test_midnight_is_night_and_noon_is_day():
    assert daynight.sun_elevation(*VANCOUVER, datetime(2026, 6, 22, 8, 0, tzinfo=UTC)) < -10
    assert daynight.sun_elevation(*VANCOUVER, datetime(2026, 12, 21, 20, 0, tzinfo=UTC)) > 10


def test_hysteresis_keeps_the_mode_near_the_horizon():
    assert daynight.is_night(-5.0, previous=False)
    assert not daynight.is_night(5.0, previous=True)
    # between the two thresholds: keep what we had, no flicker at dusk
    assert daynight.is_night(0.0, previous=True)
    assert not daynight.is_night(0.0, previous=False)
    assert daynight.is_night(0.0, previous=None) == (0.0 < 0)


@pytest.mark.parametrize("text,expected", [
    ("49.28,-123.12", (49.28, -123.12)),
    (" 49.28 , -123.12 ", (49.28, -123.12)),
    ("49.28 -123.12", (49.28, -123.12)),
    ("", None), ("Vancouver", None), ("95,10", None), ("10,190", None), ("1,2,3", None),
])
def test_parse_location(text, expected):
    assert daynight.parse_location(text) == expected


def test_clock_synced_reads_the_timesyncd_flag(tmp_path):
    assert not daynight.clock_synced(tmp_path / "synchronized")
    (tmp_path / "synchronized").touch()
    assert daynight.clock_synced(tmp_path / "synchronized")


# --- settings ------------------------------------------------------------------------

def test_settings_auto_needs_a_location():
    s = CarPlaySettings.from_config({"CARPLAY_NIGHT": "auto", "LOCATION": "49.28,-123.12"})
    assert s.night_auto and s.location == (49.28, -123.12)
    s = CarPlaySettings.from_config({"CARPLAY_NIGHT": "auto", "LOCATION": ""})
    assert not s.night_auto and not s.night        # no location: day, with a warning
    s = CarPlaySettings.from_config({"CARPLAY_NIGHT": "1"})
    assert s.night and not s.night_auto


# --- CarPlay -----------------------------------------------------------------------

def _cp(start: datetime):
    now = [start]

    def nothing():
        raise DongleNotFound("none")

    settings = CarPlaySettings(night_auto=True, location=VANCOUVER)
    cp = CarPlay(settings, open_transport=nothing, utcnow=lambda: now[0])
    sent = []
    cp.dongle.command = lambda c: sent.append(c) or True
    return cp, now, sent


def test_the_first_dongle_start_already_has_the_right_mode():
    cp, _, _ = _cp(datetime(2026, 6, 22, 8, 0, tzinfo=UTC))       # 01:00 PDT
    assert cp.night and cp.dongle.config.night_mode
    cp, _, _ = _cp(datetime(2026, 6, 21, 20, 0, tzinfo=UTC))      # 13:00 PDT
    assert not cp.night and not cp.dongle.config.night_mode


def test_sunset_switches_to_night_once_and_sunrise_back():
    cp, now, sent = _cp(datetime(2026, 6, 22, 3, 0, tzinfo=UTC))  # 20:00 PDT, sun up
    cp.state = "connected"
    assert not cp.night
    assert not cp.check_night() and sent == []
    now[0] = datetime(2026, 6, 22, 4, 45, tzinfo=UTC)               # 21:45 PDT, after sunset
    assert cp.check_night()
    assert cp.night and sent == [P.Cmd.NIGHT_ON] and cp.dongle.config.night_mode
    assert not cp.check_night() and sent == [P.Cmd.NIGHT_ON]        # once
    now[0] += timedelta(hours=9)                                    # 06:45 PDT, sun up
    assert cp.check_night() and sent == [P.Cmd.NIGHT_ON, P.Cmd.NIGHT_OFF] and not cp.night


def test_a_change_while_the_phone_is_away_is_sent_when_it_connects():
    cp, now, sent = _cp(datetime(2026, 6, 22, 3, 0, tzinfo=UTC))
    cp.state = "waiting"
    now[0] = datetime(2026, 6, 22, 4, 45, tzinfo=UTC)
    assert cp.check_night() and sent == []                          # nobody to tell yet
    assert cp.dongle.config.night_mode                              # but the next start has it
    cp._on_state("connected")
    assert sent[-1] == P.Cmd.NIGHT_ON


def test_fixed_modes_send_nothing():
    def nothing():
        raise DongleNotFound("none")

    cp = CarPlay(CarPlaySettings(night=True), open_transport=nothing)
    sent = []
    cp.dongle.command = lambda c: sent.append(c) or True
    cp._on_state("connected")
    assert not cp.check_night() and P.Cmd.NIGHT_ON not in sent and P.Cmd.NIGHT_OFF not in sent
