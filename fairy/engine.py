# -*- coding: utf-8 -*-
"""Macro replay: step execution on a worker thread."""

from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Callable, Iterable, Iterator, Optional

from .model import Macro, Step

Injector = Callable[[str, bool], None]
MoveInjector = Callable[[int, int], None]
Sleeper = Callable[[float], None]


def _iter_steps(steps: Iterable[Step]) -> Iterator[Step]:
    """Expand finite step groups lazily in execution order."""
    for step in steps:
        if step.action == "loop":
            for index in range(step.count):
                if index and step.interval_ms > 0:
                    yield Step(action="delay", delay_ms=step.interval_ms)
                yield from _iter_steps(step.steps)
        else:
            yield step


def precision_sleep(milliseconds: float) -> None:
    """Sleep with millisecond-ish resolution instead of the 15.6 ms default."""
    if milliseconds > 0:
        time.sleep(milliseconds / 1000.0)


class Replayer:
    """Turns a macro into input events, synchronously."""

    def __init__(
        self,
        inject: Optional[Injector] = None,
        sleep: Sleeper = precision_sleep,
        on_step: Optional[Callable[[Step], None]] = None,
        move: Optional[MoveInjector] = None,
        inject_key: Optional[Injector] = None,
    ) -> None:
        self._inject = inject
        self._sleep = sleep
        self._on_step = on_step
        self._move = move
        self._inject_key = inject_key

    def run(
        self,
        macro: Macro,
        should_stop: Callable[[], bool],
        interrupt: Optional[threading.Event] = None,
    ) -> int:
        """Replay the macro, returning how many steps were applied.

        When ``interrupt`` is supplied, delays wait on it instead of sleeping,
        so a release stops a hold macro without waiting for the current delay
        to expire.
        """
        applied = 0
        completed = False
        held: dict[tuple[str, str], None] = {}
        try:
            while True:
                for step in _iter_steps(macro.steps):
                    if should_stop():
                        return applied
                    if step.action == "delay" and interrupt is not None and step.delay_ms > 0:
                        if self._on_step is not None:
                            self._on_step(step)
                        if interrupt.wait(step.delay_ms / 1000.0):
                            return applied
                        applied += 1
                        continue
                    self._apply(step, held)
                    applied += 1
                if not macro.loop:
                    completed = True
                    return applied
        finally:
            if not completed:
                self._release_held(held)

    def _apply(self, step: Step, held: dict[tuple[str, str], None]) -> None:
        if self._on_step is not None:
            self._on_step(step)
        if step.action == "delay":
            self._sleep(step.delay_ms)
            return
        if step.action == "move":
            if self._move is not None:
                self._move(step.dx, step.dy)
            return
        if step.action in ("key_down", "key_up"):
            if step.key is None:
                raise ValueError(f"step {step.action} has no key")
            self._transition("key", step.key, step.action == "key_down", held)
            return
        if step.button is None:
            raise ValueError(f"step {step.action} has no button")
        if step.action == "mouse_click":
            self._transition("mouse", step.button, True, held)
            self._transition("mouse", step.button, False, held)
            return
        if step.action not in ("mouse_down", "mouse_up"):
            raise ValueError(f"unknown mouse action {step.action!r}")
        self._transition("mouse", step.button, step.action == "mouse_down", held)

    def _transition(
        self, kind: str, name: str, down: bool, held: dict[tuple[str, str], None]
    ) -> None:
        injector = self._inject_key if kind == "key" else self._inject
        if injector is None:
            return
        injector(name, down)
        if down:
            held[(kind, name)] = None
        else:
            held.pop((kind, name), None)

    def _release_held(self, held: dict[tuple[str, str], None]) -> None:
        original_error = sys.exc_info()[0] is not None
        release_error: Optional[Exception] = None
        for kind, name in reversed(held):
            injector = self._inject_key if kind == "key" else self._inject
            if injector is None:
                continue
            try:
                injector(name, False)
            except Exception as exc:
                if release_error is None:
                    release_error = exc
        if release_error is not None and not original_error:
            raise release_error


class MacroRunner:
    """Owns the worker thread that replays macros."""

    def __init__(self, replayer: Replayer) -> None:
        self._replayer = replayer
        self._commands: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._running = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="macro-runner")
        self.last_error: Optional[BaseException] = None

    def start(self) -> None:
        """Start the worker thread."""
        self._thread.start()

    @property
    def busy(self) -> bool:
        """True while a macro is being replayed."""
        return self._running.is_set()

    def submit(self, macro: Macro) -> bool:
        """Queue a macro, or ask the running one to stop. Returns True if queued."""
        with self._lock:
            if self._running.is_set():
                self._stop.set()
                return False
            self._running.set()
            self._commands.put(macro)
            return True

    def start_if_idle(self, macro: Macro) -> bool:
        """Queue a macro only when nothing is running; never stops the current one."""
        with self._lock:
            if self._running.is_set():
                return False
            self._running.set()
            self._commands.put(macro)
            return True

    def stop(self) -> None:
        """Ask the running macro to stop at the next step boundary."""
        with self._lock:
            if self._running.is_set():
                self._stop.set()

    def wait(self, timeout: float = 30.0) -> bool:
        """Block until the queue is drained, or the timeout expires."""
        deadline = time.monotonic() + timeout
        while self._running.is_set() or not self._commands.empty():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.02)
        return True

    def shutdown(self) -> None:
        """Stop the current macro and end the worker."""
        with self._lock:
            self._stop.set()
            self._commands.put(None)
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        while True:
            macro = self._commands.get()
            if macro is None:
                return
            try:
                self.last_error = None
                self._replayer.run(macro, self._stop.is_set, self._stop)
            except BaseException as exc:  # keep the worker alive, surface the error
                self.last_error = exc
            finally:
                with self._lock:
                    self._stop.clear()
                    self._running.clear()


def replay_once(macro: Macro, *, inject: Optional[Injector] = None, move: Optional[MoveInjector] = None,
                inject_key: Optional[Injector] = None, sleep: Sleeper = precision_sleep,
                on_step: Optional[Callable[[Step], None]] = None, timeout: float = 30.0) -> int:
    """Replay a macro on the calling thread, honoring a single timeout."""
    stop_at = time.monotonic() + timeout
    replayer = Replayer(inject=inject, inject_key=inject_key, sleep=sleep, on_step=on_step, move=move)
    return replayer.run(macro, lambda: time.monotonic() >= stop_at)
