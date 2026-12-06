# -*- coding: utf-8 -*-
"""Low-level mouse hook and foreground-window profile switching."""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Callable, Optional

from ...model import Profile
from .win32 import (
    HOOKPROC,
    LLMHF_INJECTED,
    MSLLHOOKSTRUCT,
    WM_XBUTTONDOWN,
    WM_XBUTTONUP,
    foreground_title,
    install_hook,
    remove_hook,
    user32,
)


class MouseHook:
    """Maps side-button presses and releases to callbacks; everything else passes through."""

    def __init__(
        self,
        on_press: Callable[[str], None],
        on_release: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.on_press = on_press
        self.on_release = on_release or (lambda button: None)
        self._proc = HOOKPROC(self._callback)
        self._handle: Optional[int] = None

    def install(self) -> None:
        """Install the hook on the calling thread, which needs a message pump."""
        self._handle = install_hook(self._proc)

    def uninstall(self) -> None:
        """Remove the hook if it is installed."""
        remove_hook(self._handle)
        self._handle = None

    def _callback(self, code: int, wparam: int, lparam: int) -> int:
        # Nothing may escape into ctypes: an exception there is swallowed,
        # and a KeyboardInterrupt would leave the hook installed.
        try:
            if code != 0:
                return user32.CallNextHookEx(None, code, wparam, lparam)
            data = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if data.flags & LLMHF_INJECTED:
                return user32.CallNextHookEx(None, code, wparam, lparam)
            if wparam in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                button = "x1" if (data.mouseData >> 16) & 0xFFFF == 1 else "x2"
                if wparam == WM_XBUTTONDOWN:
                    self.on_press(button)
                else:
                    self.on_release(button)
        except BaseException:
            pass
        return user32.CallNextHookEx(None, code, wparam, lparam)


def watch_foreground(
    profiles: list[Profile],
    on_switch: Callable[[int], None],
    interval: float = 0.5,
) -> threading.Thread:
    """Poll the foreground window and report profile matches on a thread."""

    def worker() -> None:
        current = -1
        while True:
            title = foreground_title().lower()
            for index, profile in enumerate(profiles):
                if profile.window and profile.window.lower() in title and index != current:
                    current = index
                    on_switch(index)
                    break
            time.sleep(interval)

    thread = threading.Thread(target=worker, daemon=True, name="foreground-watch")
    thread.start()
    return thread
