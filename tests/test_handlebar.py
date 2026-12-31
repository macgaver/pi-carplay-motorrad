"""Boot file, dashboard and handlebar events must agree on one KEYMAP."""
from pathlib import Path

import pytest

from tftpush.auto import parse_config
from tftpush.carlinkit.protocol import Cmd
from tftpush.carplay import CarPlaySettings
from tftpush.carplay_input import KeyRelay
from tftpush.myspin import Key, KeyAction, KeyInput


def relay(text):
    config = CarPlaySettings.from_config(parse_config(text))
    now = [0.0]
    sent = []
    return KeyRelay(sent.append, config.keymap, clock=lambda: now[0]), sent, now


@pytest.mark.parametrize("mapping,expected", [
    ("", [Cmd.RIGHT, Cmd.LEFT, Cmd.RIGHT, Cmd.LEFT]),
    ("WHEEL+=left,WHEEL-=right", [Cmd.LEFT, Cmd.RIGHT, Cmd.RIGHT, Cmd.LEFT]),
    ("UP=left,DOWN=right", [Cmd.RIGHT, Cmd.LEFT, Cmd.LEFT, Cmd.RIGHT]),
    ("WHEEL+=left,WHEEL-=right,UP=left,DOWN=right", [Cmd.LEFT, Cmd.RIGHT, Cmd.LEFT, Cmd.RIGHT]),
])
def test_boot_file_directions_without_dashboard(mapping, expected):
    template = (Path(__file__).parents[1] / "image/bootfs/bmw-carplay.txt").read_text()
    assert parse_config(template)["WEB_PASSWORD"] == ""
    assert template.splitlines().count("KEYMAP=") == 1
    keys, sent, _ = relay(template.replace("\nKEYMAP=\n", "\nKEYMAP=" + mapping + "\n"))
    for key in (Key.ROTATE_CW, Key.ROTATE_CCW, Key.UP, Key.DOWN):
        keys.handle(KeyInput(key, KeyAction.PRESS))
        keys.handle(KeyInput(key, KeyAction.RELEASE))
    assert sent == expected


@pytest.mark.parametrize("key", [Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT, Key.BACK, Key.OK])
def test_tap_and_hold_are_mutually_exclusive(key):
    keys, sent, now = relay(f"KEYMAP={key.name}=select,{key.name}_LONG=siri")
    press, release, click, hold, abort = [KeyInput(key, action) for action in
                                          (KeyAction.PRESS, KeyAction.RELEASE, KeyAction.CLICK,
                                           KeyAction.LONG_PRESS, KeyAction.ABORT)]
    keys.handle(press)
    assert not sent
    keys.handle(release)
    keys.handle(click)
    assert sent == [Cmd.SELECT_DOWN, Cmd.SELECT_UP] * 2
    sent.clear()
    keys.handle(press)
    now[0] = 0.8
    keys.handle(release)
    keys.handle(press)
    keys.handle(hold)
    keys.handle(hold)
    keys.handle(release)
    keys.handle(hold)
    keys.handle(abort)
    assert sent == [Cmd.SIRI] * 3
    sent.clear()
    keys.handle(press)
    keys.handle(abort)
    keys.handle(release)
    keys.handle(press)
    assert keys.release_all() == []
    keys.handle(release)
    assert not sent


def test_default_select_stays_immediate_and_long_action_can_be_disabled():
    keys, sent, _ = relay("KEYMAP=LEFT_LONG=none,UP_LONG=select,RIGHT_LONG=bogus")
    assert keys.handle(KeyInput(Key.RIGHT, KeyAction.PRESS)) == [Cmd.SELECT_DOWN]
    assert keys.release_all() == [Cmd.SELECT_UP]
    assert keys.handle(KeyInput(Key.LEFT, KeyAction.LONG_PRESS)) == []
    assert keys.handle(KeyInput(Key.UP, KeyAction.LONG_PRESS)) == [Cmd.SELECT_DOWN, Cmd.SELECT_UP]
    assert keys.handle(KeyInput(Key.UP, KeyAction.RELEASE)) == []


def test_invalid_raw_codes_keep_defaults_and_do_not_delay_a_tap():
    keys, sent, _ = relay("KEYMAP=UP_LONG=4294967296,UP=invalid,DOWN=999")
    keys.handle(KeyInput(Key.UP, KeyAction.PRESS))
    keys.handle(KeyInput(Key.DOWN, KeyAction.CLICK))
    assert sent == [Cmd.RIGHT, 999]
