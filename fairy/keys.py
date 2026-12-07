# -*- coding: utf-8 -*-
"""Keyboard names and raw key identifiers accepted by macro steps."""

from __future__ import annotations

import re
from typing import Optional

KEYS = tuple("abcdefghijklmnopqrstuvwxyz0123456789") + (
    "shift", "rshift", "ctrl", "rctrl", "alt", "ralt", "space", "enter", "tab", "esc", "backspace",
    "capslock", "left", "right", "up", "down", "pageup", "pagedown", "home", "end", "insert", "delete",
    "lwin", "rwin", "menu", "numlock", "scrolllock", "pause", "printscreen", "semicolon", "equal", "comma",
    "minus", "period", "slash", "backtick", "lbracket", "backslash", "rbracket", "apostrophe",
    "numpad_add", "numpad_subtract", "numpad_multiply", "numpad_divide", "numpad_decimal", "numpad_enter",
) + tuple(f"f{number}" for number in range(1, 25)) + tuple(f"numpad{number}" for number in range(10))


def scan_key(name: str) -> Optional[tuple[int, bool]]:
    """Parse a raw scan code and its optional E0 prefix."""
    match = re.fullmatch(r"scan_(e0)?([0-9a-f]{2})", name)
    if not match or int(match.group(2), 16) == 0:
        return None
    return int(match.group(2), 16), bool(match.group(1))


def virtual_key(name: str) -> Optional[int]:
    """Parse a raw Windows virtual-key code."""
    match = re.fullmatch(r"vk_([0-9a-f]{2})", name)
    if not match:
        return None
    code = int(match.group(1), 16)
    return code if 1 <= code <= 254 else None


def x11_keycode(name: str) -> Optional[int]:
    """Parse an X11-specific keycode."""
    match = re.fullmatch(r"xkey_([0-9]{1,3})", name)
    if not match:
        return None
    code = int(match.group(1))
    return code if 8 <= code <= 255 else None


def valid_key(name: str) -> bool:
    """Check a normalized keyboard name or raw key identifier."""
    return name in KEYS or scan_key(name) is not None or virtual_key(name) is not None or x11_keycode(name) is not None
