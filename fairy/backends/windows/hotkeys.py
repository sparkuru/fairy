# -*- coding: utf-8 -*-
"""Global hotkeys for switching profiles and macros from inside a game."""

from __future__ import annotations

import ctypes
import sys
from typing import Optional

from .win32 import IS_WINDOWS, user32

SLOT_NEXT_MACRO = 1
SLOT_FIRE = 2
SLOT_NEXT_PROFILE = 3
SLOT_QUIT = 4

DEFAULT_HOTKEYS = {
    SLOT_NEXT_MACRO: "F8",
    SLOT_FIRE: "F9",
    SLOT_NEXT_PROFILE: "F10",
    SLOT_QUIT: "F12",
}


def vk_from_name(name: str) -> int:
    """Map a key name such as F8, A or 5 to a virtual-key code."""
    upper = name.strip().upper()
    if len(upper) >= 2 and upper[0] == "F" and upper[1:].isdigit():
        number = int(upper[1:])
        if 1 <= number <= 24:
            return 0x6F + number
    if len(upper) == 1 and (upper.isalpha() or upper.isdigit()):
        return ord(upper)
    raise ValueError(f"unsupported hotkey {name!r}")


class HotkeyRegistry:
    """Registers and releases the global hotkeys used by the app."""

    def __init__(self, mapping: dict[int, str]) -> None:
        self._mapping = {slot: name for slot, name in mapping.items() if name}
        self._registered: list[int] = []

    @property
    def registered_slots(self) -> set[int]:
        """Return the hotkey slots currently registered by this instance."""
        return set(self._registered)

    def register_all(self) -> list[int]:
        """Register every configured hotkey, reporting rejected ones."""
        for slot, name in self._mapping.items():
            try:
                vk = vk_from_name(name)
            except ValueError:
                print(f"hotkey {name} ignored: unsupported key name", file=sys.stderr)
                continue
            if user32.RegisterHotKey(None, slot, 0, vk):
                self._registered.append(slot)
            else:
                print(f"hotkey {name} rejected (already in use)", file=sys.stderr)
        return list(self._registered)

    def unregister_all(self) -> None:
        """Release every hotkey that was accepted."""
        if not IS_WINDOWS:
            self._registered.clear()
            return
        for slot in self._registered:
            user32.UnregisterHotKey(None, slot)
        self._registered.clear()

    def name_for(self, slot: int) -> Optional[str]:
        """Return the key name bound to one slot."""
        return self._mapping.get(slot)
