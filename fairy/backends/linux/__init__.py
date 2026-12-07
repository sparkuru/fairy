# -*- coding: utf-8 -*-
"""Linux X11 backend for capture, replay and macro execution."""

from __future__ import annotations

import atexit
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ...model import AppConfig
from .app import App
from .record import record
from .x11 import X11Connection


@lru_cache(maxsize=1)
def _injector() -> X11Connection:
    connection = X11Connection()
    try:
        connection.check_xtest()
    except Exception:
        connection.close()
        raise
    atexit.register(connection.close)
    return connection


def send_mouse(button: str, down: bool) -> None:
    """Send a mouse-button transition using XTest."""
    _injector().send_mouse(button, down)


def send_key(key: str, down: bool) -> None:
    """Send a keyboard transition using XTest."""
    _injector().send_key(key, down)


def send_move(dx: int, dy: int) -> None:
    """Send a relative pointer movement using XTest."""
    _injector().send_move(dx, dy)


def run(config: AppConfig, dry_run: bool = False, verbose: bool = False,
        config_path: Optional[Path] = None) -> int:
    """Run the X11 input monitor and macro application."""
    with X11Connection() as connection:
        return App(config, connection, dry_run=dry_run, verbose=verbose, config_path=config_path).run()
