# -*- coding: utf-8 -*-
"""X11 input monitoring and injection through the system libraries."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from ...keys import scan_key, virtual_key, x11_keycode

GENERIC_EVENT = 35
BAD_WINDOW = 3
X_GET_PROPERTY = 20
XI_ALL_DEVICES = 0
XI_MASTER_POINTER = 1
XI_MASTER_KEYBOARD = 2
XI_HIERARCHY_CHANGED = 11
XI_RAW_KEY_PRESS = 13
XI_RAW_KEY_RELEASE = 14
XI_RAW_BUTTON_PRESS = 15
XI_RAW_BUTTON_RELEASE = 16

BUTTONS = {"left": 1, "middle": 2, "right": 3, "x1": 8, "x2": 9}
KEYSYMS = {
    "shift": "Shift_L", "rshift": "Shift_R", "ctrl": "Control_L", "rctrl": "Control_R",
    "alt": "Alt_L", "ralt": "Alt_R", "space": "space", "enter": "Return", "tab": "Tab",
    "esc": "Escape", "backspace": "BackSpace", "capslock": "Caps_Lock", "left": "Left",
    "right": "Right", "up": "Up", "down": "Down", "pageup": "Prior", "pagedown": "Next",
    "home": "Home", "end": "End", "insert": "Insert", "delete": "Delete", "lwin": "Super_L",
    "rwin": "Super_R", "menu": "Menu", "numlock": "Num_Lock", "scrolllock": "Scroll_Lock",
    "pause": "Pause", "printscreen": "Print", "semicolon": "semicolon", "equal": "equal",
    "comma": "comma", "minus": "minus", "period": "period", "slash": "slash", "backtick": "grave",
    "lbracket": "bracketleft", "backslash": "backslash", "rbracket": "bracketright", "apostrophe": "apostrophe",
    "numpad_add": "KP_Add", "numpad_subtract": "KP_Subtract", "numpad_multiply": "KP_Multiply",
    "numpad_divide": "KP_Divide", "numpad_decimal": "KP_Decimal", "numpad_enter": "KP_Enter",
    **{f"f{number}": f"F{number}" for number in range(1, 25)},
    **{f"numpad{number}": f"KP_{number}" for number in range(10)},
}
KEY_NAMES = {symbol: name for name, symbol in KEYSYMS.items()}
KEY_NAMES.update({
    "KP_Insert": "numpad0", "KP_End": "numpad1", "KP_Down": "numpad2", "KP_Next": "numpad3",
    "KP_Left": "numpad4", "KP_Begin": "numpad5", "KP_Right": "numpad6", "KP_Home": "numpad7",
    "KP_Up": "numpad8", "KP_Prior": "numpad9", "KP_Delete": "numpad_decimal", "ISO_Level3_Shift": "ralt",
})


class XEventCookie(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
        ("cookie", ctypes.c_uint), ("data", ctypes.c_void_p),
    ]


class XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("cookie", XEventCookie), ("pad", ctypes.c_long * 24)]


class XErrorEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("display", ctypes.c_void_p), ("resourceid", ctypes.c_ulong),
        ("serial", ctypes.c_ulong), ("error_code", ctypes.c_ubyte), ("request_code", ctypes.c_ubyte),
        ("minor_code", ctypes.c_ubyte),
    ]


XErrorHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(XErrorEvent))


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class XIDeviceInfo(ctypes.Structure):
    _fields_ = [
        ("deviceid", ctypes.c_int), ("name", ctypes.c_char_p), ("use", ctypes.c_int),
        ("attachment", ctypes.c_int), ("enabled", ctypes.c_int), ("num_classes", ctypes.c_int),
        ("classes", ctypes.c_void_p),
    ]


class XIRawEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
        ("time", ctypes.c_ulong), ("deviceid", ctypes.c_int), ("sourceid", ctypes.c_int),
        ("detail", ctypes.c_int), ("flags", ctypes.c_int),
    ]


@dataclass(frozen=True)
class InputEvent:
    """One button or keyboard transition from XInput2."""

    kind: str
    name: str
    down: bool
    timestamp: int
    repeat: bool = False


def _bind(lib: ctypes.CDLL, name: str, restype: object, argtypes: list[object]) -> None:
    function = getattr(lib, name)
    function.restype = restype
    function.argtypes = argtypes


@lru_cache(maxsize=1)
def libraries() -> tuple[ctypes.CDLL, ctypes.CDLL, ctypes.CDLL]:
    """Load Xlib, XInput2 and XTest without Python dependencies."""
    names = [ctypes.util.find_library(name) for name in ("X11", "Xi", "Xtst")]
    if not all(names):
        raise RuntimeError("X11 requires the system libraries libX11, libXi and libXtst")
    try:
        xlib, xi, xtest = (ctypes.CDLL(name) for name in names)
        _configure_libraries(xlib, xi, xtest)
    except (OSError, AttributeError) as exc:
        raise RuntimeError(f"cannot load X11 input libraries: {exc}") from exc
    return xlib, xi, xtest


def _configure_libraries(xlib: ctypes.CDLL, xi: ctypes.CDLL, xtest: ctypes.CDLL) -> None:
    display = ctypes.c_void_p
    window = ctypes.c_ulong
    integer = ctypes.c_int
    int_ptr = ctypes.POINTER(integer)
    _bind(xlib, "XInitThreads", integer, [])
    if not xlib.XInitThreads():
        raise RuntimeError("X11 could not initialize thread support")
    _bind(xlib, "XSetErrorHandler", ctypes.c_void_p, [ctypes.c_void_p])
    previous = ctypes.c_void_p()

    @XErrorHandler
    def handle_error(connection: ctypes.c_void_p, error: ctypes.POINTER(XErrorEvent)) -> int:
        # The active window can disappear before its title is read.
        if error.contents.error_code == BAD_WINDOW and error.contents.request_code == X_GET_PROPERTY:
            return 0
        if previous.value:
            return XErrorHandler(previous.value)(connection, error)
        return 0

    previous.value = xlib.XSetErrorHandler(ctypes.cast(handle_error, ctypes.c_void_p))
    xlib._fairy_error_handler = handle_error
    _bind(xlib, "XOpenDisplay", display, [ctypes.c_char_p])
    _bind(xlib, "XCloseDisplay", integer, [display])
    _bind(xlib, "XDefaultRootWindow", window, [display])
    _bind(xlib, "XConnectionNumber", integer, [display])
    _bind(xlib, "XPending", integer, [display])
    _bind(xlib, "XNextEvent", integer, [display, ctypes.POINTER(XEvent)])
    _bind(xlib, "XGetEventData", integer, [display, ctypes.POINTER(XEventCookie)])
    _bind(xlib, "XFreeEventData", None, [display, ctypes.POINTER(XEventCookie)])
    _bind(xlib, "XFlush", integer, [display])
    _bind(xlib, "XSync", integer, [display, integer])
    _bind(xlib, "XQueryExtension", integer, [display, ctypes.c_char_p, int_ptr, int_ptr, int_ptr])
    _bind(xlib, "XkbKeycodeToKeysym", window, [display, ctypes.c_ubyte, integer, integer])
    _bind(xlib, "XKeysymToString", ctypes.c_char_p, [window])
    _bind(xlib, "XStringToKeysym", window, [ctypes.c_char_p])
    _bind(xlib, "XKeysymToKeycode", ctypes.c_ubyte, [display, window])
    _bind(xlib, "XInternAtom", window, [display, ctypes.c_char_p, integer])
    _bind(xlib, "XGetWindowProperty", integer, [
        display, window, window, ctypes.c_long, ctypes.c_long, integer, window,
        ctypes.POINTER(window), int_ptr, ctypes.POINTER(window), ctypes.POINTER(window),
        ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
    ])
    _bind(xlib, "XGetInputFocus", integer, [display, ctypes.POINTER(window), int_ptr])
    _bind(xlib, "XFetchName", integer, [display, window, ctypes.POINTER(ctypes.c_void_p)])
    _bind(xlib, "XFree", integer, [ctypes.c_void_p])
    _bind(xi, "XIQueryVersion", integer, [display, int_ptr, int_ptr])
    _bind(xi, "XISelectEvents", integer, [display, window, ctypes.POINTER(XIEventMask), integer])
    _bind(xi, "XIQueryDevice", ctypes.POINTER(XIDeviceInfo), [display, integer, int_ptr])
    _bind(xi, "XIFreeDeviceInfo", None, [ctypes.POINTER(XIDeviceInfo)])
    _bind(xtest, "XTestQueryExtension", integer, [display, int_ptr, int_ptr, int_ptr, int_ptr])
    _bind(xtest, "XTestFakeKeyEvent", integer, [display, ctypes.c_uint, integer, window])
    _bind(xtest, "XTestFakeButtonEvent", integer, [display, ctypes.c_uint, integer, window])
    _bind(xtest, "XTestFakeRelativeMotionEvent", integer, [display, integer, integer, window])


class X11Connection:
    """Own one X11 connection and optionally receive global input events."""

    def __init__(self) -> None:
        session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        if session_type == "wayland" or (not session_type and os.environ.get("WAYLAND_DISPLAY")):
            raise RuntimeError("native Wayland input monitoring is not supported; use an X11 session")
        self.xlib, self.xi, self.xtest = libraries()
        self.display = self.xlib.XOpenDisplay(None)
        if not self.display:
            raise RuntimeError("cannot open the X11 display; check DISPLAY and X11 session access")
        self.root = self.xlib.XDefaultRootWindow(self.display)
        self.opcode = 0
        self.masters: set[int] = set()
        self.synthetic: set[int] = set()
        self.include_synthetic = False
        self._pressed: dict[tuple[int, int], str] = {}

    def close(self) -> None:
        """Close the X11 connection once."""
        if self.display:
            self.xlib.XCloseDisplay(self.display)
            self.display = None

    def __enter__(self) -> X11Connection:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def keycode(self, name: str) -> int:
        """Resolve a macro key name to an X11 keycode."""
        name = name.lower()
        raw = x11_keycode(name)
        if raw is not None:
            return raw
        if scan_key(name) is not None or virtual_key(name) is not None:
            raise ValueError(f"Windows-specific key {name!r} cannot be replayed on X11")
        symbol_name = KEYSYMS.get(name, name if len(name) == 1 else "")
        symbol = self.xlib.XStringToKeysym(symbol_name.encode("ascii"))
        code = int(self.xlib.XKeysymToKeycode(self.display, symbol)) if symbol else 0
        if not code:
            raise ValueError(f"key {name!r} is unavailable in the current X11 keyboard layout")
        return code

    def keyname(self, code: int) -> str:
        """Resolve an X11 keycode to a portable macro name when possible."""
        symbol = self.xlib.XkbKeycodeToKeysym(self.display, code, 0, 0)
        raw = self.xlib.XKeysymToString(symbol) if symbol else None
        name = raw.decode("ascii", errors="replace") if raw else ""
        if len(name) == 1 and name.lower() in "abcdefghijklmnopqrstuvwxyz0123456789":
            return name.lower()
        return KEY_NAMES.get(name, f"xkey_{code}")

    def check_xtest(self) -> None:
        """Ensure the server supports synthetic mouse and keyboard events."""
        values = [ctypes.c_int() for _ in range(4)]
        if not self.xtest.XTestQueryExtension(self.display, *(ctypes.byref(value) for value in values)):
            raise RuntimeError("the X11 server does not support the XTest extension")

    def send_key(self, name: str, down: bool) -> None:
        """Send one X11 keyboard transition."""
        if not self.xtest.XTestFakeKeyEvent(self.display, self.keycode(name), int(down), 0):
            raise RuntimeError(f"X11 could not send key {name!r}")
        self.xlib.XFlush(self.display)

    def send_mouse(self, name: str, down: bool) -> None:
        """Send one X11 mouse-button transition."""
        button = BUTTONS.get(name.lower())
        if button is None:
            raise ValueError(f"unknown mouse button {name!r}")
        if not self.xtest.XTestFakeButtonEvent(self.display, button, int(down), 0):
            raise RuntimeError(f"X11 could not send mouse button {name!r}")
        self.xlib.XFlush(self.display)

    def send_move(self, dx: int, dy: int) -> None:
        """Send a relative X11 pointer movement."""
        if not self.xtest.XTestFakeRelativeMotionEvent(self.display, dx, dy, 0):
            raise RuntimeError("X11 could not send relative mouse movement")
        self.xlib.XFlush(self.display)

    def listen(self, include_synthetic: bool = False) -> None:
        """Select global raw key and button transitions on the X11 root."""
        opcode, event, error = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        if not self.xlib.XQueryExtension(self.display, b"XInputExtension", ctypes.byref(opcode),
                                        ctypes.byref(event), ctypes.byref(error)):
            raise RuntimeError("the X11 server does not support XInput2")
        major, minor = ctypes.c_int(2), ctypes.c_int(1)
        if self.xi.XIQueryVersion(self.display, ctypes.byref(major), ctypes.byref(minor)) != 0:
            raise RuntimeError("the X11 server does not support XInput 2.1")
        if (major.value, minor.value) < (2, 1):
            raise RuntimeError("the X11 server needs XInput 2.1 to identify input devices")
        self.opcode = opcode.value
        self.include_synthetic = include_synthetic
        self._refresh_devices()
        bits = (ctypes.c_ubyte * 3)()
        for number in (XI_HIERARCHY_CHANGED, XI_RAW_KEY_PRESS, XI_RAW_KEY_RELEASE,
                       XI_RAW_BUTTON_PRESS, XI_RAW_BUTTON_RELEASE):
            bits[number >> 3] |= 1 << (number & 7)
        mask = XIEventMask(XI_ALL_DEVICES, len(bits), bits)
        if self.xi.XISelectEvents(self.display, self.root, ctypes.byref(mask), 1) != 0:
            raise RuntimeError("cannot select XInput2 raw input events")
        self.xlib.XSync(self.display, 0)

    def _refresh_devices(self) -> None:
        count = ctypes.c_int()
        devices = self.xi.XIQueryDevice(self.display, XI_ALL_DEVICES, ctypes.byref(count))
        if not devices:
            raise RuntimeError("cannot query XInput2 devices")
        try:
            self.masters = {devices[i].deviceid for i in range(count.value)
                            if devices[i].use in (XI_MASTER_POINTER, XI_MASTER_KEYBOARD)}
            self.synthetic = {devices[i].deviceid for i in range(count.value)
                              if b"XTEST" in (devices[i].name or b"").upper()}
        finally:
            self.xi.XIFreeDeviceInfo(devices)

    def poll(self, timeout: float) -> list[InputEvent]:
        """Read available input without blocking longer than timeout seconds."""
        if not self.xlib.XPending(self.display):
            fd = self.xlib.XConnectionNumber(self.display)
            select.select([fd], [], [], max(timeout, 0.0))
        events: list[InputEvent] = []
        while self.xlib.XPending(self.display):
            event = XEvent()
            self.xlib.XNextEvent(self.display, ctypes.byref(event))
            if event.type != GENERIC_EVENT or event.cookie.extension != self.opcode:
                continue
            cookie = event.cookie
            if not self.xlib.XGetEventData(self.display, ctypes.byref(cookie)):
                continue
            try:
                if cookie.evtype == XI_HIERARCHY_CHANGED:
                    self._refresh_devices()
                elif cookie.data:
                    raw = ctypes.cast(cookie.data, ctypes.POINTER(XIRawEvent)).contents
                    converted = self._convert_event(raw)
                    if converted is not None:
                        events.append(converted)
            finally:
                self.xlib.XFreeEventData(self.display, ctypes.byref(cookie))
        return events

    def _convert_event(self, raw: XIRawEvent) -> Optional[InputEvent]:
        if raw.deviceid not in self.masters:
            return None
        if not self.include_synthetic:
            if raw.sourceid == 0:
                raise RuntimeError("XInput2 did not identify the input device; cannot safely ignore synthetic input")
            if raw.sourceid in self.synthetic:
                return None
        key = raw.evtype in (XI_RAW_KEY_PRESS, XI_RAW_KEY_RELEASE)
        button = raw.evtype in (XI_RAW_BUTTON_PRESS, XI_RAW_BUTTON_RELEASE)
        if not key and not button:
            return None
        identity = (raw.sourceid, raw.detail)
        down = raw.evtype in (XI_RAW_KEY_PRESS, XI_RAW_BUTTON_PRESS)
        if key:
            name = self._pressed.get(identity) if not down else None
            name = name or self.keyname(raw.detail)
            if down:
                self._pressed[identity] = name
            else:
                self._pressed.pop(identity, None)
        else:
            name = next((name for name, value in BUTTONS.items() if value == raw.detail), "")
        if not name:
            return None
        return InputEvent("key" if key else "mouse", name, down, raw.time, bool(raw.flags & (1 << 16)))

    def _property(self, window: int, name: bytes) -> tuple[int, bytes, int]:
        atom = self.xlib.XInternAtom(self.display, name, 1)
        if not atom:
            return 0, b"", 0
        actual, count, remaining = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
        fmt = ctypes.c_int()
        data = ctypes.POINTER(ctypes.c_ubyte)()
        status = self.xlib.XGetWindowProperty(self.display, window, atom, 0, 4096, 0, 0,
                                              ctypes.byref(actual), ctypes.byref(fmt), ctypes.byref(count),
                                              ctypes.byref(remaining), ctypes.byref(data))
        if not data:
            return 0, b"", 0
        try:
            if status != 0:
                return 0, b"", 0
            value = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[0] if fmt.value == 32 and count.value else 0
            text = ctypes.string_at(data, count.value) if fmt.value == 8 else b""
            return value, text, fmt.value
        finally:
            self.xlib.XFree(data)

    def foreground_title(self) -> str:
        """Read the active window title through the X11 window manager."""
        window, _, _ = self._property(self.root, b"_NET_ACTIVE_WINDOW")
        if not window:
            focused, revert = ctypes.c_ulong(), ctypes.c_int()
            self.xlib.XGetInputFocus(self.display, ctypes.byref(focused), ctypes.byref(revert))
            window = focused.value
        if window <= 1:
            return ""
        _, title, _ = self._property(window, b"_NET_WM_NAME")
        if title:
            return title.decode("utf-8", errors="replace")
        value = ctypes.c_void_p()
        if not self.xlib.XFetchName(self.display, window, ctypes.byref(value)) or not value:
            return ""
        try:
            return ctypes.string_at(value).decode("utf-8", errors="replace")
        finally:
            self.xlib.XFree(value)
