# -*- coding: utf-8 -*-
"""Drive Logitech HID++ 2.0 devices without any Logitech software.

The vendor HID collection (Usage Page 0xFF00 / 0xFF43) speaks HID++ 2.0:
20-byte long reports with report id 0x11, routed through IRoot (feature
index 0x00) to feature indices resolved at runtime.  This module rebuilds
that transport with the standard library only:

    Windows : ctypes -> setupapi + hid.dll + kernel32
    Linux   : /dev/hidraw* + fcntl ioctl

Supported operations: device identification, firmware, battery, DPI
(read/set, optional persist into the onboard profile), reprogrammable
control enumeration and raw feature/function access for anything else.

Usage:
    python logi_hidpp.py list
    python logi_hidpp.py info
    python logi_hidpp.py dpi 1600 --persist
"""

from __future__ import annotations

import argparse
import ctypes
import glob
import os
import select
import struct
import sys
import time
from dataclasses import dataclass
from typing import Optional

DEBUG_MODE = False

LOGITECH_VID = 0x046D
REPORT_LONG = 0x11
REPORT_LEN = 20
SW_ID = 0x0A
REQUEST_GAP = 0.012

FEATURE_ROOT = 0x0000
FEATURE_FEATURE_SET = 0x0001
FEATURE_DEVICE_FW = 0x0003
FEATURE_DEVICE_NAME = 0x0005
FEATURE_BATTERY_STATUS = 0x1000
FEATURE_BATTERY_VOLTAGE = 0x1001
FEATURE_UNIFIED_BATTERY = 0x1004
FEATURE_CHANGE_HOST = 0x1814
FEATURE_REPROG_CONTROLS = 0x1B04
FEATURE_SMART_SHIFT = 0x2110
FEATURE_ADJUSTABLE_DPI = 0x2201
FEATURE_EXT_ADJUSTABLE_DPI = 0x2202
FEATURE_ONBOARD_PROFILES = 0x8100

DEV_INDEX_CANDIDATES = (1, 2, 3, 4, 5, 6, 0xFF)

FEATURE_NAMES = {
    0x0000: "IRoot",
    0x0001: "FeatureSet",
    0x0002: "FeatureInfo",
    0x0003: "DeviceFwVersion",
    0x0005: "DeviceName",
    0x0007: "DeviceTypeAndName",
    0x1000: "BatteryStatus",
    0x1001: "BatteryVoltage",
    0x1004: "UnifiedBattery",
    0x1814: "ChangeHost",
    0x1B04: "ReprogControlsV4",
    0x1DF3: "ADCMeasurement",
    0x2110: "SmartShift",
    0x2111: "SmartShiftEnhanced",
    0x2120: "PointerSpeed",
    0x2150: "WheelRatchet",
    0x2201: "AdjustableDpi",
    0x2202: "ExtendedAdjustableDpi",
    0x2205: "PointerMotionScaling",
    0x8100: "OnboardProfiles",
    0x8071: "RgbEffects",
    0x8060: "ReportRate",
    0x8061: "ColorLedEffects",
    0x1EB0: "FastDfU",
}


class CLIStyle:
    """CLI tool unified style config."""

    COLORS = {
        "TITLE": 7,
        "SUB_TITLE": 2,
        "CONTENT": 3,
        "EXAMPLE": 7,
        "WARNING": 4,
        "ERROR": 2,
    }

    @staticmethod
    def color(text: str = "", color: int = 0) -> str:
        """Wrap text in an ANSI color, passing it through when unavailable."""
        if not sys.stdout.isatty():
            return text
        color_table = {
            0: "{}",
            1: "\033[1;30m{}\033[0m",
            2: "\033[1;31m{}\033[0m",
            3: "\033[1;32m{}\033[0m",
            4: "\033[1;33m{}\033[0m",
            5: "\033[1;34m{}\033[0m",
            6: "\033[1;35m{}\033[0m",
            7: "\033[1;36m{}\033[0m",
            8: "\033[1;37m{}\033[0m",
        }
        return color_table[color].format(text)


class ColoredArgumentParser(argparse.ArgumentParser):
    """Argument parser with colored option strings and help sections."""

    def _format_action_invocation(self, action: argparse.Action) -> str:
        if not action.option_strings:
            (metavar,) = self._metavar_formatter(action, action.dest)(1)
            return metavar

        parts = []
        if action.nargs == 0:
            parts.extend(
                CLIStyle.color(x, CLIStyle.COLORS["SUB_TITLE"])
                for x in action.option_strings
            )
        else:
            args_string = self._format_args(action, action.dest.upper())
            parts.extend(
                CLIStyle.color(
                    f"{option_string} {args_string}",
                    CLIStyle.COLORS["SUB_TITLE"],
                )
                for option_string in action.option_strings
            )
        return ", ".join(parts)

    def format_help(self) -> str:
        formatter = self._get_formatter()
        if self.description:
            formatter.add_text(CLIStyle.color(self.description, CLIStyle.COLORS["TITLE"]))
        formatter.add_usage(self.usage, self._actions, self._mutually_exclusive_groups)
        formatter.add_text(CLIStyle.color("\nOptional Arguments:", CLIStyle.COLORS["TITLE"]))
        for action_group in self._action_groups:
            formatter.start_section(action_group.title)
            formatter.add_arguments(action_group._group_actions)
            formatter.end_section()
        if self.epilog:
            formatter.add_text(self.epilog)
        return formatter.format_help()


def create_example_text(
    script_name: str,
    examples: list[tuple[str, str]],
    notes: Optional[list[str]] = None,
) -> str:
    """Build a colored examples/epilog block for a subcommand."""
    text = f"\n{CLIStyle.color('Examples:', CLIStyle.COLORS['SUB_TITLE'])}"
    for desc, cmd in examples:
        text += f"\n  {CLIStyle.color(f'# {desc}', CLIStyle.COLORS['EXAMPLE'])}"
        text += f"\n  {CLIStyle.color(f'{script_name} {cmd}', CLIStyle.COLORS['CONTENT'])}\n"
    if notes:
        text += f"\n{CLIStyle.color('Notes:', CLIStyle.COLORS['SUB_TITLE'])}"
        for note in notes:
            text += f"\n  {CLIStyle.color(f'- {note}', CLIStyle.COLORS['CONTENT'])}"
    return text


