# -*- coding: utf-8 -*-
"""Configuration reload tests without installing hooks or injecting input."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fairy.backends.windows.app import App, SLOT_FIRE, _hotkey_mapping
from fairy.config import load_config
from fairy.engine import MacroRunner, Replayer
from fairy.hold import HoldController


def example_config(delay: int = 10) -> dict:
    return {
        "auto_window": False,
        "profiles": [{"name": "primary", "macros": [
            {"name": "first", "steps": [["delay", delay]]},
            {"name": "second", "steps": [["delay", 20]]},
        ]}],
    }


class FakeRegistry:
    blocked: set[str] = set()

    def __init__(self, mapping: dict[int, str]) -> None:
        self.mapping = mapping
        self._registered: set[int] = set()

    @property
    def registered_slots(self) -> set[int]:
        return set(self._registered)

    def register_all(self) -> list[int]:
        self._registered = {slot for slot, name in self.mapping.items() if name and name not in self.blocked}
        return sorted(self._registered)

    def unregister_all(self) -> None:
        self._registered.clear()


class ConfigReloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.path = Path(self.workspace.name) / "config.json"
        self.original = example_config()
        self.write_config(self.original)
        self.app = App(load_config(self.path), dry_run=True, config_path=self.path)
        self.addCleanup(self.app.shutdown)
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.poll(0.0)

    def write_config(self, raw: dict) -> None:
        self.path.write_text(json.dumps(raw), encoding="utf-8")

    def poll(self, now: float) -> None:
        with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            self.app._poll_config(now)

    def test_reloads_and_preserves_selected_names_after_reordering(self) -> None:
        self.app.macro_index = 1
        updated = {
            "switch_button": "x2", "fire_button": "x1", "auto_window": False,
            "profiles": [
                {"name": "other", "macros": [{"name": "other", "steps": [["delay", 1]]}]},
                {"name": "primary", "macros": [
                    {"name": "second", "steps": [["delay", 45]]},
                    {"name": "first", "steps": [["delay", 10]]},
                ]},
            ],
        }
        self.write_config(updated)
        self.poll(1.0)
        self.assertEqual((self.app.profile_index, self.app.macro_index), (1, 0))
        self.assertEqual((self.app.profile.name, self.app.macro.name), ("primary", "second"))
        self.assertEqual(self.app.macro.steps[0].delay_ms, 45)
        self.assertEqual((self.app.config.switch_button, self.app.config.fire_button), ("x2", "x1"))

    def test_invalid_and_missing_files_keep_the_last_valid_config(self) -> None:
        previous = self.app.config
        self.path.write_text("{", encoding="utf-8")
        self.poll(1.0)
        self.poll(1.5)
        self.assertIs(self.app.config, previous)
        self.assertEqual(self.stderr.getvalue().count("config reload failed"), 1)
        self.path.write_text('{"profiles": null}', encoding="utf-8")
        self.poll(2.0)
        self.assertIs(self.app.config, previous)
        self.path.write_text('{"profiles":[{"macros":[{"steps":[["move", Infinity, 0]]}]}]}', encoding="utf-8")
        self.poll(2.5)
        self.assertIs(self.app.config, previous)
        self.path.write_bytes(b"\xff")
        self.poll(3.0)
        self.assertIs(self.app.config, previous)
        self.path.unlink()
        self.poll(4.0)
        self.assertIs(self.app.config, previous)
        self.write_config(example_config(30))
        self.poll(5.0)
        self.assertEqual(self.app.macro.steps[0].delay_ms, 30)

    def test_atomic_replace_with_same_timestamp_and_size_is_detected(self) -> None:
        previous_stat = self.path.stat()
        replacement = self.path.with_suffix(".new")
        replacement.write_text(json.dumps(example_config(11)), encoding="utf-8")
        self.assertEqual(replacement.stat().st_size, previous_stat.st_size)
        os.utime(replacement, ns=(previous_stat.st_atime_ns, previous_stat.st_mtime_ns))
        replacement.replace(self.path)
        self.poll(1.0)
        self.assertEqual(self.app.macro.steps[0].delay_ms, 11)

    def test_missing_file_can_recover_without_a_content_change(self) -> None:
        previous = self.app.config
        self.path.unlink()
        self.poll(1.0)
        self.assertIsNotNone(self.app._reload_error)
        self.write_config(self.original)
        self.poll(2.0)
        self.assertIs(self.app.config, previous)
        self.assertIsNone(self.app._reload_error)

    def test_reformatting_the_same_config_does_not_restart_it(self) -> None:
        previous = self.app.config
        self.path.write_text(json.dumps(self.original, indent=2), encoding="utf-8")
        self.poll(1.0)
        self.assertIs(self.app.config, previous)
        self.assertNotIn("reloaded config", self.stdout.getvalue())

    def test_reload_stops_active_macro_and_releases_held_key(self) -> None:
        active = {"auto_window": False, "profiles": [{"name": "p", "macros": [{
            "name": "m", "steps": [["loop", 10, 0, [
                ["key_down", "w"], ["delay", 5000], ["key_up", "w"],
            ]]],
        }]}]}
        self.write_config(active)
        self.poll(1.0)
        events: list[tuple[str, bool]] = []
        pressed = threading.Event()

        def inject_key(key: str, down: bool) -> None:
            events.append((key, down))
            if down:
                pressed.set()

        self.app.runner = MacroRunner(Replayer(inject_key=inject_key))
        self.app.hold = HoldController(self.app.runner)
        self.app.runner.start()
        self.assertTrue(self.app.runner.submit(self.app.macro))
        self.assertTrue(pressed.wait(1.0))
        self.path.write_text("{", encoding="utf-8")
        self.poll(1.5)
        self.assertTrue(self.app.runner.busy)
        self.assertEqual(events, [("w", True)])
        changed = {"auto_window": False, "profiles": [{"name": "p", "macros": [{
            "name": "m", "steps": [["key_down", "s"], ["key_up", "s"]],
        }]}]}
        self.write_config(changed)
        self.poll(2.0)
        self.assertEqual(events, [("w", True), ("w", False)])
        self.assertFalse(self.app.runner.busy)
        self.assertEqual(self.app.macro.steps[0].key, "s")

    def test_reload_stops_hold_macro_and_resets_hold_state(self) -> None:
        active = {"auto_window": False, "profiles": [{"name": "p", "macros": [{
            "name": "m", "hold": True,
            "steps": [["key_down", "w"], ["delay", 5000], ["key_up", "w"]],
        }]}]}
        self.write_config(active)
        self.poll(1.0)
        events: list[tuple[str, bool]] = []
        pressed = threading.Event()

        def inject_key(key: str, down: bool) -> None:
            events.append((key, down))
            if down:
                pressed.set()

        self.app.runner = MacroRunner(Replayer(inject_key=inject_key))
        self.app.hold = HoldController(self.app.runner)
        self.app.runner.start()
        self.assertTrue(self.app.hold.start(self.app.macro))
        self.assertTrue(pressed.wait(1.0))
        self.write_config(example_config(30))
        self.poll(2.0)
        self.assertEqual(events, [("w", True), ("w", False)])
        self.assertFalse(self.app.hold.active)
        self.assertFalse(self.app.runner.busy)

    def test_updated_loop_parameters_are_used_on_the_next_trigger(self) -> None:
        raw = {"auto_window": False, "profiles": [{"name": "p", "macros": [{
            "name": "m", "steps": [["loop", 2, 0, [["mouse_click", "left"]]]],
        }]}]}
        self.write_config(raw)
        self.poll(1.0)
        events: list[tuple[str, bool]] = []
        self.app.runner = MacroRunner(Replayer(inject=lambda button, down: events.append((button, down))))
        self.app.hold = HoldController(self.app.runner)
        self.app.runner.start()
        raw["profiles"][0]["macros"][0]["steps"][0][1:3] = [3, 25]
        self.write_config(raw)
        self.poll(2.0)
        self.app.on_hotkey(SLOT_FIRE)
        self.assertTrue(self.app.runner.wait(1.0))
        self.assertEqual(events, [("left", True), ("left", False)] * 3)

    def test_hotkey_conflict_rolls_back_then_retries(self) -> None:
        FakeRegistry.blocked = {"F7"}
        self.addCleanup(FakeRegistry.blocked.clear)
        with patch("fairy.backends.windows.app.HotkeyRegistry", FakeRegistry):
            self.app.registry = FakeRegistry(_hotkey_mapping(self.app.config))
            old_slots = set(self.app.registry.register_all())
            self.app._registry_started = True
            updated = example_config(30)
            updated["hotkeys"] = {"fire": "F7"}
            self.write_config(updated)
            self.poll(1.0)
            self.assertEqual(self.app.macro.steps[0].delay_ms, 10)
            self.assertEqual(self.app.registry.registered_slots, old_slots)
            self.assertIn("hotkeys could not be registered", self.stderr.getvalue())
            FakeRegistry.blocked.clear()
            self.poll(2.0)
            self.assertEqual(self.app.macro.steps[0].delay_ms, 10)
            self.poll(3.1)
            self.assertEqual(self.app.macro.steps[0].delay_ms, 30)
            self.assertEqual(self.app.config.hotkeys["fire"], "F7")

    def test_foreground_rules_use_the_reloaded_profiles(self) -> None:
        updated = {
            "auto_window": True,
            "profiles": [
                {"name": "desktop", "macros": [{"name": "m", "steps": [["delay", 1]]}]},
                {"name": "game", "window": "Genshin", "macros": [{"name": "g", "steps": [["delay", 1]]}]},
            ],
        }
        self.write_config(updated)
        self.poll(1.0)
        with patch("fairy.backends.windows.app.foreground_title", return_value="Genshin Impact"), \
             contextlib.redirect_stdout(self.stdout):
            self.app._poll_foreground()
        self.assertEqual(self.app.profile.name, "game")
        updated["auto_window"] = False
        self.write_config(updated)
        self.poll(2.0)
        self.app.profile_index = 0
        with patch("fairy.backends.windows.app.foreground_title", return_value="Genshin Impact"):
            self.app._poll_foreground()
        self.assertEqual(self.app.profile.name, "desktop")

    def test_run_polls_the_config_without_a_restart(self) -> None:
        changed = example_config(40)
        calls = 0
        clock = 0.0

        def monotonic() -> float:
            nonlocal clock
            clock += 0.6
            return clock

        def peek(*args: object) -> int:
            nonlocal calls
            calls += 1
            if calls == 1:
                self.write_config(changed)
            elif self.app.macro.steps[0].delay_ms == 40 or calls >= 5:
                self.app._quit = True
            return 0

        self.app.hook = Mock()
        self.app.registry = Mock()
        self.app.registry.register_all.return_value = []
        with patch("fairy.backends.windows.app.user32") as user32, \
             patch("fairy.backends.windows.app.begin_timer_precision", return_value=False), \
             patch("fairy.backends.windows.app.time.monotonic", side_effect=monotonic), \
             patch("fairy.backends.windows.app.time.sleep"), \
             contextlib.redirect_stdout(self.stdout):
            user32.PeekMessageW.side_effect = peek
            self.assertEqual(self.app.run(), 0)
        self.assertGreaterEqual(calls, 2)
        self.assertEqual(self.app.macro.steps[0].delay_ms, 40)


if __name__ == "__main__":
    unittest.main()
