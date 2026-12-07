# -*- coding: utf-8 -*-
"""Run X11 integration checks only on an explicitly provided test display."""

from __future__ import annotations

import contextlib
import ctypes
import importlib
import io
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from fairy.backends.linux.app import App
from fairy.backends.linux.x11 import InputEvent, X11Connection
from fairy.model import AppConfig

linux_record = importlib.import_module("fairy.backends.linux.record")


@unittest.skipUnless(os.environ.get("FAIRY_X11_TEST_DISPLAY"), "requires an isolated X11 test display")
class X11IntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertEqual(os.environ.get("DISPLAY"), os.environ["FAIRY_X11_TEST_DISPLAY"])

    def test_xtest_events_are_captured_and_filtered_by_source(self) -> None:
        with X11Connection() as listener, X11Connection() as filtered, X11Connection() as injector:
            listener.listen(include_synthetic=True)
            filtered.listen()
            injector.check_xtest()
            injector.send_key("w", True)
            injector.send_key("w", False)
            injector.send_mouse("x1", True)
            injector.send_mouse("x1", False)
            deadline = time.monotonic() + 3
            events = []
            while len(events) < 4 and time.monotonic() < deadline:
                events.extend(listener.poll(0.1))
            self.assertEqual([(event.kind, event.name, event.down) for event in events], [
                ("key", "w", True), ("key", "w", False),
                ("mouse", "x1", True), ("mouse", "x1", False),
            ])
            self.assertEqual(filtered.poll(0.2), [])

    def test_common_keyboard_names_roundtrip(self) -> None:
        with X11Connection() as connection:
            for name in ("a", "7", "f8", "ctrl", "rctrl", "shift", "rshift", "alt", "ralt",
                         "left", "enter", "numpad0", "numpad_enter", "semicolon"):
                with self.subTest(name=name):
                    self.assertEqual(connection.keyname(connection.keycode(name)), name)

    def test_relative_motion_uses_xtest(self) -> None:
        with X11Connection() as connection:
            xlib = connection.xlib
            window_ptr = ctypes.POINTER(ctypes.c_ulong)
            int_ptr = ctypes.POINTER(ctypes.c_int)
            xlib.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, window_ptr, window_ptr,
                                           int_ptr, int_ptr, int_ptr, int_ptr, ctypes.POINTER(ctypes.c_uint)]
            xlib.XQueryPointer.restype = ctypes.c_int

            def position() -> tuple[int, int]:
                root, child = ctypes.c_ulong(), ctypes.c_ulong()
                x, y, window_x, window_y = (ctypes.c_int() for _ in range(4))
                mask = ctypes.c_uint()
                result = xlib.XQueryPointer(connection.display, connection.root, ctypes.byref(root),
                                            ctypes.byref(child), ctypes.byref(x), ctypes.byref(y),
                                            ctypes.byref(window_x), ctypes.byref(window_y), ctypes.byref(mask))
                self.assertTrue(result)
                return x.value, y.value

            connection.check_xtest()
            before = position()
            connection.send_move(12, -8)
            xlib.XSync(connection.display, 0)
            after = position()
            self.assertEqual(after, (before[0] + 12, before[1] - 8))

    def test_closed_active_window_does_not_terminate_process(self) -> None:
        with X11Connection() as connection:
            xlib = connection.xlib
            xlib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                            ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_int]
            xlib.XDeleteProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
            active = xlib.XInternAtom(connection.display, b"_NET_ACTIVE_WINDOW", 0)
            xlib.XInternAtom(connection.display, b"_NET_WM_NAME", 0)
            invalid_window = (ctypes.c_ulong * 1)(0xDEADBEEF)
            xlib.XChangeProperty(connection.display, connection.root, active, 33, 32, 0,
                                 ctypes.cast(invalid_window, ctypes.POINTER(ctypes.c_ubyte)), 1)
            xlib.XSync(connection.display, 0)
            try:
                code = ("from fairy.backends.linux.x11 import X11Connection\n"
                        "with X11Connection() as connection:\n"
                        "    print(connection.foreground_title())\n")
                result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
            finally:
                xlib.XDeleteProperty(connection.display, connection.root, active)
                xlib.XSync(connection.display, 0)

    def test_record_outputs_replayable_steps_on_a_real_x11_connection(self) -> None:
        ready = threading.Event()
        failures: list[BaseException] = []
        output = io.StringIO()

        class TestConnection(X11Connection):
            def listen(self, include_synthetic: bool = False) -> None:
                super().listen(include_synthetic=True)
                ready.set()

        def run() -> None:
            try:
                linux_record.record(output=output)
            except BaseException as exc:
                failures.append(exc)

        with patch.object(linux_record, "X11Connection", TestConnection), \
             contextlib.redirect_stderr(io.StringIO()), X11Connection() as injector:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            self.assertTrue(ready.wait(3), failures)
            injector.send_mouse("left", True)
            time.sleep(0.05)
            injector.send_mouse("left", False)
            injector.send_key("f12", True)
            injector.send_key("f12", False)
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertIn('["mouse_down", "left"],', output.getvalue())
        self.assertIn('["mouse_up", "left"],', output.getvalue())
        self.assertIn('["delay", ', output.getvalue())

    def test_runtime_handles_hotkeys_on_a_real_x11_connection(self) -> None:
        ready = threading.Event()
        failures: list[BaseException] = []

        class TestConnection(X11Connection):
            def listen(self, include_synthetic: bool = False) -> None:
                super().listen(include_synthetic=True)
                ready.set()

        config = AppConfig.from_dict({"profiles": [{"name": "p", "macros": [
            {"name": "first", "steps": [["delay", 1]]},
            {"name": "second", "steps": [["delay", 1]]},
        ]}]})

        def run() -> None:
            try:
                with TestConnection() as connection:
                    self.assertEqual(App(config, connection, dry_run=True).run(), 0)
            except BaseException as exc:
                failures.append(exc)

        output = io.StringIO()
        with contextlib.redirect_stdout(output), X11Connection() as injector:
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            self.assertTrue(ready.wait(3), failures)
            injector.send_key("f8", True)
            injector.send_key("f8", False)
            injector.send_key("f12", True)
            injector.send_key("f12", False)
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertIn("[p] second", output.getvalue())

    def test_runtime_replay_does_not_trigger_its_own_side_button(self) -> None:
        ready = threading.Event()
        failures: list[BaseException] = []

        class TestConnection(X11Connection):
            def listen(self, include_synthetic: bool = False) -> None:
                super().listen()
                ready.set()

        config = AppConfig.from_dict({"profiles": [{"name": "p", "macros": [
            {"name": "side", "steps": [["mouse_down", "x2"], ["delay", 20], ["mouse_up", "x2"]]},
        ]}]})
        with TestConnection() as connection, X11Connection() as observer, \
             contextlib.redirect_stdout(io.StringIO()):
            observer.listen(include_synthetic=True)
            app = App(config, connection)

            def run() -> None:
                try:
                    app.run()
                except BaseException as exc:
                    failures.append(exc)

            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            try:
                self.assertTrue(ready.wait(3), failures)
                app.on_event(InputEvent("mouse", "x2", True, 1))
                deadline = time.monotonic() + 3
                events = []
                while len(events) < 2 and time.monotonic() < deadline:
                    events.extend(observer.poll(0.1))
                events.extend(observer.poll(0.15))
                self.assertEqual([(event.kind, event.name, event.down) for event in events], [
                    ("mouse", "x2", True), ("mouse", "x2", False),
                ])
            finally:
                app._quit = True
                worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(failures, [])

    def test_reads_active_window_title(self) -> None:
        with X11Connection() as connection:
            xlib = connection.xlib
            display, root = connection.display, connection.root
            xlib.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                                ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                                                ctypes.c_ulong, ctypes.c_ulong]
            xlib.XCreateSimpleWindow.restype = ctypes.c_ulong
            xlib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                            ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_int]
            xlib.XDeleteProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
            xlib.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            window = xlib.XCreateSimpleWindow(display, root, 0, 0, 20, 20, 0, 0, 0)
            active = xlib.XInternAtom(display, b"_NET_ACTIVE_WINDOW", 0)
            title_atom = xlib.XInternAtom(display, b"_NET_WM_NAME", 0)
            utf8 = xlib.XInternAtom(display, b"UTF8_STRING", 0)
            value = (ctypes.c_ulong * 1)(window)
            title = "\u6d4b\u8bd5 window".encode("utf-8")
            title_data = (ctypes.c_ubyte * len(title)).from_buffer_copy(title)
            try:
                xlib.XChangeProperty(display, root, active, 33, 32, 0,
                                     ctypes.cast(value, ctypes.POINTER(ctypes.c_ubyte)), 1)
                xlib.XChangeProperty(display, window, title_atom, utf8, 8, 0, title_data, len(title))
                xlib.XSync(display, 0)
                self.assertEqual(connection.foreground_title(), "\u6d4b\u8bd5 window")
            finally:
                xlib.XDeleteProperty(display, root, active)
                xlib.XDestroyWindow(display, window)
                xlib.XSync(display, 0)


if __name__ == "__main__":
    unittest.main()