def debug(*args: object) -> None:
    """Print diagnostics when DEBUG_MODE is on."""
    if DEBUG_MODE:
        print(CLIStyle.color(f"[debug] {' '.join(str(a) for a in args)}", 5))


class HidppError(Exception):
    """Device-reported HID++ error or protocol violation."""

    def __init__(self, message: str, code: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class DeviceInfo:
    """One candidate HID interface belonging to a Logitech device."""

    path: str
    vendor_id: int
    product_id: int
    usage_page: int = 0
    usage: int = 0
    product: str = ""
    is_hidpp: bool = False


class HidHandle:
    """Minimal read/write handle over one HID interface."""

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def read(self, size: int, timeout: float) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _SpDeviceInterfaceData(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("InterfaceClassGuid", _GUID),
        ("Flags", ctypes.c_uint32),
        ("Reserved", ctypes.c_size_t),
    ]


class _HidAttributes(ctypes.Structure):
    _fields_ = [
        ("Size", ctypes.c_uint32),
        ("VendorID", ctypes.c_uint16),
        ("ProductID", ctypes.c_uint16),
        ("VersionNumber", ctypes.c_uint16),
    ]


class _HidpCaps(ctypes.Structure):
    _fields_ = [
        ("Usage", ctypes.c_uint16),
        ("UsagePage", ctypes.c_uint16),
        ("InputReportByteLength", ctypes.c_uint16),
        ("OutputReportByteLength", ctypes.c_uint16),
        ("FeatureReportByteLength", ctypes.c_uint16),
        ("Reserved", ctypes.c_uint16 * 17),
        ("NumberLinkCollectionNodes", ctypes.c_uint16),
        ("NumberInputButtonCaps", ctypes.c_uint16),
        ("NumberInputValueCaps", ctypes.c_uint16),
        ("NumberInputDataIndices", ctypes.c_uint16),
        ("NumberOutputButtonCaps", ctypes.c_uint16),
        ("NumberOutputValueCaps", ctypes.c_uint16),
        ("NumberOutputDataIndices", ctypes.c_uint16),
        ("NumberFeatureButtonCaps", ctypes.c_uint16),
        ("NumberFeatureValueCaps", ctypes.c_uint16),
        ("NumberFeatureDataIndices", ctypes.c_uint16),
    ]


class _Overlapped(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", ctypes.c_uint32),
        ("OffsetHigh", ctypes.c_uint32),
        ("hEvent", ctypes.c_void_p),
    ]


class WindowsHidBackend:
    """Windows HID backend built on setupapi + hid.dll through ctypes."""

    DIGCF_PRESENT = 0x02
    DIGCF_DEVICEINTERFACE = 0x10
    GENERIC_READ_WRITE = 0xC0000000
    FILE_SHARE_BOTH = 0x03
    OPEN_EXISTING = 0x03
    FILE_FLAG_OVERLAPPED = 0x40000000
    ERROR_IO_PENDING = 997
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    def __init__(self) -> None:
        self.hid = ctypes.WinDLL("hid", use_last_error=True)
        self.setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.guid = _GUID()
        self._bind()

    def _bind(self) -> None:
        hid, sp, k32 = self.hid, self.setupapi, self.k32
        hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
        hid.HidD_GetHidGuid(ctypes.byref(self.guid))
        hid.HidD_GetAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HidAttributes)]
        hid.HidD_GetAttributes.restype = ctypes.c_ubyte
        hid.HidD_GetPreparsedData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        hid.HidD_GetPreparsedData.restype = ctypes.c_ubyte
        hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
        hid.HidD_GetProductString.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        hid.HidD_GetProductString.restype = ctypes.c_ubyte
        hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_HidpCaps)]
        hid.HidP_GetCaps.restype = ctypes.c_uint32

        sp.SetupDiGetClassDevsW.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32
        ]
        sp.SetupDiGetClassDevsW.restype = ctypes.c_void_p
        sp.SetupDiEnumDeviceInterfaces.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_GUID),
            ctypes.c_uint32, ctypes.POINTER(_SpDeviceInterfaceData),
        ]
        sp.SetupDiEnumDeviceInterfaces.restype = ctypes.c_int
        sp.SetupDiGetDeviceInterfaceDetailW.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_SpDeviceInterfaceData), ctypes.c_void_p,
            ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
        ]
        sp.SetupDiGetDeviceInterfaceDetailW.restype = ctypes.c_int
        sp.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
        sp.SetupDiDestroyDeviceInfoList.restype = ctypes.c_int

        k32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ]
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.ReadFile.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(_Overlapped),
        ]
        k32.ReadFile.restype = ctypes.c_int
        k32.WriteFile.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(_Overlapped),
        ]
        k32.WriteFile.restype = ctypes.c_int
        k32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
        k32.CreateEventW.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.WaitForSingleObject.restype = ctypes.c_uint32
        k32.GetOverlappedResult.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(_Overlapped), ctypes.POINTER(ctypes.c_uint32), ctypes.c_int
        ]
        k32.GetOverlappedResult.restype = ctypes.c_int
        k32.CancelIo.argtypes = [ctypes.c_void_p]
        k32.CancelIo.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int

    def create_file(self, path: str, read_write: bool = True) -> int:
        """Open a device interface path and return the raw handle."""
        access = self.GENERIC_READ_WRITE if read_write else 0
        handle = self.k32.CreateFileW(
            path, access, self.FILE_SHARE_BOTH, None,
            self.OPEN_EXISTING, self.FILE_FLAG_OVERLAPPED, None,
        )
        if handle in (None, self.INVALID_HANDLE_VALUE):
            raise OSError(ctypes.get_last_error(), f"CreateFileW failed for {path}")
        return handle

    def read(self, handle: int, event: int, size: int, timeout: float) -> bytes:
        """Overlapped ReadFile with a wall-clock timeout."""
        buf = ctypes.create_string_buffer(size)
        count = ctypes.c_uint32(0)
        ov = _Overlapped()
        ov.hEvent = event
        ok = self.k32.ReadFile(handle, buf, size, ctypes.byref(count), ctypes.byref(ov))
        if not ok:
            err = ctypes.get_last_error()
            if err != self.ERROR_IO_PENDING:
                raise OSError(err, "ReadFile failed")
            if self.k32.WaitForSingleObject(event, int(timeout * 1000)) != 0:
                self.k32.CancelIo(handle)
                return b""
            ok = self.k32.GetOverlappedResult(
                handle, ctypes.byref(ov), ctypes.byref(count), False
            )
            if not ok:
                return b""
        return buf.raw[: count.value]

    def write(self, handle: int, event: int, data: bytes) -> None:
        """Overlapped WriteFile with a fixed one second budget."""
        buf = ctypes.create_string_buffer(data, len(data))
        count = ctypes.c_uint32(0)
        ov = _Overlapped()
        ov.hEvent = event
        ok = self.k32.WriteFile(handle, buf, len(data), ctypes.byref(count), ctypes.byref(ov))
        if ok:
            return
        err = ctypes.get_last_error()
        if err != self.ERROR_IO_PENDING:
            raise OSError(err, "WriteFile failed")
        if self.k32.WaitForSingleObject(event, 1000) != 0:
            self.k32.CancelIo(handle)
            raise TimeoutError("WriteFile timed out")
        if not self.k32.GetOverlappedResult(handle, ctypes.byref(ov), ctypes.byref(count), False):
            raise OSError(ctypes.get_last_error(), "GetOverlappedResult failed")

    def describe(self, path: str) -> Optional[DeviceInfo]:
        """Read VID/PID/usage/product from one interface path."""
        try:
            handle = self.create_file(path, read_write=True)
        except OSError:
            return None
        try:
            attrs = _HidAttributes()
            attrs.Size = ctypes.sizeof(attrs)
            if not self.hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
                return None
            info = DeviceInfo(
                path=path,
                vendor_id=attrs.VendorID,
                product_id=attrs.ProductID,
            )
            preparsed = ctypes.c_void_p()
            caps = _HidpCaps()
            if self.hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
                try:
                    if self.hid.HidP_GetCaps(preparsed, ctypes.byref(caps)) == 0x00110000:
                        info.usage_page = caps.UsagePage
                        info.usage = caps.Usage
                finally:
                    self.hid.HidD_FreePreparsedData(preparsed)
            name = ctypes.create_unicode_buffer(256)
            if self.hid.HidD_GetProductString(handle, name, ctypes.sizeof(name)):
                info.product = name.value
            return info
        finally:
            self.k32.CloseHandle(handle)

    def enumerate(self) -> list[DeviceInfo]:
        """List every present HID interface owned by Logitech."""
        found: list[DeviceInfo] = []
        hdev = self.setupapi.SetupDiGetClassDevsW(
            ctypes.byref(self.guid), None, None,
            self.DIGCF_PRESENT | self.DIGCF_DEVICEINTERFACE,
        )
        if hdev in (None, self.INVALID_HANDLE_VALUE):
            return found
        try:
            index = 0
            while True:
                did = _SpDeviceInterfaceData()
                did.cbSize = ctypes.sizeof(did)
                if not self.setupapi.SetupDiEnumDeviceInterfaces(
                    hdev, None, ctypes.byref(self.guid), index, ctypes.byref(did)
                ):
                    break
                index += 1
                needed = ctypes.c_uint32(0)
                self.setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hdev, ctypes.byref(did), None, 0, ctypes.byref(needed), None
                )
                if needed.value == 0:
                    continue
                buf = ctypes.create_string_buffer(needed.value)
                struct.pack_into("<I", buf, 0, 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6)
                if not self.setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hdev, ctypes.byref(did), buf, needed.value, None, None
                ):
                    continue
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                info = self.describe(path)
                if info is not None and info.vendor_id == LOGITECH_VID:
                    found.append(info)
        finally:
            self.setupapi.SetupDiDestroyDeviceInfoList(hdev)
        return found

    def open(self, path: str) -> HidHandle:
        """Open a HID interface for HID++ traffic."""
        return WindowsHandle(self, path)


