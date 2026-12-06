# -*- coding: utf-8 -*-
"""Config file loading tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fairy.config import DEFAULT_CONFIG, describe, load_config, write_default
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

    def test_roundtrip_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "default.json"
            write_default(path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), DEFAULT_CONFIG)
            config = load_config(path)
            self.assertEqual(config.switch_button, "x1")

    def test_describe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "default.json"
            write_default(path)
            lines = describe(load_config(path))
            self.assertTrue(any(line.startswith("profile") for line in lines))


if __name__ == "__main__":
    unittest.main()
