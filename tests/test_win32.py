# -*- coding: utf-8 -*-
"""Check native keyboard payloads without injecting input."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fairy.backends.windows import win32


class KeyboardInputTests(unittest.TestCase):
    def test_key_transitions_use_scan_codes(self) -> None:
        scans = {0x10: 0x2A, 0x53: 0x1F, 0x57: 0x11}
        with patch.object(win32, "require_windows"), patch.object(win32, "user32") as user32:
            with patch.object(win32, "_send") as send:
                user32.MapVirtualKeyW.side_effect = lambda vk, mode: scans[vk]
                for name in ("shift", "s", "w"):
                    win32.send_key(name, True)
                    win32.send_key(name, False)
        payloads = [record.args[0] for record in send.call_args_list]
        self.assertEqual(len(payloads), 6)
        for index, scan in enumerate((0x2A, 0x1F, 0x11)):
            down, up = payloads[index * 2:index * 2 + 2]
            self.assertEqual((down.type, down.ki.wVk, down.ki.wScan), (win32.INPUT_KEYBOARD, 0, scan))
            self.assertEqual(down.ki.dwFlags, win32.KEYEVENTF_SCANCODE)
            self.assertEqual((up.type, up.ki.wVk, up.ki.wScan), (win32.INPUT_KEYBOARD, 0, scan))
            self.assertEqual(up.ki.dwFlags, win32.KEYEVENTF_SCANCODE | win32.KEYEVENTF_KEYUP)

    def test_rejects_unknown_keys_and_missing_scan_codes(self) -> None:
        with patch.object(win32, "require_windows"), patch.object(win32, "user32") as user32:
            with patch.object(win32, "_send") as send:
                with self.assertRaises(ValueError):
                    win32.send_key("left", True)
                user32.MapVirtualKeyW.return_value = 0
                with self.assertRaises(ValueError):
                    win32.send_key("s", True)
                send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
