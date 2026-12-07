# -*- coding: utf-8 -*-
"""Global physical input capture for the Windows recorder."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import queue
import sys
import threading
import time
from typing import Optional, TextIO

from ...record import StepRecorder
from . import win32

MOUSE_MESSAGES = {
    win32.WM_LBUTTONDOWN: ("left", True), win32.WM_LBUTTONUP: ("left", False),
    win32.WM_RBUTTONDOWN: ("right", True), win32.WM_RBUTTONUP: ("right", False),
    win32.WM_MBUTTONDOWN: ("middle", True), win32.WM_MBUTTONUP: ("middle", False),
}
KEY_NAMES = {code: name for name, code in win32.SPECIAL_KEYS.items()}
KEY_NAMES.update({0xA0: "shift", 0xA2: "ctrl", 0xA4: "alt"})
NUMPAD_SCAN_NAMES = {
    0x47: "numpad7", 0x48: "numpad8", 0x49: "numpad9", 0x4B: "numpad4", 0x4C: "numpad5",
    0x4D: "numpad6", 0x4F: "numpad1", 0x50: "numpad2", 0x51: "numpad3", 0x52: "numpad0",
    0x53: "numpad_decimal",
}


def key_name(vk: int, scan: int, flags: int) -> Optional[str]:
    """Map a keyboard hook event to a replayable key name."""
    extended = bool(flags & win32.LLKHF_EXTENDED)
    if vk == 0x10 and scan == 0x36:
        return "rshift"
    if vk in (0x11, 0xA2) and extended:
        return "rctrl"
    if vk in (0x12, 0xA4) and extended:
        return "ralt"
    if vk == 0x0D and extended:
        return "numpad_enter"
    if (not extended and vk in (0x0C, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E)
            and scan in NUMPAD_SCAN_NAMES):
        return NUMPAD_SCAN_NAMES[scan]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    if 0 < scan <= 0xFF:
        return f"scan_{'e0' if extended else ''}{scan:02x}"
    if 0 < vk < 0xFF:
        return f"vk_{vk:02x}"
    return None


class InputRecorder:
    """Capture input on the hook thread and format it on a worker thread."""

    def __init__(self, stop_key: str = "f12", output: Optional[TextIO] = None) -> None:
        self.stop_key = stop_key.lower()
        self.stop_vk = win32.SPECIAL_KEYS[self.stop_key]
        self.output = output if output is not None else sys.stdout
        self._events: queue.SimpleQueue[Optional[tuple[str, str, bool, int]]] = queue.SimpleQueue()
        self._done = threading.Event()
        self._stopping = False
        self._end_time: Optional[int] = None
        self._error: Optional[BaseException] = None
        self._pressed_keys: dict[tuple[int, bool, int], str] = {}
        self._mouse_proc = win32.HOOKPROC(self._mouse_callback)
        self._keyboard_proc = win32.HOOKPROC(self._keyboard_callback)

    def _mouse_callback(self, code: int, wparam: int, lparam: int) -> int:
        try:
            if code == 0:
                self._capture_mouse(wparam, lparam)
        except BaseException as exc:
            self._error = exc
            self._done.set()
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _capture_mouse(self, wparam: int, lparam: int) -> None:
        if self._stopping or (wparam not in MOUSE_MESSAGES
                              and wparam not in (win32.WM_XBUTTONDOWN, win32.WM_XBUTTONUP)):
            return
        data = ctypes.cast(lparam, ctypes.POINTER(win32.MSLLHOOKSTRUCT)).contents
        if data.flags & win32.LLMHF_INJECTED:
            return
        event = MOUSE_MESSAGES.get(wparam)
        if wparam in (win32.WM_XBUTTONDOWN, win32.WM_XBUTTONUP):
            number = (data.mouseData >> 16) & 0xFFFF
            if number in (1, 2):
                event = (f"x{number}", wparam == win32.WM_XBUTTONDOWN)
        if event is not None:
            self._events.put(("mouse", event[0], event[1], data.time))

    def _keyboard_callback(self, code: int, wparam: int, lparam: int) -> int:
        try:
            if code == 0 and wparam in (win32.WM_KEYDOWN, win32.WM_KEYUP, win32.WM_SYSKEYDOWN, win32.WM_SYSKEYUP):
                data = ctypes.cast(lparam, ctypes.POINTER(win32.KBDLLHOOKSTRUCT)).contents
                if not data.flags & win32.LLKHF_INJECTED and self._capture_key(wparam, data):
                    return 1
        except BaseException as exc:
            self._error = exc
            self._done.set()
        return win32.user32.CallNextHookEx(None, code, wparam, lparam)

    def _capture_key(self, wparam: int, data: win32.KBDLLHOOKSTRUCT) -> bool:
        down = wparam in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN)
        if data.vkCode == self.stop_vk:
            return self._stop_key_event(down, data.time)
        if self._stopping:
            return False
        scan = int(data.scanCode)
        identity = (scan, bool(data.flags & win32.LLKHF_EXTENDED), int(data.vkCode) if scan == 0 else 0)
        if down:
            name = self._pressed_keys.get(identity) or key_name(data.vkCode, data.scanCode, data.flags)
            if name is not None:
                self._pressed_keys[identity] = name
        else:
            name = self._pressed_keys.pop(identity, None)
        if name is not None:
            self._events.put(("key", name, down, data.time))
        return False

    def _stop_key_event(self, down: bool, timestamp: int) -> bool:
        if down:
            if not self._stopping:
                self._stopping = True
                self._end_time = timestamp
            return True
        if self._stopping:
            self._done.set()
            return True
        return False

    def _write_events(self) -> None:
        recorder = StepRecorder(lambda line: print(line, file=self.output, flush=True))
        try:
            while True:
                event = self._events.get()
                if event is None:
                    break
                recorder.event(*event)
            if self._end_time is not None:
                recorder.finish(self._end_time)
        except Exception as exc:
            self._error = exc
            self._done.set()

    def run(self) -> int:
        """Install both hooks, pump messages, and release them on exit."""
        mouse_handle = None
        keyboard_handle = None
        writer = threading.Thread(target=self._write_events, name="record-output", daemon=True)
        try:
            mouse_handle = win32.install_hook(self._mouse_proc, win32.WH_MOUSE_LL)
            keyboard_handle = win32.install_hook(self._keyboard_proc, win32.WH_KEYBOARD_LL)
            writer.start()
            print(f"Recording input; press {self.stop_key.upper()} to stop.", file=sys.stderr, flush=True)
            message = wintypes.MSG()
            while not self._done.is_set():
                if win32.user32.PeekMessageW(ctypes.byref(message), None, 0, 0, win32.PM_REMOVE):
                    if message.message == win32.WM_QUIT:
                        break
                    win32.user32.TranslateMessage(ctypes.byref(message))
                    win32.user32.DispatchMessageW(ctypes.byref(message))
                else:
                    time.sleep(0.005)
        except KeyboardInterrupt:
            pass
        finally:
            win32.remove_hook(keyboard_handle)
            win32.remove_hook(mouse_handle)
            if writer.ident is not None:
                if self._end_time is None:
                    self._end_time = int(win32.kernel32.GetTickCount())
                self._events.put(None)
                writer.join()
        if self._error is not None:
            raise RuntimeError(f"recording failed: {self._error}") from self._error
        return 0
