# -*- coding: utf-8 -*-
"""Turn timestamped input transitions into macro step fragments."""

from __future__ import annotations

import json
from typing import Callable, Optional

from .model import MAX_DELAY_MS


class StepRecorder:
    """Format physical transitions and their elapsed times as JSON steps."""

    def __init__(self, write: Callable[[str], None]) -> None:
        self._write = write
        self._previous: Optional[int] = None
        self._held: dict[tuple[str, str], None] = {}

    def event(self, kind: str, name: str, down: bool, timestamp: int) -> None:
        """Emit one transition, ignoring key repeats and unmatched releases."""
        identity = (kind, name)
        if down == (identity in self._held):
            return
        if down:
            self._held[identity] = None
        else:
            del self._held[identity]
        steps: list[list[object]] = []
        if self._previous is not None:
            elapsed = (timestamp - self._previous) & 0xFFFFFFFF
            while elapsed > MAX_DELAY_MS:
                steps.append(["delay", MAX_DELAY_MS])
                elapsed -= MAX_DELAY_MS
            if elapsed:
                steps.append(["delay", elapsed])
        steps.append([f"{kind}_{'down' if down else 'up'}", name])
        self._write(", ".join(json.dumps(step, ensure_ascii=False) for step in steps) + ",")
        self._previous = timestamp

    def finish(self, timestamp: int) -> None:
        """Close any inputs still held when recording stops."""
        for kind, name in reversed(list(self._held)):
            self.event(kind, name, False, timestamp)
