# -*- coding: utf-8 -*-
"""Config model unit tests."""

from __future__ import annotations

import unittest

from fairy.model import MAX_LOOP_DEPTH, AppConfig, ConfigError, Macro, Profile, Step


class StepTests(unittest.TestCase):
    def test_delay(self) -> None:
        step = Step.parse(["delay", 25])
        self.assertEqual(step.action, "delay")
        self.assertEqual(step.delay_ms, 25)

    def test_button(self) -> None:
        for action in ("mouse_down", "mouse_up", "mouse_click"):
            with self.subTest(action=action):
                step = Step.parse([action.upper(), "X1"])
                self.assertEqual((step.action, step.button), (action, "x1"))

    def test_rejects_old_mouse_action_names(self) -> None:
        for action in ("down", "up", "click"):
            with self.subTest(action=action), self.assertRaisesRegex(ConfigError, "unknown step action"):
                Step.parse([action, "left"])
            with self.subTest(nested_action=action), self.assertRaisesRegex(ConfigError, "unknown step action"):
                Step.parse(["loop", 2, [[action, "left"]]])

    def test_keyboard_keys(self) -> None:
        for name, expected in (("SHIFT", "shift"), ("S", "s"), ("w", "w"), ("9", "9"), ("SPACE", "space"),
                               ("CTRL", "ctrl"), ("LEFT", "left"), ("F12", "f12"),
                               ("SCAN_E01C", "scan_e01c"), ("VK_AB", "vk_ab"), ("XKEY_135", "xkey_135")):
            with self.subTest(name=name):
                step = Step.parse(["key_down", name])
                self.assertEqual((step.action, step.key), ("key_down", expected))
                self.assertEqual(Step.parse(["key_up", name]).key, expected)

    def test_rejects_invalid_keyboard_steps(self) -> None:
        for raw in (["key_down"], ["key_up", "unknown"], ["key_down", "scan_00"],
                    ["key_down", "vk_ff"], ["key_down", "scan_e0011"], ["key_down", "xkey_7"],
                    ["key_down", "xkey_256"], ["mouse_down", "w"]):
            with self.subTest(raw=raw), self.assertRaises(ConfigError):
                Step.parse(raw)

    def test_loop_parses_nested_steps(self) -> None:
        step = Step.parse(["loop", 3, [["mouse_click", "left"], ["loop", 2, [["delay", 10]]]]])
        self.assertEqual((step.action, step.count), ("loop", 3))
        self.assertEqual(step.interval_ms, 0)
        self.assertEqual(step.steps[0], Step.parse(["mouse_click", "left"]))
        self.assertEqual(step.steps[1].count, 2)
        self.assertEqual(step.steps[1].steps, (Step.parse(["delay", 10]),))

    def test_loop_parses_optional_interval(self) -> None:
        step = Step.parse(["loop", 3, 75, [["mouse_click", "left"]]])
        self.assertEqual((step.count, step.interval_ms), (3, 75))

    def test_rejects_invalid_loop_steps(self) -> None:
        for raw in (["loop"], ["loop", 3], ["loop", 0, [["delay", 1]]],
                    ["loop", True, [["delay", 1]]], ["loop", 2.5, [["delay", 1]]],
                    ["loop", 2, []], ["loop", 2, "invalid"],
                    ["loop", 2, [["wait", 1]]], ["loop", 2, -1, [["delay", 1]]],
                    ["loop", 2, 600001, [["delay", 1]]], ["loop", 2, "bad", [["delay", 1]]]):
            with self.subTest(raw=raw), self.assertRaises(ConfigError):
                Step.parse(raw)

    def test_rejects_excessive_loop_nesting(self) -> None:
        raw = ["delay", 1]
        for _ in range(MAX_LOOP_DEPTH + 1):
            raw = ["loop", 1, [raw]]
        with self.assertRaises(ConfigError):
            Step.parse(raw)

    def test_rejects_unknown_action(self) -> None:
        with self.assertRaises(ConfigError):
            Step.parse(["wait", 10])

    def test_rejects_unknown_button(self) -> None:
        with self.assertRaises(ConfigError):
            Step.parse(["mouse_down", "wheel"])

    def test_rejects_bad_delay(self) -> None:
        for value in ("abc", -1, 10**7, 10**1000):
            with self.assertRaises(ConfigError):
                Step.parse(["delay", value])


class MacroTests(unittest.TestCase):
    def test_parse(self) -> None:
        macro = Macro.from_dict({"name": "m", "loop": True, "steps": [["mouse_click", "left"]]})
        self.assertEqual(macro.name, "m")
        self.assertTrue(macro.loop)
        self.assertEqual(len(macro.steps), 1)

    def test_empty_steps_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            Macro.from_dict({"name": "m", "steps": []})


class AppConfigTests(unittest.TestCase):
    def base(self) -> dict:
        return {
            "switch_button": "x1",
            "fire_button": "x2",
            "profiles": [
                {"name": "p", "macros": [{"name": "m", "steps": [["mouse_click", "left"]]}]}
            ],
        }

    def test_ok(self) -> None:
        config = AppConfig.from_dict(self.base())
        self.assertEqual(len(config.profiles), 1)
        self.assertEqual(config.profiles[0].macros[0].name, "m")

    def test_same_button_rejected(self) -> None:
        raw = self.base()
        raw["fire_button"] = "x1"
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(raw)

    def test_unknown_hotkey_slot(self) -> None:
        raw = self.base()
        raw["hotkeys"] = {"macro": "F7"}
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(raw)

    def test_no_profiles(self) -> None:
        raw = self.base()
        raw["profiles"] = []
        with self.assertRaises(ConfigError):
            AppConfig.from_dict(raw)

    def test_profile_without_macros(self) -> None:
        with self.assertRaises(ConfigError):
            Profile.from_dict({"name": "p", "macros": []})


if __name__ == "__main__":
    unittest.main()
