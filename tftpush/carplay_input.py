"""BMW handlebar keys -> Carlinkit commands, so the rider drives CarPlay like a car's knob.

Wheel events and UP/DOWN are separate. Some TFTs keep the wheel for volume.
Reverse both pairs with KEYMAP=WHEEL+=left,WHEEL-=right,UP=left,DOWN=right.
An explicit button hold (e.g. RIGHT_LONG=siri) delays its tap until release.
Unmodified Select bindings still send a real press/release pair.
"""
from __future__ import annotations

import logging
import time
from typing import Callable

from .carlinkit.protocol import Cmd
from .myspin import Key, KeyAction, KeyInput

log = logging.getLogger("tftpush.carplay_input")

SELECT = -1  # not a dongle command: "push the knob" (select down on press, up on release)

DEFAULT_MAP: dict[str, str] = {
    "WHEEL+": "right",   # CarPlay knob turn: next item
    "WHEEL-": "left",    # previous item
    "UP": "right",       # swapped 2026-11-22 at the rider's request: UP = next item
    "DOWN": "left",      # DOWN = previous item
    "LEFT": "back",
    "RIGHT": "select",
    "OK": "select",
    "BACK": "back",
    "BACK_LONG": "home",
    "OK_LONG": "siri",
}

_KEY_NAMES = {Key.ROTATE_CW: "WHEEL+", Key.ROTATE_CCW: "WHEEL-", Key.UP: "UP", Key.DOWN: "DOWN",
              Key.LEFT: "LEFT", Key.RIGHT: "RIGHT", Key.BACK: "BACK", Key.OK: "OK"}

_CMD_NAMES = {
    "left": Cmd.LEFT, "right": Cmd.RIGHT, "up": Cmd.UP, "down": Cmd.DOWN, "back": Cmd.BACK,
    "home": Cmd.HOME, "select": SELECT, "select_down": Cmd.SELECT_DOWN, "select_up": Cmd.SELECT_UP,
    "play": Cmd.PLAY, "pause": Cmd.PAUSE, "playpause": Cmd.PLAY_PAUSE, "next": Cmd.NEXT,
    "prev": Cmd.PREV, "siri": Cmd.SIRI, "accept": Cmd.ACCEPT_CALL, "reject": Cmd.REJECT_CALL,
    "none": None,
}


BUTTONS = ("UP", "DOWN", "LEFT", "RIGHT", "OK", "BACK")
BINDINGS = ("WHEEL+", "WHEEL-", *BUTTONS, *(name + "_LONG" for name in BUTTONS))
# Raw dongle codes and half of a Select gesture remain file-only.
ACTIONS = tuple(name for name in _CMD_NAMES if name not in ("select_down", "select_up"))


def overrides(text: str) -> dict[str, str]:
    result = {}
    for part in (text or "").split(","):
        key, sep, value = part.partition("=")
        if sep:
            result[key.strip().upper()] = value.strip().lower()
    return result


_DEFAULT_CODES = {key: _CMD_NAMES[value] for key, value in DEFAULT_MAP.items()}


def _custom_codes(text: str) -> dict[str, int | None]:
    result = {}
    for key, value in overrides(text).items():
        if value in _CMD_NAMES:
            result[key] = _CMD_NAMES[value]
        elif value.isdecimal() and len(value) <= 10 and int(value) <= 0xFFFFFFFF:
            result[key] = int(value)
        else:
            log.warning("KEYMAP: unknown command %r for %s; keeping %s",
                        value, key, DEFAULT_MAP.get(key, "nothing"))
    return result


def parse_keymap(text: str) -> dict[str, int | None]:
    """Override defaults with named commands or raw numbers. Ignore bad entries."""
    return _DEFAULT_CODES | _custom_codes(text)


