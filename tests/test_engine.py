# -*- coding: utf-8 -*-
"""Replayer unit tests, no device involved."""

from __future__ import annotations

import threading
import unittest
from unittest.mock import Mock

from fairy.engine import MacroRunner, Replayer, replay_once
from fairy.model import Macro, Step


class Recorder:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def inject(self, button: str, down: bool) -> None:
        self.events.append(("inject", button, down))

    def sleep(self, milliseconds: float) -> None:
        self.events.append(("sleep", milliseconds))

    def inject_key(self, key: str, down: bool) -> None:
        self.events.append(("key", key, down))


class ReplayerTests(unittest.TestCase):
    def test_step_order(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({
            "name": "m",
            "steps": [["mouse_down", "left"], ["delay", 30], ["mouse_up", "left"]],
        })
        applied = Replayer(inject=recorder.inject, sleep=recorder.sleep).run(macro, lambda: False)
        self.assertEqual(applied, 3)
        self.assertEqual(
            recorder.events,
            [("inject", "left", True), ("sleep", 30), ("inject", "left", False)],
        )

    def test_click_expands(self) -> None:
        recorder = Recorder()
        macro = Macro(name="c", steps=[Step(action="mouse_click", button="right")])
        Replayer(inject=recorder.inject, sleep=recorder.sleep).run(macro, lambda: False)
        self.assertEqual(
            recorder.events,
            [("inject", "right", True), ("inject", "right", False)],
        )

    def test_rejects_old_mouse_action_on_direct_steps(self) -> None:
        for action in ("down", "up", "click"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "unknown mouse action"):
                Replayer().run(Macro(name="old", steps=[Step(action=action, button="left")]), lambda: False)

    def test_mixed_keyboard_and_mouse_steps(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "mixed", "steps": [
            ["mouse_down", "left"], ["delay", 80], ["mouse_up", "left"],
            ["key_down", "shift"], ["delay", 20], ["key_up", "shift"],
        ]})
        replayer = Replayer(inject=recorder.inject, inject_key=recorder.inject_key, sleep=recorder.sleep)
        self.assertEqual(replayer.run(macro, lambda: False), 6)
        self.assertEqual(recorder.events, [
            ("inject", "left", True), ("sleep", 80), ("inject", "left", False),
            ("key", "shift", True), ("sleep", 20), ("key", "shift", False),
        ])

    def test_finite_step_loop_runs_in_order_with_surrounding_steps(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "group", "steps": [
            ["mouse_click", "right"],
            ["loop", 3, 75, [["mouse_down", "left"], ["delay", 10], ["mouse_up", "left"]]],
            ["key_down", "w"], ["key_up", "w"],
        ]})
        replayer = Replayer(inject=recorder.inject, inject_key=recorder.inject_key, sleep=recorder.sleep)
        self.assertEqual(replayer.run(macro, lambda: False), 14)
        self.assertEqual(recorder.events, [
            ("inject", "right", True), ("inject", "right", False),
            ("inject", "left", True), ("sleep", 10), ("inject", "left", False), ("sleep", 75),
            ("inject", "left", True), ("sleep", 10), ("inject", "left", False), ("sleep", 75),
            ("inject", "left", True), ("sleep", 10), ("inject", "left", False),
            ("key", "w", True), ("key", "w", False),
        ])

    def test_single_iteration_has_no_interval_afterward(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "one", "steps": [
            ["loop", 1, 100, [["delay", 10]]], ["delay", 20],
        ]})
        self.assertEqual(Replayer(sleep=recorder.sleep).run(macro, lambda: False), 2)
        self.assertEqual(recorder.events, [("sleep", 10), ("sleep", 20)])

    def test_interruptible_loop_delays_are_traced(self) -> None:
        interrupt = Mock()
        interrupt.wait.return_value = False
        traced: list[Step] = []
        macro = Macro.from_dict({"name": "trace", "steps": [
            ["loop", 2, 10, [["delay", 1]]],
        ]})
        self.assertEqual(Replayer(on_step=traced.append).run(macro, lambda: False, interrupt), 3)
        self.assertEqual([step.delay_ms for step in traced], [1, 10, 1])

    def test_nested_step_loops(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "nested", "steps": [
            ["loop", 2, [["delay", 1], ["loop", 3, [["mouse_click", "left"]]]]],
        ]})
        replayer = Replayer(inject=recorder.inject, sleep=recorder.sleep)
        self.assertEqual(replayer.run(macro, lambda: False), 8)
        self.assertEqual(recorder.events, [
            *([("sleep", 1)] + [("inject", "left", True), ("inject", "left", False)] * 3),
        ] * 2)

    def test_step_group_works_inside_repeating_macro(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "outer", "loop": True, "steps": [
            ["loop", 2, 5, [["delay", 1]]],
        ]})
        replayer = Replayer(sleep=recorder.sleep)
        self.assertEqual(replayer.run(macro, lambda: len(recorder.events) >= 6), 6)
        self.assertEqual(recorder.events, [("sleep", 1), ("sleep", 5), ("sleep", 1)] * 2)

    def test_large_step_loop_is_lazy_and_stoppable(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "large", "steps": [
            ["loop", 1000000000, 0, [["mouse_click", "left"]]],
        ]})
        replayer = Replayer(inject=recorder.inject)
        self.assertEqual(replayer.run(macro, lambda: len(recorder.events) >= 2), 1)
        self.assertEqual(recorder.events, [("inject", "left", True), ("inject", "left", False)])

    def test_cancel_inside_step_loop_releases_key(self) -> None:
        recorder = Recorder()
        interrupt = Mock()
        interrupt.wait.return_value = True
        macro = Macro.from_dict({"name": "interrupt", "steps": [
            ["loop", 10, [["key_down", "s"], ["delay", 1000], ["key_up", "s"]]],
        ]})
        replayer = Replayer(inject_key=recorder.inject_key)
        self.assertEqual(replayer.run(macro, lambda: False, interrupt), 1)
        self.assertEqual(recorder.events, [("key", "s", True), ("key", "s", False)])

    def test_interrupt_between_loop_iterations_releases_key(self) -> None:
        recorder = Recorder()
        interrupt = Mock()
        interrupt.wait.return_value = True
        macro = Macro.from_dict({"name": "between", "steps": [
            ["loop", 3, 1000, [["key_down", "w"]]],
        ]})
        replayer = Replayer(inject_key=recorder.inject_key)
        self.assertEqual(replayer.run(macro, lambda: False, interrupt), 1)
        self.assertEqual(recorder.events, [("key", "w", True), ("key", "w", False)])
        interrupt.wait.assert_called_once_with(1.0)

    def test_cancel_releases_held_inputs(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "cancel", "steps": [
            ["mouse_down", "left"], ["key_down", "shift"], ["delay", 1000],
        ]})
        replayer = Replayer(inject=recorder.inject, inject_key=recorder.inject_key, sleep=recorder.sleep)
        self.assertEqual(replayer.run(macro, lambda: len(recorder.events) >= 2), 2)
        self.assertEqual(recorder.events, [
            ("inject", "left", True), ("key", "shift", True),
            ("key", "shift", False), ("inject", "left", False),
        ])

    def test_interrupted_delay_releases_key(self) -> None:
        recorder = Recorder()
        interrupt = Mock()
        interrupt.wait.return_value = True
        macro = Macro.from_dict({"name": "interrupt", "steps": [
            ["key_down", "s"], ["delay", 1000], ["key_up", "s"],
        ]})
        replayer = Replayer(inject_key=recorder.inject_key)
        self.assertEqual(replayer.run(macro, lambda: False, interrupt), 1)
        self.assertEqual(recorder.events, [("key", "s", True), ("key", "s", False)])
        interrupt.wait.assert_called_once_with(1.0)

    def test_input_failure_releases_other_held_inputs(self) -> None:
        recorder = Recorder()
        macro = Macro.from_dict({"name": "failure", "steps": [
            ["mouse_down", "left"], ["key_down", "shift"], ["delay", 10],
        ]})

        def fail_sleep(milliseconds: float) -> None:
            raise RuntimeError("sleep failed")

        replayer = Replayer(inject=recorder.inject, inject_key=recorder.inject_key, sleep=fail_sleep)
        with self.assertRaisesRegex(RuntimeError, "sleep failed"):
            replayer.run(macro, lambda: False)
        self.assertEqual(recorder.events, [
            ("inject", "left", True), ("key", "shift", True),
            ("key", "shift", False), ("inject", "left", False),
        ])

    def test_shutdown_waits_for_key_release(self) -> None:
        recorder = Recorder()
        pressed = threading.Event()

        def inject_key(key: str, down: bool) -> None:
            recorder.inject_key(key, down)
            if down:
                pressed.set()

        macro = Macro.from_dict({"name": "shutdown", "steps": [["key_down", "w"], ["delay", 5000]]})
        runner = MacroRunner(Replayer(inject_key=inject_key))
        runner.start()
        self.addCleanup(runner.shutdown)
        self.assertTrue(runner.submit(macro))
        self.assertTrue(pressed.wait(1.0))
        runner.shutdown()
        self.assertEqual(recorder.events, [("key", "w", True), ("key", "w", False)])

    def test_loop_stops(self) -> None:
        recorder = Recorder()
        macro = Macro(name="l", steps=[Step(action="delay", delay_ms=1)], loop=True)
        calls = {"n": 0}

        def should_stop() -> bool:
            calls["n"] += 1
            return calls["n"] > 3

        applied = Replayer(inject=recorder.inject, sleep=recorder.sleep).run(macro, should_stop)
        self.assertEqual(applied, 3)

    def test_dry_run_skips_inject(self) -> None:
        recorder = Recorder()
        macro = Macro(name="m", steps=[Step(action="mouse_down", button="left")])
        Replayer(inject=None, sleep=recorder.sleep).run(macro, lambda: False)
        self.assertEqual(recorder.events, [])

    def test_worker_reports_completion(self) -> None:
        recorder = Recorder()
        macro = Macro(name="m", steps=[Step(action="delay", delay_ms=1)])
        runner = MacroRunner(Replayer(inject=recorder.inject, sleep=recorder.sleep))
        runner.start()
        self.assertTrue(runner.submit(macro))
        self.assertTrue(runner.wait(timeout=2))
        runner.shutdown()

    def test_stopping_idle_runner_does_not_cancel_next_macro(self) -> None:
        recorder = Recorder()
        runner = MacroRunner(Replayer(inject=recorder.inject))
        runner.start()
        self.addCleanup(runner.shutdown)
        runner.stop()
        self.assertTrue(runner.submit(Macro.from_dict({"steps": [["mouse_click", "left"]]})))
        self.assertTrue(runner.wait(1.0))
        self.assertEqual(recorder.events, [("inject", "left", True), ("inject", "left", False)])

    def test_second_submit_requests_stop(self) -> None:
        macro = Macro(name="m", steps=[Step(action="delay", delay_ms=500)], loop=True)
        runner = MacroRunner(Replayer(inject=None, sleep=lambda ms: None))
        runner.start()
        self.assertTrue(runner.submit(macro))
        self.assertFalse(runner.submit(macro))
        runner.wait(timeout=2)
        runner.shutdown()

    def test_replay_once_timeout(self) -> None:
        macro = Macro(name="l", steps=[Step(action="delay", delay_ms=1)], loop=True)
        applied = replay_once(macro, sleep=lambda ms: None, timeout=0.05)
        self.assertGreater(applied, 0)


if __name__ == "__main__":
    unittest.main()
