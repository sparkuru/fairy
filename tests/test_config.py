# -*- coding: utf-8 -*-
"""Config file loading tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fairy.backends.windows.app import SLOT_FIRE, SLOT_NEXT_MACRO, SLOT_NEXT_PROFILE, SLOT_QUIT, _hotkey_mapping
from fairy.config import describe, load_config, parse_config, write_default
from fairy.model import ConfigError

ROOT = Path(__file__).resolve().parent.parent


class ConfigFileTests(unittest.TestCase):
    def test_presets_are_valid(self) -> None:
        for path in sorted((ROOT / "configs").rglob("*.json")):
            with self.subTest(path=path.relative_to(ROOT)):
                config = load_config(path)
                self.assertTrue(config.profiles)

    def test_loads_repeated_step_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "group.json"
            path.write_text(json.dumps({"profiles": [{"macros": [{"steps": [
                ["loop", 3, [["mouse_click", "left"], ["delay", 50]]],
            ]}]}]}), encoding="utf-8")
            group = load_config(path).profiles[0].macros[0].steps[0]
            self.assertEqual((group.action, group.count, len(group.steps)), ("loop", 3, 2))
            self.assertEqual(group.interval_ms, 0)

    def test_missing_file(self) -> None:
        with self.assertRaises(ConfigError):
            load_config(Path("does-not-exist.json"))

    def test_broken_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text("{nope", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(path)

    def test_roundtrip_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.json"
            template_path = ROOT / "configs/template.json"
            write_default(path)
            self.assertEqual(path.read_text(encoding="utf-8"), template_path.read_text(encoding="utf-8"))
            self.assertEqual(load_config(path), load_config(template_path))

    def test_missing_settings_use_template_and_allow_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.json"
            defaults = json.loads((ROOT / "configs/template.json").read_text(encoding="utf-8"))
            defaults.update({
                "switch_button": "x2",
                "fire_button": "x1",
                "auto_window": False,
                "hotkeys": {"next_macro": "F5", "fire": "F6", "next_profile": "F7", "quit": "F11"},
            })
            template_path.write_text(json.dumps(defaults), encoding="utf-8")
            raw = {
                "hotkeys": {"fire": "", "next_profile": "F3"},
                "profiles": [{"name": "custom", "macros": [{"steps": [["delay", 1]]}]}],
            }
            with patch("fairy.template.TEMPLATE_CONFIG_PATH", template_path):
                config = parse_config(json.dumps(raw))
                self.assertEqual((config.switch_button, config.fire_button, config.auto_window), ("x2", "x1", False))
                self.assertEqual(_hotkey_mapping(config), {
                    SLOT_NEXT_MACRO: "F5", SLOT_FIRE: "", SLOT_NEXT_PROFILE: "F3", SLOT_QUIT: "F11",
                })
                self.assertEqual([profile.name for profile in config.profiles], ["custom"])

                defaults["hotkeys"]["quit"] = "F4"
                template_path.write_text(json.dumps(defaults), encoding="utf-8")
                reloaded = parse_config(json.dumps(raw))
                self.assertEqual(_hotkey_mapping(reloaded)[SLOT_QUIT], "F4")
                self.assertEqual(_hotkey_mapping(config)[SLOT_QUIT], "F11")

                raw.update({"switch_button": "x1", "fire_button": "x2", "auto_window": True})
                explicit = parse_config(json.dumps(raw))
                self.assertEqual((explicit.switch_button, explicit.fire_button, explicit.auto_window), ("x1", "x2", True))

    def test_invalid_template_does_not_overwrite_destination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.json"
            destination = Path(tmp) / "existing.json"
            destination.write_text("keep", encoding="utf-8")
            with patch("fairy.template.TEMPLATE_CONFIG_PATH", template_path):
                for content in (None, "{", "[]", '{"hotkeys": {}}'):
                    with self.subTest(content=content):
                        if content is not None:
                            template_path.write_text(content, encoding="utf-8")
                        with self.assertRaises(ConfigError):
                            write_default(destination)
                        self.assertEqual(destination.read_text(encoding="utf-8"), "keep")
                        with self.assertRaises(ConfigError):
                            parse_config('{"profiles": [{"macros": [{"steps": [["delay", 1]]}]}]}')

    def test_describe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.json"
            write_default(path)
            lines = describe(load_config(path))
            self.assertTrue(any(line.startswith("profile") for line in lines))


if __name__ == "__main__":
    unittest.main()
