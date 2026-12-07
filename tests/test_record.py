# -*- coding: utf-8 -*-
"""Record and replay physical input transitions without installing hooks."""

from __future__ import annotations

import contextlib
import ctypes
import io
import json
import unittest
from unittest.mock import call, patch

from fairy.backends.windows import win32
from fairy.backends.windows.record import InputRecorder, key_name
from fairy.engine import Replayer
from fairy.model import MAX_DELAY_MS, Macro, Step
from fairy.record import StepRecorder


class StepRecorderTests(unittest.TestCase):
    def test_output_contains_replayable_events_and_elapsed_times(self) -> None:
        lines: list[str] = []
        recorder = StepRecorder(lines.append)
        recorder.event("mouse", "left", True, 100)
        recorder.event("key", "w", True, 125)
        recorder.event("key", "w", True, 140)
        recorder.event("mouse", "left", False, 150)
        recorder.event("key", "w", False, 160)
        self.assertEqual(lines, [
            '["mouse_down", "left"],',
            '["delay", 25], ["key_down", "w"],',
            '["delay", 25], ["mouse_up", "left"],',
            '["delay", 10], ["key_up", "w"],',
        ])
        steps = json.loads("[" + "\n".join(lines).rstrip(",") + "]")
        macro = Macro.from_dict({"steps": steps})
        actual: list[tuple] = []
        replayer = Replayer(
            inject=lambda name, down: actual.append(("mouse", name, down)),
            inject_key=lambda name, down: actual.append(("key", name, down)),
            sleep=lambda delay: actual.append(("delay", delay)),
        )
        replayer.run(macro, lambda: False)
        self.assertEqual(actual, [
            ("mouse", "left", True), ("delay", 25), ("key", "w", True),
            ("delay", 25), ("mouse", "left", False), ("delay", 10), ("key", "w", False),
        ])

    def test_wraparound_long_delays_and_held_key_cleanup(self) -> None:
        lines: list[str] = []
        recorder = StepRecorder(lines.append)
        recorder.event("key", "w", False, 0)
        recorder.event("key", "w", True, 0xFFFFFFF0)
        recorder.event("mouse", "x1", True, 0x10)
        recorder.finish(0x10 + MAX_DELAY_MS + 50)
        self.assertEqual(lines, [
            '["key_down", "w"],',
            '["delay", 32], ["mouse_down", "x1"],',
            f'["delay", {MAX_DELAY_MS}], ["delay", 50], ["mouse_up", "x1"],',
            '["key_up", "w"],',
        ])
        steps = json.loads("[" + "\n".join(lines).rstrip(",") + "]")
        for step in steps:
            Step.parse(step)