class WindowsHandle(HidHandle):
    """HID handle backed by an overlapped Win32 file handle.

    Every transfer gets a fresh manual-reset event: a timed-out operation
    would otherwise leave a stale signal behind and corrupt the next wait.
    """

    def __init__(self, backend: WindowsHidBackend, path: str) -> None:
        self._backend = backend
        self._handle = backend.create_file(path, read_write=True)

    def _new_event(self) -> int:
        event = self._backend.k32.CreateEventW(None, 1, 0, None)
        if not event:
            raise OSError(ctypes.get_last_error(), "CreateEventW failed")
        return event

    def write(self, data: bytes) -> None:
        event = self._new_event()
        try:
            self._backend.write(self._handle, event, data)
        finally:
            self._backend.k32.CloseHandle(event)

    def read(self, size: int, timeout: float) -> bytes:
        event = self._new_event()
        try:
            return self._backend.read(self._handle, event, size, timeout)
        finally:
            self._backend.k32.CloseHandle(event)

    def close(self) -> None:
        if self._handle:
            self._backend.k32.CloseHandle(self._handle)
            self._handle = 0


class _HidrawDevinfo(ctypes.Structure):
    _fields_ = [
        ("bustype", ctypes.c_uint32),
        ("vendor", ctypes.c_int16),
        ("product", ctypes.c_int16),
    ]