class KeyRelay:
    def __init__(self, send: Callable[[int], object], keymap: str = "", long_press: float = 0.8,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._send = send
        custom = _custom_codes(keymap)
        self.map = _DEFAULT_CODES | custom
        self._holds = {key for key in BUTTONS if key + "_LONG" in custom}
        self.long_press = long_press
        self._clock = clock
        self._pressed: dict[str, float] = {}
        self._long_done: set[str] = set()

    def _emit(self, name: str | None, out: list[int]) -> None:
        cmd = self.map.get(name) if name else None
        if cmd is None:
            return
        # A click or long-press mapping needs a complete tap. SELECT is not a wire code.
        codes = (Cmd.SELECT_DOWN, Cmd.SELECT_UP) if cmd == SELECT else (cmd,)
        for code in codes:
            self._send(code)
            out.append(code)

    def release_all(self) -> list[int]:
        """The bike session ended between a PRESS and its RELEASE: let go of a held select
        (else CarPlay sees the knob pushed down for good) and forget every held key."""
        out: list[int] = []
        for name in list(self._pressed):
            if self.map.get(name) == SELECT and name not in self._holds:
                self._send(Cmd.SELECT_UP)
                out.append(Cmd.SELECT_UP)
        self._pressed.clear()
        self._long_done.clear()
        return out

    def handle(self, key: KeyInput) -> list[int]:
        """Send the command(s) for one key event; returns what was sent (for logs/tests)."""
        name = _KEY_NAMES.get(key.key) if key.key is not None else None
        action = key.action
        out: list[int] = []
        if name is None or action is None:
            return out
        now = self._clock()
        role = self.map.get(name)
        if role == SELECT and name not in self._holds:
            # Select is a real press/release pair so CarPlay can see a long push too.
            if action == KeyAction.PRESS:
                self._pressed[name] = now
                self._long_done.discard(name)
                self._send(Cmd.SELECT_DOWN)
                out.append(Cmd.SELECT_DOWN)
            elif action in (KeyAction.RELEASE, KeyAction.ABORT):
                self._long_done.discard(name)
                if self._pressed.pop(name, None) is not None:
                    self._send(Cmd.SELECT_UP)
                    out.append(Cmd.SELECT_UP)
            elif action == KeyAction.CLICK:
                self._emit(name, out)
            elif action == KeyAction.LONG_PRESS and name not in self._long_done:
                self._long_done.add(name)
                held = self._pressed.pop(name, None) is not None
                if held:
                    self._send(Cmd.SELECT_UP)
                    out.append(Cmd.SELECT_UP)
                # A preceding PRESS already started a Select gesture.
                if name == "OK" and not (held and self.map.get("OK_LONG") == SELECT):
                    self._emit("OK_LONG", out)
            return out
        if role == Cmd.BACK or name in self._holds:
            # Defer a tap only where we must distinguish it from a hold. Back
            # retains its shared BACK_LONG fallback unless overridden per key.
            hold = name + "_LONG" if name in self._holds else "BACK_LONG"
            if action == KeyAction.PRESS:
                self._pressed[name] = now
                self._long_done.discard(name)
            elif action == KeyAction.LONG_PRESS and name not in self._long_done:
                self._long_done.add(name)
                self._emit(hold, out)
            elif action == KeyAction.RELEASE:
                started = self._pressed.pop(name, None)
                if name in self._long_done:
                    self._long_done.discard(name)
                elif started is not None:
                    self._emit(hold if now - started >= self.long_press else name, out)
                elif name not in self._holds:
                    self._emit(name, out)
            elif action == KeyAction.CLICK:
                self._pressed.pop(name, None)
                if name not in self._long_done:
                    self._emit(name, out)
                self._long_done.discard(name)
            elif action == KeyAction.ABORT:
                self._pressed.pop(name, None)
                self._long_done.discard(name)
            return out
        # Wheel and arrows: act on the press (or a click), not again on the release.
        if action in (KeyAction.PRESS, KeyAction.CLICK, KeyAction.LONG_PRESS):
            self._emit(name, out)
        return out
