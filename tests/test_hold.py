# -*- coding: utf-8 -*-
"""Hold-to-run macro tests: parsing, relative moves and cancellation.

These tests simulate the input events (press, release, switch, shutdown) with
a recorded injector. They prove the state machine stops emitting moves; they
are not a game or device validation.
"""

from __future__ import annotations

import contextlib
import io
import threading
import time
import unittest
from unittest.mock import patch

from fairy.backends.windows.app import App
from fairy.engine import MacroRunner, Replayer
from fairy.hold import HoldController
from fairy.model import AppConfig, ConfigError, Macro, Step

HOLD_STEPS = [["move", -10, 0], ["delay", 5]]


class Recorder:
    def __init__(self) -> None:
        self.moves: list[tuple[int, int]] = []
        self.events: list[tuple] = []

    def move(self, dx: int, dy: int) -> None:
        self.moves.append((dx, dy))
        self.events.append(("move", dx, dy))

    def sleep(self, milliseconds: float) -> None:
        time.sleep(max(milliseconds, 0) / 1000.0)


def hold_macro(name: str = "sweep") -> Macro:
    return Macro.from_dict({"name": name, "hold": True, "steps": HOLD_STEPS})


def wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class MoveStepTests(unittest.TestCase):
    def test_parse(self) -> None:
        step = Step.parse(["move", -12, 0])
        self.assertEqual((step.action, step.dx, step.dy), ("move", -12, 0))

    def test_rejects_missing_delta(self) -> None:
        with self.assertRaises(ConfigError):
            Step.parse(["move", 1])

    def test_rejects_non_integer(self) -> None:
        with self.assertRaises(ConfigError):
            Step.parse(["move", "a", 0])

    def test_rejects_out_of_range(self) -> None:
        with self.assertRaises(ConfigError):
            Step.parse(["move", 1, 20_000])

    def test_hold_implies_loop(self) -> None:
        macro = hold_macro()
        self.assertTrue(macro.hold)
        self.assertTrue(macro.loop)

    def test_plain_macro_is_not_hold(self) -> None:
        macro = Macro.from_dict({"name": "m", "steps": [["mouse_click", "left"]]})
        self.assertFalse(macro.hold)
        self.assertFalse(macro.loop)


class ReplayerMoveTests(unittest.TestCase):
    def test_move_emits_once(self) -> None:
        recorder = Recorder()
        macro = Macro(name="m", steps=[
            Step(action="move", dx=-10, dy=0),
            Step(action="delay", delay_ms=1),
        ])
        applied = Replayer(move=recorder.move, sleep=recorder.sleep).run(macro, lambda: False)
        self.assertEqual(applied, 2)
        self.assertEqual(recorder.moves, [(-10, 0)])

    def test_dry_run_skips_move(self) -> None:
        macro = Macro(name="m", steps=[Step(action="move", dx=-10, dy=0)])
        applied = Replayer(move=None).run(macro, lambda: False)
        self.assertEqual(applied, 1)

    def test_interrupt_breaks_long_delay(self) -> None:
        macro = Macro(name="h", steps=[Step(action="delay", delay_ms=5000)], loop=True)
        stop = threading.Event()
        replayer = Replayer(sleep=time.sleep)

        thread = threading.Thread(target=replayer.run, args=(macro, stop.is_set, stop))
        thread.start()
        time.sleep(0.05)
        stop.set()
        thread.join(1.0)
        self.assertFalse(thread.is_alive())


class HoldControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.recorder = Recorder()
        self.runner = MacroRunner(Replayer(move=self.recorder.move, sleep=self.recorder.sleep))
        self.runner.start()
        self.addCleanup(self.runner.shutdown)
        self.controller = HoldController(self.runner)

    def test_start_and_stop(self) -> None:
        self.assertTrue(self.controller.start(hold_macro()))
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 2))
        self.assertFalse(self.controller.start(hold_macro()))
        self.assertTrue(self.controller.stop())
        self.assertTrue(self.runner.wait(1.0))
        settled = len(self.recorder.moves)
        time.sleep(0.05)
        self.assertEqual(len(self.recorder.moves), settled)

    def test_second_press_does_not_start_second_task(self) -> None:
        self.assertTrue(self.controller.start(hold_macro()))
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 1))
        self.assertFalse(self.controller.start(hold_macro()))
        self.assertFalse(self.controller.start(hold_macro()))
        self.assertTrue(self.controller.active)

    def test_does_not_interrupt_another_macro(self) -> None:
        busy = Macro(name="busy", steps=[Step(action="delay", delay_ms=200)], loop=True)
        self.assertTrue(self.runner.submit(busy))
        self.assertFalse(self.controller.start(hold_macro()))
        self.assertFalse(self.controller.active)
        self.assertTrue(self.runner.busy)


class AppRoutingTests(unittest.TestCase):
    """Drive the real App event handlers with a recorded replayer."""

    def setUp(self) -> None:
        self.config = AppConfig.from_dict({
            "profiles": [{
                "name": "双玛头",
                "macros": [
                    {"name": "普通", "steps": [["mouse_click", "left"]]},
                    {"name": "龙王喷射转圈", "hold": True, "steps": HOLD_STEPS},
                ],
            }],
        })
        self.recorder = Recorder()
        self.output = io.StringIO()
        patcher = patch(
            "fairy.backends.windows.app.Replayer",
            side_effect=lambda **kwargs: Replayer(
                move=self.recorder.move, sleep=self.recorder.sleep
            ),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        with contextlib.redirect_stdout(self.output):
            self.app = App(self.config, dry_run=True)
        self.app.runner.start()
        self.addCleanup(self.app.shutdown)

    def press(self, button: str) -> None:
        with contextlib.redirect_stdout(self.output):
            self.app.on_press(button)

    def release(self, button: str) -> None:
        with contextlib.redirect_stdout(self.output):
            self.app.on_release(button)

    def select_hold_macro(self) -> None:
        self.press("x1")

    def test_press_starts_and_release_stops(self) -> None:
        self.select_hold_macro()
        self.press("x2")
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 2))
        self.release("x2")
        self.app.runner.wait(1.0)
        settled = len(self.recorder.moves)
        time.sleep(0.05)
        self.assertEqual(len(self.recorder.moves), settled)

    def test_repeated_press_is_ignored(self) -> None:
        self.select_hold_macro()
        self.press("x2")
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 1))
        self.press("x2")
        self.press("x2")
        self.assertTrue(self.app.hold.active)
        self.release("x2")
        self.app.runner.wait(1.0)

    def test_switching_macro_cancels(self) -> None:
        self.select_hold_macro()
        self.press("x2")
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 1))
        self.press("x1")
        self.app.runner.wait(1.0)
        settled = len(self.recorder.moves)
        time.sleep(0.05)
        self.assertEqual(len(self.recorder.moves), settled)
        self.assertFalse(self.app.hold.active)

    def test_shutdown_cancels(self) -> None:
        self.select_hold_macro()
        self.press("x2")
        self.assertTrue(wait_until(lambda: len(self.recorder.moves) >= 1))
        self.app.shutdown()
        settled = len(self.recorder.moves)
        time.sleep(0.05)
        self.assertEqual(len(self.recorder.moves), settled)
        self.assertFalse(self.app.hold.active)

    def test_plain_macro_keeps_toggle_behaviour(self) -> None:
        self.press("x2")
        self.assertTrue(wait_until(lambda: not self.app.runner.busy))
        self.assertFalse(self.app.hold.active)


if __name__ == "__main__":
    unittest.main()