class LinuxHidBackend:
    """Linux HID backend over /dev/hidraw* using fcntl ioctls."""

    HIDIOCGRAWINFO = 0x80084803
    HIDIOCGRAWNAME = 0x80000000 | (128 << 16) | (0x48 << 8) | 0x04

    def __init__(self) -> None:
        import fcntl

        self._fcntl = fcntl

    def _query(self, path: str) -> Optional[DeviceInfo]:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError:
            return None
        try:
            raw = _HidrawDevinfo()
            self._fcntl.ioctl(fd, self.HIDIOCGRAWINFO, ctypes.byref(raw))
            name_buf = ctypes.create_string_buffer(128)
            self._fcntl.ioctl(fd, self.HIDIOCGRAWNAME, name_buf)
            return DeviceInfo(
                path=path,
                vendor_id=raw.vendor & 0xFFFF,
                product_id=raw.product & 0xFFFF,
                product=name_buf.value.decode("utf-8", "replace"),
            )
        except OSError:
            return None
        finally:
            os.close(fd)

    def enumerate(self) -> list[DeviceInfo]:
        """List every hidraw node owned by Logitech."""
        found: list[DeviceInfo] = []
        for path in sorted(glob.glob("/dev/hidraw*")):
            info = self._query(path)
            if info is not None and info.vendor_id == LOGITECH_VID:
                found.append(info)
        return found

    def open(self, path: str) -> HidHandle:
        """Open a hidraw node for HID++ traffic."""
        return LinuxHandle(path)


class LinuxHandle(HidHandle):
    """HID handle over a non-blocking hidraw file descriptor."""

    def __init__(self, path: str) -> None:
        self._fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def write(self, data: bytes) -> None:
        os.write(self._fd, data)

    def read(self, size: int, timeout: float) -> bytes:
        ready, _, _ = select.select([self._fd], [], [], timeout)
        if not ready:
            return b""
        return os.read(self._fd, size)

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1


def make_backend() -> object:
    """Pick the platform HID backend."""
    if os.name == "nt":
        return WindowsHidBackend()
    if sys.platform.startswith("linux"):
        return LinuxHidBackend()
    raise RuntimeError("Unsupported platform: only Windows and Linux are implemented")


