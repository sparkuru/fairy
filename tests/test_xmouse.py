import json
from pathlib import Path
import unittest

from fairy.model import ConfigError
from fairy.xmouse import convert, render


class XMouseTests(unittest.TestCase):
    def test_anastasya(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "tests/fixtures/anastasya.xmouse").read_text(encoding="utf-8")
        saved = (root / "configs/genshin/anastasya.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(render(source, "冰神 3AS（60帧）")), json.loads(saved))
        steps = convert(source)
        self.assertEqual(steps.count(["mouse_click", "left"]), 24)
        self.assertEqual(steps.count(["mouse_click", "right"]), 5)
        elapsed = 0
        keys = []
        for action, value in steps:
            if action == "delay":
                elapsed += value
            elif action.startswith("key_"):
                keys.append((elapsed, action, value))
        self.assertEqual(elapsed, 14650)
        self.assertEqual(keys, [
            (0, "key_down", "e"), (320, "key_up", "e"),
            (2025, "key_down", "q"), (2025, "key_up", "q"),
            (7900, "key_down", "e"), (7900, "key_up", "e"),
            (9695, "key_down", "e"), (9695, "key_up", "e"),
        ])

    def test_mouse_hold(self):
        self.assertEqual(convert("{press}{LMB}\n{WAITMS:30}{release}{lmb}"), [
            ["mouse_down", "left"], ["delay", 30], ["mouse_up", "left"],
        ])

    def test_reject_invalid_sequences(self):
        for code in ("", "{PRESS}e", "{RELEASE}q", "{PRESS}ee", "e{BAD}", "{WAITMS:600001}"):
            with self.subTest(code=code), self.assertRaises((ValueError, ConfigError)):
                render(code, "test")
