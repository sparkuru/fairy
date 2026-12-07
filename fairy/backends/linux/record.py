# -*- coding: utf-8 -*-
"""Record X11 input as macro steps."""

from __future__ import annotations

import sys
import time
from typing import Optional, TextIO

from ...record import StepRecorder
from .x11 import X11Connection


def record(stop_key: str = "f12", output: Optional[TextIO] = None) -> int:
    """Print input transitions until the selected key is pressed."""
    stream = output if output is not None else sys.stdout
    recorder = StepRecorder(lambda line: print(line, file=stream, flush=True))
    stop_key = stop_key.lower()
    timestamp = 0
    last_event_at: Optional[float] = None
    with X11Connection() as connection:
        connection.listen()
        print(f"Recording input; press {stop_key.upper()} to stop.", file=sys.stderr, flush=True)
        try:
            while True:
                for event in connection.poll(0.1):
                    timestamp = event.timestamp
                    last_event_at = time.monotonic()
                    if event.kind == "key" and event.name == stop_key and event.down:
                        recorder.finish(timestamp)
                        return 0
                    if not event.repeat:
                        recorder.event(event.kind, event.name, event.down, timestamp)
        except KeyboardInterrupt:
            if last_event_at is not None:
                timestamp = (timestamp + round((time.monotonic() - last_event_at) * 1000)) & 0xFFFFFFFF
            recorder.finish(timestamp)
    return 0
