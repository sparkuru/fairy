# -*- coding: utf-8 -*-
"""Hold-to-run state machine for macros flagged with ``"hold": true``."""

from __future__ import annotations

from typing import Optional

from .engine import MacroRunner
from .model import Macro


class HoldController:
    """Starts a hold macro on press, stops it on release, ignores repeats.

    The controller owns no timing of its own: the worker thread replays the
    macro, and the interruptible delay in ``Replayer`` makes the release take
    effect within one step.
    """

    def __init__(self, runner: MacroRunner) -> None:
        self._runner = runner
        self._active = False
        self._macro: Optional[Macro] = None

    @property
    def active(self) -> bool:
        """True between a successful press and the matching release."""
        return self._active

    @property
    def macro(self) -> Optional[Macro]:
        """The macro started by the current press, if any."""
        return self._macro

    def start(self, macro: Macro) -> bool:
        """Start the macro if nothing is running. Returns True when it started."""
        if self._active:
            return False
        if not self._runner.start_if_idle(macro):
            return False
        self._active = True
        self._macro = macro
        return True

    def stop(self) -> bool:
        """Stop the running hold macro. Returns True when one was running."""
        if not self._active:
            return False
        self._active = False
        self._macro = None
        self._runner.stop()
        return True

    def toggle(self, macro: Macro) -> bool:
        """Keyboard hotkey behaviour: first press starts, next press stops."""
        if self._active:
            self.stop()
            return False
        return self.start(macro)