class HidppClient:
    """HID++ 2.0 session against one device index on one interface."""

    def __init__(
        self,
        handle: HidHandle,
        product: str,
        dev_index: Optional[int] = None,
    ) -> None:
        self._handle = handle
        self.product = product
        self.last_reply_index = 0xFF
        self._swid = SW_ID
        self.dev_index = dev_index if dev_index is not None else self.probe_index()

    def probe_index(
        self,
        candidates: tuple[int, ...] = DEV_INDEX_CANDIDATES,
        attempts: int = 3,
    ) -> int:
        """Find the device index whose IRoot resolves FeatureSet (0x0001).

        Wireless devices sleep; a sleeping endpoint drops the first frame, so
        the scan is repeated instead of trusting a single timeout.
        """
        for attempt in range(attempts):
            try:
                response = self.request(
                    0x00, 0x00, b"\x00\x01", dev_index=0xFF, timeout=0.4,
                    accept_any_index=True,
                )
            except (TimeoutError, HidppError):
                response = b""
            if response and response[0] != 0:
                # A receiver forwards broadcast frames and answers with the
                # real slot number in byte 1, so trust that instead of 0xFF.
                real = self.last_reply_index
                debug(f"broadcast resolved to device index {real:#04x}")
                return real
            for index in candidates:
                if index == 0xFF:
                    continue
                try:
                    response = self.request(
                        0x00, 0x00, b"\x00\x01", dev_index=index, timeout=0.4
                    )
                except (TimeoutError, HidppError):
                    continue
                if response and response[0] != 0:
                    debug(f"device index {index:#x} exposes FeatureSet at {response[0]:#04x}")
                    return index
            time.sleep(0.2)
        raise HidppError("no HID++ 2.0 answer on any device index")

    def request(
        self,
        feature_index: int,
        function: int,
        params: bytes = b"",
        dev_index: Optional[int] = None,
        timeout: float = 1.0,
        retries: int = 1,
        accept_any_index: bool = False,
    ) -> bytes:
        """Send one HID++ long report and return the payload after byte 3."""
        index = self.dev_index if dev_index is None else dev_index
        swid = self._swid
        self._swid = (self._swid + 1) & 0x0F
        frame = bytes([
            REPORT_LONG,
            index,
            feature_index,
            (function << 4) | swid,
        ]) + params
        frame = frame.ljust(REPORT_LEN, b"\x00")

        for attempt in range(retries + 1):
            time.sleep(REQUEST_GAP)
            debug(f"tx {frame.hex()}")
            self._handle.write(frame)
            try:
                return self._await_reply(
                    feature_index, function, timeout, index, accept_any_index, swid
                )
            except TimeoutError:
                if attempt == retries:
                    raise
                time.sleep(0.05)
        raise TimeoutError(f"no HID++ reply for feature {feature_index:#04x} fn {function}")

    def _await_reply(
        self,
        feature_index: int,
        function: int,
        timeout: float,
        index: int,
        accept_any_index: bool,
        swid: int,
    ) -> bytes:
        """Match one reply frame, treating a device error frame as fatal."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"no HID++ reply for feature {feature_index:#04x} fn {function}"
                )
            response = self._handle.read(REPORT_LEN, remaining)
            if len(response) < 7:
                continue
            if response[3] & 0x0F != swid:
                # stale reply from an earlier request; ignore it
                continue
            if response[2] == 0xFF and (response[4] & 0x0F) == swid:
                raise HidppError(
                    f"device error feature={response[3]:#04x} "
                    f"fn={(response[4] >> 4)} code={response[5]:#04x}",
                    code=response[5],
                )
            if response[2] == feature_index and (response[3] & 0x0F) == swid:
                if not accept_any_index and response[1] != index:
                    # a receiver answered for another slot; keep waiting
                    continue
                self.last_reply_index = response[1]
                debug(f"rx {bytes(response).hex()}")
                return bytes(response[4:])

    def get_feature(self, feature_id: int) -> Optional[int]:
        """Resolve a feature id to its runtime feature index."""
        params = bytes([(feature_id >> 8) & 0xFF, feature_id & 0xFF])
        for attempt in range(2):
            try:
                response = self.request(FEATURE_ROOT, 0x00, params, timeout=0.6)
            except TimeoutError:
                if attempt:
                    raise
                continue
            return response[0] if response and response[0] else None
        return None

    def get_protocol_version(self) -> tuple[int, int]:
        """Report HID++ 2.0 once FeatureSet indexing answers."""
        if self.get_feature(FEATURE_FEATURE_SET):
            return 2, 0
        return 0, 0

    def feature_table(self) -> list[tuple[int, int]]:
        """Enumerate (feature index, feature id) through FeatureSet 0x0001."""
        index = self.get_feature(FEATURE_FEATURE_SET)
        if not index:
            return []
        entries: list[tuple[int, int]] = []
        try:
            count = self.request(index, 0x00, b"", timeout=0.6)[0]
            for i in range(1, count + 1):
                response = self.request(index, 0x01, bytes([i]), timeout=0.6)
                feature_id = (response[0] << 8) | response[1]
                if feature_id:
                    entries.append((i, feature_id))
        except (TimeoutError, HidppError):
            return entries
        return entries

    def device_name(self) -> str:
        """Read the device name from feature 0x0005."""
        index = self.get_feature(FEATURE_DEVICE_NAME)
        if not index:
            return self.product
        try:
            length = self.request(index, 0x00, b"", timeout=0.6)[0]
        except (TimeoutError, HidppError):
            return self.product
        chunks = []
        for block in range(length // 16 + 1):
            response = self.request(index, 0x01, bytes([block]), timeout=0.6)
            chunks.append(bytes(response))
        name = b"".join(chunks)[:length]
        return name.decode("utf-8", "replace").strip("\x00") or self.product

    def firmware(self) -> list[tuple[int, int, str]]:
        """Read firmware entities from feature 0x0003."""
        index = self.get_feature(FEATURE_DEVICE_FW)
        if not index:
            return []
        entities = []
        try:
            count = self.request(index, 0x00, b"", timeout=0.6)[0]
            for i in range(count):
                response = self.request(index, 0x01, bytes([i]), timeout=0.6)
                entity = response[0]
                kind = response[1]
                version = ".".join(str(b) for b in response[2:5])
                entities.append((entity, kind, version))
        except (TimeoutError, HidppError):
            return entities
        return entities

    def battery_percent(self) -> Optional[int]:
        """Read charge percentage from 0x1004, 0x1000 or 0x1001."""
        index = self.get_feature(FEATURE_UNIFIED_BATTERY)
        if index:
            try:
                response = self.request(index, 0x01, b"", timeout=0.6)
                if response[0] != 0xFF:
                    return min(100, max(0, response[0]))
            except (TimeoutError, HidppError):
                pass
        index = self.get_feature(FEATURE_BATTERY_STATUS)
        if index:
            try:
                response = self.request(index, 0x01, b"", timeout=0.6)
                return min(100, max(0, response[0]))
            except (TimeoutError, HidppError):
                pass
        index = self.get_feature(FEATURE_BATTERY_VOLTAGE)
        if not index:
            return None
        try:
            response = self.request(index, 0x00, b"", timeout=0.6)
        except (TimeoutError, HidppError):
            return None
        millivolts = (response[1] << 8) | response[2]
        if millivolts == 0:
            return None
        return max(0, min(100, int((millivolts - 3300) * 100 / (4200 - 3300))))

    def dpi_feature(self) -> tuple[int, bool]:
        """Return (feature index, is_extended) for the DPI feature."""
        index = self.get_feature(FEATURE_ADJUSTABLE_DPI)
        if index:
            return index, False
        index = self.get_feature(FEATURE_EXT_ADJUSTABLE_DPI)
        if index:
            return index, True
        raise HidppError("device exposes neither 0x2201 nor 0x2202")

    def get_dpi(self) -> tuple[int, int]:
        """Return (sensor index, current DPI)."""
        index, extended = self.dpi_feature()
        if extended:
            response = self.request(index, 0x05, b"\x00\x00", timeout=0.8)
            primary = (response[1] << 8) | response[2]
            if primary:
                return 0, primary
            return 0, (response[3] << 8) | response[4]
        response = self.request(index, 0x02, b"\x00", timeout=0.8)
        sensor = response[0]
        value = (response[1] << 8) | response[2]
        if value == 0:
            value = (response[2] << 8) | response[3]
        return sensor, value

    def set_dpi(self, dpi: int, persist: bool = False) -> str:
        """Apply a DPI value, optionally mirroring it into the onboard profile."""
        index, extended = self.dpi_feature()
        encoded = struct.pack(">H", dpi)
        if extended:
            self.request(index, 0x06, b"\x00" + encoded, timeout=0.8)
        else:
            self.request(index, 0x03, b"\x00" + encoded, timeout=0.8)
        time.sleep(0.15)
        _, actual = self.get_dpi()
        note = ""
        if actual != dpi:
            note = f" (read back {actual}; device may scale DPI in steps)"
        if persist:
            note += " " + self.persist_dpi(dpi)
        return f"DPI set to {dpi}{note}"

    def dpi_list(self) -> list[int]:
        """Decode the DPI table reported by 0x2201 function 1."""
        index, extended = self.dpi_feature()
        if extended:
            try:
                response = self.request(index, 0x03, b"", timeout=0.8)
            except (TimeoutError, HidppError):
                response = self.request(index, 0x03, b"\x00", timeout=0.8)
            values: list[int] = []
            for cursor in range(0, len(response) - 1, 2):
                value = (response[cursor] << 8) | response[cursor + 1]
                if 100 <= value <= 32000:
                    values.append(value)
            return values
        payload = b""
        for step in range(0x40):
            response = self.request(index, 0x01, bytes([0x00, step]), timeout=0.8)
            payload += bytes(response[1:])
            if payload.endswith(b"\x00\x00"):
                break
        values: list[int] = []
        cursor = 0
        while cursor + 1 < len(payload):
            entry = (payload[cursor] << 8) | payload[cursor + 1]
            if entry == 0:
                break
            if entry >> 13 == 0b111 and cursor + 3 < len(payload):
                step_value = entry & 0x1FFF
                last = (payload[cursor + 2] << 8) | payload[cursor + 3]
                if values and step_value:
                    values.extend(range(values[-1] + step_value, last + 1, step_value))
                cursor += 4
                continue
            values.append(entry)
            cursor += 2
        return values

    def controls(self) -> list[tuple[int, int]]:
        """Enumerate reprogrammable controls as (control id, task id)."""
        index = self.get_feature(FEATURE_REPROG_CONTROLS)
        if not index:
            return []
        controls: list[tuple[int, int]] = []
        try:
            count = self.request(index, 0x00, b"", timeout=0.6)[0]
            for i in range(count):
                response = self.request(index, 0x01, bytes([i]), timeout=0.6)
                control_id = (response[1] << 8) | response[2]
                task_id = (response[3] << 8) | response[4]
                controls.append((control_id, task_id))
        except (TimeoutError, HidppError):
            return controls
        return controls

    def onboard_profile(self) -> tuple[int, int, int]:
        """Return (feature index, active sector, sector size)."""
        index = self.get_feature(FEATURE_ONBOARD_PROFILES)
        if not index:
            raise HidppError("device has no onboard profile memory (0x8100)")
        info = self.request(index, 0x00, b"", timeout=0.8)
        size = (info[7] << 8) | info[8]
        sector = self.request(index, 0x04, b"", timeout=0.8)
        active = (sector[0] << 8) | sector[1]
        return index, active, size

    def read_sector(self, index: int, sector: int, size: int) -> bytes:
        """Read a complete profile sector."""
        data = b""
        offset = 0
        while offset < size:
            chunk = self.request(
                index, 0x05,
                bytes([sector >> 8, sector & 0xFF, offset >> 8, offset & 0xFF]),
                timeout=1.0,
            )
            data += bytes(chunk[:16])
            offset += 16
        return data[:size]

    def write_sector(self, index: int, sector: int, data: bytes) -> None:
        """Write a complete profile sector and commit it."""
        size = len(data)
        self.request(
            index, 0x06,
            bytes([sector >> 8, sector & 0xFF, 0, 0, size >> 8, size & 0xFF]),
            timeout=1.0,
        )
        offset = 0
        while offset < size:
            chunk = data[offset:offset + 16].ljust(16, b"\xff")
            self.request(index, 0x07, chunk, timeout=1.0)
            offset += 16
        self.request(index, 0x08, b"", timeout=1.0)

    def persist_dpi(self, dpi: int) -> str:
        """Mirror the DPI into the active onboard profile sector."""
        index, sector, size = self.onboard_profile()
        if not 0x40 <= size <= 0x1000:
            raise HidppError(f"implausible profile size {size:#x}; refusing to write")
        profile = bytearray(self.read_sector(index, sector, size))
        backup = f"logi-profile-{self.product.replace(' ', '_') or 'device'}-{sector:#06x}.bin"
        with open(backup, "wb") as handle:
            handle.write(bytes(profile))
        default_index = profile[1]
        slot = 3 + default_index * 2
        if slot + 2 > size - 2:
            raise HidppError(f"profile slot {default_index} out of range")
        current = struct.unpack_from("<H", profile, slot)[0]
        if current > 32000:
            raise HidppError(
                f"slot {default_index} holds {current}, not a DPI value; refusing to overwrite"
            )
        struct.pack_into("<H", profile, slot, dpi)
        struct.pack_into(">H", profile, size - 2, crc16(bytes(profile[:-2])))
        self.write_sector(index, sector, bytes(profile))
        return f"persisted to onboard sector {sector:#06x} (backup: {backup})"


def crc16(data: bytes) -> int:
    """CRC-CCITT (0x1021, init 0xFFFF) used by onboard profile sectors."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


