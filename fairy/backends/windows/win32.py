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

from ...model import KEYS

IS_WINDOWS = sys.platform == "win32"

WH_MOUSE_LL = 14
WM_MOUSEMOVE = 0x0200
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_REMOVE = 0x0001
LLMHF_INJECTED = 0x0001

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MAPVK_VK_TO_VSC = 0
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
SPECIAL_KEYS = {"shift": 0x10, "space": 0x20}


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
    if name not in KEYS:
        raise ValueError(f"unknown key {key!r}")
    vk = SPECIAL_KEYS.get(name)
    if vk is None:
        vk = ord(name.upper())
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    if not scan:
        raise ValueError(f"cannot map key {key!r} to a scan code")
    payload = INPUT()
    payload.type = INPUT_KEYBOARD
    payload.ki = KEYBDINPUT(
        wVk=0,
        wScan=scan,
        dwFlags=KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP),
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


def install_hook(proc) -> int:
    """Install a low-level mouse hook; the caller must keep a message pump alive."""
    require_windows()
    handle = user32.SetWindowsHookExW(WH_MOUSE_LL, proc, None, 0)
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