class WindowsRecorderTests(unittest.TestCase):
    def test_key_names_include_modifiers_and_raw_codes(self) -> None:
        examples = (
            (0x41, 0x1E, 0, "a"), (0x10, 0x36, 0, "rshift"),
            (0x11, 0x1D, win32.LLKHF_EXTENDED, "rctrl"),
            (0x12, 0x38, win32.LLKHF_EXTENDED, "ralt"),
            (0x0D, 0x1C, win32.LLKHF_EXTENDED, "numpad_enter"),
            (0x2D, 0x52, 0, "numpad0"), (0x2D, 0x52, win32.LLKHF_EXTENDED, "insert"),
            (0xBA, 0x27, 0, "semicolon"), (0xFE, 0x7A, 0, "scan_7a"),
            (0xAB, 0, 0, "vk_ab"),
        )
        for vk, scan, flags, expected in examples:
            with self.subTest(expected=expected):
                self.assertEqual(key_name(vk, scan, flags), expected)
                Step.parse(["key_down", expected])

    def test_hooks_capture_physical_input_and_reserve_stop_key(self) -> None:
        recorder = InputRecorder(stop_key="f11", output=io.StringIO())
        mouse = win32.MSLLHOOKSTRUCT()
        keyboard = win32.KBDLLHOOKSTRUCT()
        with patch.object(win32, "user32") as user32:
            user32.CallNextHookEx.return_value = 7
            mouse.time = 100
            self.assertEqual(recorder._mouse_callback(0, win32.WM_LBUTTONDOWN, ctypes.addressof(mouse)), 7)
            mouse.mouseData = 2 << 16
            mouse.time = 110
            recorder._mouse_callback(0, win32.WM_XBUTTONDOWN, ctypes.addressof(mouse))
            mouse.flags = win32.LLMHF_INJECTED
            recorder._mouse_callback(0, win32.WM_RBUTTONDOWN, ctypes.addressof(mouse))
            keyboard.vkCode, keyboard.scanCode, keyboard.time = 0x7B, 0x58, 120
            recorder._keyboard_callback(0, win32.WM_KEYDOWN, ctypes.addressof(keyboard))
            keyboard.flags = win32.LLKHF_INJECTED
            recorder._keyboard_callback(0, win32.WM_KEYUP, ctypes.addressof(keyboard))
            keyboard.flags = 0
            keyboard.vkCode, keyboard.time = 0x7A, 130
            self.assertEqual(recorder._keyboard_callback(0, win32.WM_KEYDOWN, ctypes.addressof(keyboard)), 1)
            self.assertFalse(recorder._done.is_set())
            self.assertEqual(recorder._keyboard_callback(0, win32.WM_KEYUP, ctypes.addressof(keyboard)), 1)
        self.assertTrue(recorder._done.is_set())
        self.assertEqual(recorder._end_time, 130)
        self.assertEqual(recorder._events.get_nowait(), ("mouse", "left", True, 100))
        self.assertEqual(recorder._events.get_nowait(), ("mouse", "x2", True, 110))
        self.assertEqual(recorder._events.get_nowait(), ("key", "f12", True, 120))
        self.assertTrue(recorder._events.empty())

    def test_key_release_keeps_the_original_name_if_virtual_key_changes(self) -> None:
        recorder = InputRecorder(output=io.StringIO())
        keyboard = win32.KBDLLHOOKSTRUCT()
        with patch.object(win32, "user32") as user32:
            user32.CallNextHookEx.return_value = 0
            keyboard.vkCode, keyboard.scanCode, keyboard.time = 0x60, 0x52, 100
            recorder._keyboard_callback(0, win32.WM_KEYDOWN, ctypes.addressof(keyboard))
            keyboard.vkCode, keyboard.time = 0x2D, 150
            recorder._keyboard_callback(0, win32.WM_KEYUP, ctypes.addressof(keyboard))
        self.assertEqual(recorder._events.get_nowait(), ("key", "numpad0", True, 100))
        self.assertEqual(recorder._events.get_nowait(), ("key", "numpad0", False, 150))

    def test_recording_loop_outputs_steps_and_uninstalls_both_hooks(self) -> None:
        output = io.StringIO()
        recorder = InputRecorder(output=output)
        mouse = win32.MSLLHOOKSTRUCT()
        keyboard = win32.KBDLLHOOKSTRUCT()

        def peek(*args: object) -> int:
            mouse.time = 100
            recorder._mouse_callback(0, win32.WM_LBUTTONDOWN, ctypes.addressof(mouse))
            mouse.time = 150
            recorder._mouse_callback(0, win32.WM_LBUTTONUP, ctypes.addressof(mouse))
            keyboard.vkCode, keyboard.scanCode, keyboard.time = 0x7B, 0x58, 170
            recorder._keyboard_callback(0, win32.WM_KEYDOWN, ctypes.addressof(keyboard))
            recorder._keyboard_callback(0, win32.WM_KEYUP, ctypes.addressof(keyboard))
            return 0

        with patch.object(win32, "install_hook", side_effect=[101, 102]) as install, \
             patch.object(win32, "remove_hook") as remove, \
             patch.object(win32, "user32") as user32, \
             contextlib.redirect_stderr(io.StringIO()):
            user32.PeekMessageW.side_effect = peek
            user32.CallNextHookEx.return_value = 0
            self.assertEqual(recorder.run(), 0)
        self.assertEqual(output.getvalue(), '["mouse_down", "left"],\n["delay", 50], ["mouse_up", "left"],\n')
        self.assertEqual([item.args[1] for item in install.call_args_list], [win32.WH_MOUSE_LL, win32.WH_KEYBOARD_LL])
        self.assertEqual(remove.call_args_list, [call(102), call(101)])

    def test_failed_keyboard_hook_releases_mouse_hook(self) -> None:
        recorder = InputRecorder(output=io.StringIO())
        with patch.object(win32, "install_hook", side_effect=[101, OSError("hook failed")]), \
             patch.object(win32, "remove_hook") as remove:
            with self.assertRaisesRegex(OSError, "hook failed"):
                recorder.run()
        self.assertEqual(remove.call_args_list, [call(None), call(101)])

    def test_interrupt_releases_held_inputs_and_uninstalls_hooks(self) -> None:
        output = io.StringIO()
        recorder = InputRecorder(output=output)
        mouse = win32.MSLLHOOKSTRUCT()

        def peek(*args: object) -> int:
            mouse.time = 100
            recorder._mouse_callback(0, win32.WM_LBUTTONDOWN, ctypes.addressof(mouse))
            raise KeyboardInterrupt

        with patch.object(win32, "install_hook", side_effect=[101, 102]), \
             patch.object(win32, "remove_hook") as remove, \
             patch.object(win32, "user32") as user32, \
             patch.object(win32, "kernel32") as kernel32, \
             contextlib.redirect_stderr(io.StringIO()):
            user32.PeekMessageW.side_effect = peek
            user32.CallNextHookEx.return_value = 0
            kernel32.GetTickCount.return_value = 200
            self.assertEqual(recorder.run(), 0)
        self.assertEqual(output.getvalue(), '["mouse_down", "left"],\n["delay", 100], ["mouse_up", "left"],\n')
        self.assertEqual(remove.call_args_list, [call(102), call(101)])


if __name__ == "__main__":
    unittest.main()