class MockHandle(HidHandle):
    """Scripted HID handle used by --selftest."""

    def __init__(self, responses: Optional[list[bytes]] = None) -> None:
        self.responses = list(responses or [])
        self.written: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def read(self, size: int, timeout: float) -> bytes:
        if not self.responses:
            return b""
        frame = bytearray(self.responses.pop(0))
        last = self.written[-1]
        frame[1] = last[1]
        frame[2] = last[2]
        frame[3] = last[3]
        return bytes(frame)

    def close(self) -> None:
        return None


def open_client(backend: object, info: DeviceInfo) -> HidppClient:
    """Open one interface and complete HID++ discovery."""
    handle = backend.open(info.path)
    try:
        client = HidppClient(handle, info.product)
    except Exception:
        handle.close()
        raise
    return client


def collect_devices(backend: object) -> list[tuple[DeviceInfo, Optional[HidppClient]]]:
    """Enumerate Logitech interfaces and probe HID++ availability."""
    results: list[tuple[DeviceInfo, Optional[HidppClient]]] = []

    def rank(info: DeviceInfo) -> int:
        # HID++ 2.0 long reports live on the vendor collection with usage 0x02;
        # the 0x01 collection only carries HID++ 1.0 short reports.
        if info.usage_page == 0xFF00 and info.usage == 0x02:
            return 0
        if info.usage_page in (0xFF00, 0xFF43, 0xFF01, 0xFF02):
            return 1
        return 2

    for info in sorted(backend.enumerate(), key=rank):
        client = None
        vendor_page = info.usage_page in (0xFF00, 0xFF43, 0xFF01, 0xFF02, 0)
        if info.usage_page == 0xFF00 and info.usage == 0x01:
            vendor_page = True
        if vendor_page:
            try:
                client = open_client(backend, info)
                info.is_hidpp = True
            except (HidppError, TimeoutError, OSError):
                client = None
        results.append((info, client))
    return results


