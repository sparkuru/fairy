# -*- coding: utf-8 -*-
"""Win32 bindings: structures, DLL exports and the SendInput wrapper.

Importing this module is safe on non-Windows hosts; every call that needs
user32 raises RuntimeError there, which keeps the CLI and tests usable.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
from typing import Optional

from ...keys import scan_key, valid_key, virtual_key, x11_keycode

IS_WINDOWS = sys.platform == "win32"

WH_MOUSE_LL = 14
WH_KEYBOARD_LL = 13
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_REMOVE = 0x0001
LLMHF_INJECTED = 0x0001
LLKHF_EXTENDED = 0x0001
LLKHF_INJECTED = 0x0010

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0
MAPVK_VK_TO_VSC_EX = 4
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100

ERROR_ACCESS_DENIED = 5

BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, 0),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, 0),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, 0),
    "x1": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 1),
    "x2": (MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP, 2),
}
SPECIAL_KEYS = {
    "shift": 0x10, "rshift": 0xA1, "ctrl": 0x11, "rctrl": 0xA3, "alt": 0x12, "ralt": 0xA5,
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08, "capslock": 0x14,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "pageup": 0x21, "pagedown": 0x22,
    "home": 0x24, "end": 0x23, "insert": 0x2D, "delete": 0x2E, "lwin": 0x5B, "rwin": 0x5C,
    "menu": 0x5D, "numlock": 0x90, "scrolllock": 0x91, "pause": 0x13, "printscreen": 0x2C,
    "semicolon": 0xBA, "equal": 0xBB, "comma": 0xBC, "minus": 0xBD, "period": 0xBE, "slash": 0xBF,
    "backtick": 0xC0, "lbracket": 0xDB, "backslash": 0xDC, "rbracket": 0xDD, "apostrophe": 0xDE,
    "numpad_add": 0x6B, "numpad_subtract": 0x6D,
    "numpad_multiply": 0x6A, "numpad_divide": 0x6F, "numpad_decimal": 0x6E,
    **{f"f{number}": 0x6F + number for number in range(1, 25)},
    **{f"numpad{number}": 0x60 + number for number in range(10)},
}


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


HOOKPROC = (ctypes.WINFUNCTYPE if IS_WINDOWS else ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t
)

user32 = ctypes.WinDLL("user32", use_last_error=True) if IS_WINDOWS else None
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if IS_WINDOWS else None
winmm = ctypes.WinDLL("winmm") if IS_WINDOWS else None

if user32 is not None:
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), ctypes.c_void_p, wintypes.UINT, wintypes.UINT, wintypes.UINT
    ]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    user32.MapVirtualKeyW.restype = wintypes.UINT
    user32.RegisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL

if kernel32 is not None:
    kernel32.GetTickCount.restype = wintypes.DWORD


def begin_timer_precision(period_ms: int = 1) -> bool:
    """Ask Windows for a 1 ms timer so short delays keep their resolution."""
    if winmm is None:
        return False
    return winmm.timeBeginPeriod(period_ms) == 0


def end_timer_precision(period_ms: int = 1) -> None:
    """Release the timer resolution acquired by begin_timer_precision."""
    if winmm is not None:
        winmm.timeEndPeriod(period_ms)


def require_windows() -> None:
    """Fail with a clear message when the host cannot inject input."""
    if not IS_WINDOWS:
        raise RuntimeError("input injection requires Windows")


def _send(payload: "INPUT") -> None:
    """Submit one INPUT record, translating failures into OSError."""
    require_windows()
    sent = user32.SendInput(1, ctypes.byref(payload), ctypes.sizeof(INPUT))
    if sent != 1:
        code = ctypes.get_last_error()
        hint = " (needs an interactive desktop, not session 0)" if code == ERROR_ACCESS_DENIED else ""
        raise OSError(code, f"SendInput failed{hint}")


def send_mouse(button: str, down: bool) -> None:
    """Post one synthetic button transition through SendInput."""
    require_windows()
    flags = BUTTON_FLAGS.get(button)
    if flags is None:
        raise ValueError(f"unknown button {button!r}")
    down_flag, up_flag, extra = flags
    payload = INPUT()
    payload.type = INPUT_MOUSE
    payload.mi = MOUSEINPUT(
        dx=0,
        dy=0,
        mouseData=extra,
        dwFlags=down_flag if down else up_flag,
        time=0,
        dwExtraInfo=0,
    )
    _send(payload)


def send_key(key: str, down: bool) -> None:
    """Post a keyboard transition using the key's scan code."""
    require_windows()
    name = key.lower()
    if not valid_key(name):
        raise ValueError(f"unknown key {key!r}")
    if x11_keycode(name) is not None:
        raise ValueError(f"X11 keycode {key!r} cannot be replayed on Windows")
    parsed_scan = scan_key(name)
    vk = virtual_key(name)
    flags = 0 if down else KEYEVENTF_KEYUP
    if name == "numpad_enter":
        parsed_scan = (0x1C, True)
    if parsed_scan is not None:
        scan, extended = parsed_scan
        flags |= KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if extended else 0)
        vk = 0
    else:
        if vk is None:
            vk = SPECIAL_KEYS.get(name)
            if vk is None:
                vk = ord(name.upper())
        mapped = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX)
        if not mapped or mapped >> 8 == 0xE1:
            if virtual_key(name) is None and mapped == 0:
                raise ValueError(f"cannot map key {key!r} to a scan code")
            scan = 0
        else:
            scan = mapped & 0xFF
            flags |= KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if mapped >> 8 == 0xE0 else 0)
            vk = 0
    payload = INPUT()
    payload.type = INPUT_KEYBOARD
    payload.ki = KEYBDINPUT(
        wVk=vk,
        wScan=scan,
        dwFlags=flags,
        time=0,
        dwExtraInfo=0,
    )
    _send(payload)


def send_move_relative(dx: int, dy: int) -> None:
    """Post one relative pointer movement; dx/dy are device units, not screen coordinates."""
    require_windows()
    payload = INPUT()
    payload.type = INPUT_MOUSE
    payload.mi = MOUSEINPUT(
        dx=int(dx),
        dy=int(dy),
        mouseData=0,
        dwFlags=MOUSEEVENTF_MOVE,
        time=0,
        dwExtraInfo=0,
    )
    _send(payload)


def install_hook(proc: HOOKPROC, hook_type: int = WH_MOUSE_LL) -> int:
    """Install a low-level hook; the caller must keep a message pump alive."""
    require_windows()
    handle = user32.SetWindowsHookExW(hook_type, proc, None, 0)
    if not handle:
        raise OSError(ctypes.get_last_error(), "SetWindowsHookExW failed")
    return handle


def remove_hook(handle: Optional[int]) -> None:
    """Remove a previously installed hook."""
    if handle and IS_WINDOWS:
        user32.UnhookWindowsHookEx(handle)


def foreground_title() -> str:
    """Return the title of the foreground window."""
    if not IS_WINDOWS:
        return ""
    handle = user32.GetForegroundWindow()
    if not handle:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(handle, buf, len(buf))
    return buf.value


def structure_sizes() -> dict[str, int]:
    """Expose the layout SendInput depends on, for self tests."""
    return {
        "pointer": ctypes.sizeof(ctypes.c_void_p),
        "INPUT": ctypes.sizeof(INPUT),
        "MOUSEINPUT": ctypes.sizeof(MOUSEINPUT),
        "KEYBDINPUT": ctypes.sizeof(KEYBDINPUT),
        "MSLLHOOKSTRUCT": ctypes.sizeof(MSLLHOOKSTRUCT),
    }
