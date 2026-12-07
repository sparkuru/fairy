# -*- coding: utf-8 -*-
"""Exercise Linux input capture, playback and runtime without hardware."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fairy.backends.linux.app import App
from fairy.backends.linux.x11 import (
    XI_RAW_BUTTON_PRESS,
    XI_RAW_KEY_PRESS,
    XI_RAW_KEY_RELEASE,
    InputEvent,
    X11Connection,
    XIRawEvent,
)
from fairy.model import AppConfig, Step

linux_record = importlib.import_module("fairy.backends.linux.record")


def example_config() -> dict:
    return {
        "auto_window": False,
        "profiles": [{"name": "desktop", "macros": [
            {"name": "click", "steps": [["mouse_click", "left"]]},
            {"name": "hold", "hold": True, "steps": [["delay", 20]]},
        ]}],
    }


class FakeConnection:
    def __init__(self, batches: list[list[InputEvent]] | None = None) -> None:
        self.batches = list(batches or [])
        self.listen = Mock()
        self.check_xtest = Mock()
        self.send_mouse = Mock()
        self.send_key = Mock()
        self.send_move = Mock()
        self.foreground_title = Mock(return_value="")
        self.closed = False

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(self, *args: object) -> None:
        self.closed = True

    def keycode(self, name: str) -> int:
        if name == "invalid":
            raise ValueError("invalid hotkey")
        return 42

    def poll(self, timeout: float) -> list[InputEvent]:
        return self.batches.pop(0)


class LinuxRecordingTests(unittest.TestCase):
    def test_record_prints_mouse_keyboard_and_elapsed_time(self) -> None:
        connection = FakeConnection([[
            InputEvent("mouse", "left", True, 100),
            InputEvent("mouse", "left", False, 150),
            InputEvent("key", "w", True, 175),
            InputEvent("key", "w", True, 190, repeat=True),
            InputEvent("key", "f12", True, 200),
        ]])
        output = io.StringIO()
        with patch.object(linux_record, "X11Connection", return_value=connection), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(linux_record.record(output=output), 0)
        self.assertEqual(output.getvalue(),
                         '["mouse_down", "left"],\n["delay", 50], ["mouse_up", "left"],\n'
                         '["delay", 25], ["key_down", "w"],\n["delay", 25], ["key_up", "w"],\n')
        self.assertTrue(connection.closed)
        connection.listen.assert_called_once_with()

    def test_selected_stop_key_does_not_record_itself(self) -> None:
        connection = FakeConnection([[InputEvent("key", "f12", True, 1), InputEvent("key", "f12", False, 5),
                                      InputEvent("key", "f11", True, 7)]])
        output = io.StringIO()
        with patch.object(linux_record, "X11Connection", return_value=connection), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(linux_record.record(stop_key="F11", output=output), 0)
        self.assertEqual(output.getvalue(), '["key_down", "f12"],\n["delay", 4], ["key_up", "f12"],\n')

    def test_interrupt_closes_held_inputs_after_the_elapsed_time(self) -> None:
        connection = FakeConnection([[InputEvent("mouse", "left", True, 100)]])
        connection.poll = Mock(side_effect=[connection.batches[0], KeyboardInterrupt])
        output = io.StringIO()
        with patch.object(linux_record, "X11Connection", return_value=connection), \
             patch.object(linux_record.time, "monotonic", side_effect=[1.0, 1.05]), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(linux_record.record(output=output), 0)
        self.assertEqual(output.getvalue(), '["mouse_down", "left"],\n["delay", 50], ["mouse_up", "left"],\n')


class X11EventTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = object.__new__(X11Connection)
        self.connection.masters = {2, 3}
        self.connection.synthetic = {4, 5}
        self.connection.include_synthetic = False
        self.connection._pressed = {}
        self.connection.keyname = Mock(return_value="w")

    def raw(self, event_type: int, device: int, source: int, detail: int, timestamp: int) -> XIRawEvent:
        event = XIRawEvent()
        event.evtype, event.deviceid, event.sourceid = event_type, device, source
        event.detail, event.time = detail, timestamp
        return event

    def test_filters_synthetic_and_slave_duplicates(self) -> None:
        synthetic = self.raw(XI_RAW_KEY_PRESS, 3, 5, 25, 100)
        duplicate = self.raw(XI_RAW_KEY_PRESS, 7, 7, 25, 100)
        physical = self.raw(XI_RAW_KEY_PRESS, 3, 7, 25, 100)
        self.assertIsNone(self.connection._convert_event(synthetic))
        self.assertIsNone(self.connection._convert_event(duplicate))
        self.assertEqual(self.connection._convert_event(physical), InputEvent("key", "w", True, 100))

    def test_fails_closed_when_device_origin_is_unknown(self) -> None:
        raw = self.raw(XI_RAW_BUTTON_PRESS, 2, 0, 8, 100)
        with self.assertRaisesRegex(RuntimeError, "identify the input device"):
            self.connection._convert_event(raw)

    def test_retains_key_name_across_layout_changes(self) -> None:
        down = self.raw(XI_RAW_KEY_PRESS, 3, 7, 25, 100)
        up = self.raw(XI_RAW_KEY_RELEASE, 3, 7, 25, 150)
        self.connection.keyname.side_effect = ["w", "z"]
        self.assertEqual(self.connection._convert_event(down).name, "w")
        self.assertEqual(self.connection._convert_event(up).name, "w")
        self.connection.keyname.assert_called_once_with(25)

    def test_x11_raw_keycodes_validate(self) -> None:
        self.assertEqual(Step.parse(["key_down", "xkey_135"]).key, "xkey_135")

    def test_windows_raw_keys_explain_the_platform_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "Windows-specific"):
            self.connection.keycode("scan_e01c")

    def test_wayland_reports_the_unsupported_session_before_connecting(self) -> None:
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}), \
             patch("fairy.backends.linux.x11.libraries") as libraries:
            with self.assertRaisesRegex(RuntimeError, "Wayland"):
                X11Connection()
        libraries.assert_not_called()


class LinuxAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = FakeConnection()
        self.app = App(AppConfig.from_dict(example_config()), self.connection, dry_run=True)
        self.app.runner = Mock()
        self.app.runner.wait.return_value = True
        self.app.hold = Mock()
        self.app.hold.start.return_value = True

    def test_side_button_selection_and_hold_release(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.app.on_event(InputEvent("mouse", "x1", True, 1))
            self.assertEqual(self.app.macro.name, "hold")
            self.app.on_event(InputEvent("mouse", "x2", True, 2))
            self.app.on_event(InputEvent("mouse", "x2", False, 3))
        self.app.hold.start.assert_called_once_with(self.app.macro)
        self.assertGreaterEqual(self.app.hold.stop.call_count, 2)

    def test_hotkey_repeat_is_not_retriggered(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.app.on_event(InputEvent("key", "f8", True, 1))
            self.app.on_event(InputEvent("key", "f8", True, 2, repeat=True))
            self.assertEqual(self.app.macro.name, "hold")
            self.app.on_event(InputEvent("key", "f8", False, 3))
            self.app.on_event(InputEvent("key", "f8", True, 4))
        self.assertEqual(self.app.macro.name, "click")

    def test_reload_keeps_selection_and_rejects_invalid_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            self.app.config_path = path
            self.app.macro_index = 1
            updated = example_config()
            updated["profiles"][0]["macros"].reverse()
            path.write_text(json.dumps(updated), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.app._poll_config()
                self.assertEqual(self.app.macro.name, "hold")
                self.assertEqual(self.app.macro_index, 0)
                previous = self.app.config
                path.write_text("{", encoding="utf-8")
                self.app._poll_config()
            self.assertIs(self.app.config, previous)

    def test_run_exits_on_quit_hotkey_and_stops_worker(self) -> None:
        self.connection.batches = [[InputEvent("key", "f12", True, 1)]]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.app.run(), 0)
        self.connection.listen.assert_called_once_with()
        self.app.runner.start.assert_called_once()
        self.app.runner.shutdown.assert_called_once()

    def test_window_title_selects_the_matching_profile(self) -> None:
        raw = example_config()
        raw["auto_window"] = True
        raw["profiles"].append({"name": "game", "window": "game title",
                                "macros": [{"name": "game macro", "steps": [["delay", 1]]}]})
        self.app.config = AppConfig.from_dict(raw)
        self.connection.foreground_title.return_value = "My Game Title - Session"
        with contextlib.redirect_stdout(io.StringIO()):
            self.app._poll_foreground()
        self.assertEqual(self.app.profile.name, "game")


if __name__ == "__main__":
    unittest.main()