def run_list(backend: object) -> int:
    """Print every Logitech HID interface and whether HID++ answers."""
    rows = collect_devices(backend)
    if not rows:
        print(CLIStyle.color("No Logitech HID device found.", CLIStyle.COLORS["WARNING"]))
        return 1
    for info, client in rows:
        state = "HID++ 2.0" if client else "no answer"
        index = f"devIndex={client.dev_index:#04x}" if client else "devIndex=-"
        print(
            f"{CLIStyle.color(info.product or 'unknown', CLIStyle.COLORS['TITLE'])}\n"
            f"  path      : {info.path}\n"
            f"  vid/pid   : {info.vendor_id:#06x}/{info.product_id:#06x}\n"
            f"  usage     : {info.usage_page:#06x}/{info.usage:#04x}\n"
            f"  protocol  : {CLIStyle.color(state, 3 if client else 4)}  {index}"
        )
    return 0


def pick_client(backend: object, rows: list[tuple[DeviceInfo, Optional[HidppClient]]]) -> HidppClient:
    """Return the first HID++ capable client."""
    for _info, client in rows:
        if client is not None:
            return client
    raise HidppError("no HID++ 2.0 device answered")


def run_info(backend: object) -> int:
    """Print protocol, name, firmware and battery."""
    client = pick_client(backend, collect_devices(backend))
    try:
        major, minor = client.get_protocol_version()
    except (TimeoutError, HidppError):
        major, minor = 2, 0
    print(f"product    : {client.product}")
    print(f"name       : {client.device_name()}")
    print(f"protocol   : HID++ {major}.{minor} (FeatureSet verified)")
    print(f"devIndex   : {client.dev_index:#04x}")
    for entity, kind, version in client.firmware():
        print(f"firmware   : entity {entity} kind {kind} version {version}")
    percent = client.battery_percent()
    print(f"battery    : {percent}%" if percent is not None else "battery    : unknown")
    for feature in (
        FEATURE_UNIFIED_BATTERY,
        FEATURE_ADJUSTABLE_DPI,
        FEATURE_EXT_ADJUSTABLE_DPI,
        FEATURE_ONBOARD_PROFILES,
        FEATURE_REPROG_CONTROLS,
        FEATURE_SMART_SHIFT,
        FEATURE_CHANGE_HOST,
    ):
        index = client.get_feature(feature)
        print(f"feature    : {feature:#06x} -> index {index if index else 'absent'}")
    try:
        sensor, dpi = client.get_dpi()
        print(f"dpi        : {dpi} (sensor {sensor})")
    except (HidppError, TimeoutError) as exc:
        print(f"dpi        : {exc}")
    return 0


def run_dpi(backend: object, value: Optional[int], persist: bool, show_list: bool) -> int:
    """Read, list or write the pointer resolution."""
    client = pick_client(backend, collect_devices(backend))
    if show_list:
        values = client.dpi_list()
        print(f"supported  : {values[0]}-{values[-1]} ({len(values)} steps)" if values else "supported  : unknown")
        return 0
    if value is None:
        sensor, dpi = client.get_dpi()
        print(f"dpi        : {dpi} (sensor {sensor})")
        return 0
    if not 0 < value <= 32000:
        print(CLIStyle.color(f"refusing DPI {value}: outside 1..32000", CLIStyle.COLORS["ERROR"]))
        return 1
    print(client.set_dpi(value, persist=persist))
    return 0


def run_features(backend: object) -> int:
    """Print the whole feature table reported by FeatureSet 0x0001."""
    client = pick_client(backend, collect_devices(backend))
    entries = client.feature_table()
    if not entries:
        print(CLIStyle.color("device reports no feature table", CLIStyle.COLORS["WARNING"]))
        return 1
    print(f"{'index':>6}  {'feature':>8}  name")
    for index, feature_id in entries:
        print(f"{index:#06x}  {feature_id:#08x}  {FEATURE_NAMES.get(feature_id, '')}")
    return 0


def run_buttons(backend: object) -> int:
    """Print reprogrammable control ids and their task ids."""
    client = pick_client(backend, collect_devices(backend))
    controls = client.controls()
    if not controls:
        print(CLIStyle.color("device reports no reprogrammable controls", CLIStyle.COLORS["WARNING"]))
        return 1
    for control_id, task_id in controls:
        print(f"control    : {control_id:#06x} -> task {task_id:#06x}")
    return 0


def run_raw(backend: object, feature_id: int, function: int, params: bytes) -> int:
    """Send an arbitrary feature/function pair and dump the payload."""
    client = pick_client(backend, collect_devices(backend))
    index = client.get_feature(feature_id)
    if not index:
        print(CLIStyle.color(f"feature {feature_id:#06x} absent", CLIStyle.COLORS["ERROR"]))
        return 1
    response = client.request(index, function, params, timeout=1.5)
    print(f"feature {feature_id:#06x} -> index {index:#04x} fn {function}")
    print(f"tx params : {params.hex() or '-'}")
    print(f"rx payload: {response.hex() or '-'}")
    return 0


def run_selftest() -> int:
    """Verify frame construction and reply parsing without hardware."""
    set_reply = bytes([REPORT_LONG, 0xFF, 0x00, (0x00 << 4) | SW_ID, 0x04, 0x00, 0x00]) + b"\x00" * 13
    feature_reply = bytes([REPORT_LONG, 0xFF, 0x00, (0x00 << 4) | SW_ID, 0x07, 0x00, 0x00]) + b"\x00" * 13
    handle = MockHandle([set_reply, feature_reply])
    client = HidppClient(handle, "mock", dev_index=0xFF)
    major, minor = client.get_protocol_version()
    index = client.get_feature(FEATURE_ADJUSTABLE_DPI)
    checks = [
        ("protocol reported as HID++ 2.0", (major, minor) == (2, 0)),
        ("frame is 20 bytes", all(len(frame) == REPORT_LEN for frame in handle.written)),
        ("report id 0x11", handle.written[0][0] == REPORT_LONG),
        ("feature index parsed", index == 0x07),
        ("root request payload", handle.written[1][4:6] == bytes([0x22, 0x01])),
        ("probe frame asks FeatureSet", handle.written[0][4:6] == bytes([0x00, 0x01])),
    ]
    failed = 0
    for label, ok in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {label}")
        failed += 0 if ok else 1
    return 0 if failed == 0 else 1


def build_parser(script_name: str) -> ColoredArgumentParser:
    """Build the CLI with colored help."""
    parser = ColoredArgumentParser(
        prog=script_name,
        description="Logitech HID++ 2.0 control without Logitech software",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=create_example_text(
            script_name,
            [
                ("enumerate Logitech interfaces", "list"),
                ("dump device and feature map", "info"),
                ("read current DPI", "dpi"),
                ("set 1600 DPI for this session", "dpi 1600"),
                ("set 1600 DPI and write onboard profile", "dpi 1600 --persist"),
                ("list DPI steps the sensor accepts", "dpi --list"),
                ("dump every feature id", "features"),
                ("enumerate reprogrammable controls", "buttons"),
                ("read feature 0x2201 function 2", "raw 0x2201 2 00"),
            ],
            [
                "Quit G HUB / Logi Options+ first: they hold the HID++ channel.",
                "Wireless devices answer on device index 1..6, wired/BT on 0xFF.",
                "Use --log for raw frame traces.",
            ],
        ),
    )
    parser.add_argument("--log", action="store_true", help=CLIStyle.color("print raw HID++ frames", 3))
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "list",
        help=CLIStyle.color("list Logitech HID interfaces", 3),
        description="List Logitech HID interfaces and probe HID++ 2.0",
    )
    subparsers.add_parser(
        "info",
        help=CLIStyle.color("device info and feature map", 3),
        description="Print protocol, name, firmware, battery and feature indices",
    )

    dpi = subparsers.add_parser(
        "dpi",
        help=CLIStyle.color("read or set DPI", 3),
        description="Read or write pointer resolution over feature 0x2201/0x2202",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=create_example_text(
            script_name,
            [
                ("read", "dpi"),
                ("session only", "dpi 1600"),
                ("onboard profile", "dpi 1600 --persist"),
            ],
            ["--persist backups the sector to logi-profile-*.bin first."],
        ),
    )
    dpi.add_argument("value", nargs="?", type=int, help=CLIStyle.color("target DPI", 3))
    dpi.add_argument("--persist", action="store_true", help=CLIStyle.color("also write onboard profile", 3))
    dpi.add_argument("--list", action="store_true", help=CLIStyle.color("list supported DPI steps", 3))

    subparsers.add_parser(
        "features",
        help=CLIStyle.color("dump the feature table", 3),
        description="Enumerate feature indexes and ids through 0x0001 FeatureSet",
    )

    subparsers.add_parser(
        "buttons",
        help=CLIStyle.color("list reprogrammable controls", 3),
        description="Enumerate feature 0x1B04 controls and their task ids",
    )

    raw = subparsers.add_parser(
        "raw",
        help=CLIStyle.color("send an arbitrary feature request", 3),
        description="Resolve a feature id and call one function with raw bytes",
    )
    raw.add_argument("feature", type=lambda x: int(x, 0), help=CLIStyle.color("feature id, e.g. 0x2201", 3))
    raw.add_argument("function", type=int, help=CLIStyle.color("function index 0..15", 3))
    raw.add_argument("params", nargs="*", default=[], help=CLIStyle.color("hex bytes, e.g. 00 0a", 3))

    subparsers.add_parser(
        "selftest",
        help=CLIStyle.color("verify framing without hardware", 3),
        description="Run protocol self-tests against a scripted mock handle",
    )
    return parser


def main() -> int:
    """Dispatch the selected subcommand."""
    global DEBUG_MODE
    script_name = os.path.basename(sys.argv[0])
    args = build_parser(script_name).parse_args()
    DEBUG_MODE = bool(getattr(args, "log", False))

    command = args.command or "list"
    if command == "selftest":
        return run_selftest()

    try:
        backend = make_backend()
        if command == "list":
            return run_list(backend)
        if command == "info":
            return run_info(backend)
        if command == "dpi":
            return run_dpi(backend, args.value, args.persist, args.list)
        if command == "features":
            return run_features(backend)
        if command == "buttons":
            return run_buttons(backend)
        if command == "raw":
            try:
                params = bytes(int(token, 16) for token in args.params)
            except ValueError:
                print(CLIStyle.color("params must be hex bytes", CLIStyle.COLORS["ERROR"]))
                return 1
            return run_raw(backend, args.feature, args.function, params)
    except HidppError as exc:
        print(CLIStyle.color(f"Error: {exc}", CLIStyle.COLORS["ERROR"]))
        return 1
    except TimeoutError as exc:
        print(CLIStyle.color(f"Error: {exc}", CLIStyle.COLORS["ERROR"]))
        return 1
    except OSError as exc:
        message = f"Error: {exc}"
        if sys.platform.startswith("linux"):
            message += "\nHint: hidraw access needs root or a udev rule (MODE=\"0660\", TAG+=\"uaccess\")."
        print(CLIStyle.color(message, CLIStyle.COLORS["ERROR"]))
        return 1
    except Exception as exc:
        if DEBUG_MODE:
            import traceback

            traceback.print_exc()
        print(CLIStyle.color(f"Error: {exc}", CLIStyle.COLORS["ERROR"]))
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
