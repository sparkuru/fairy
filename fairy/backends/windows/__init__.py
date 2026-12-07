# -*- coding: utf-8 -*-
"""Windows native input backend."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from ...model import AppConfig
from .app import App
from .record import InputRecorder
from .win32 import send_key, send_mouse, send_move_relative, structure_sizes

send_move = send_move_relative


def run(
    config: AppConfig, dry_run: bool = False, verbose: bool = False,
    config_path: Optional[Path] = None,
) -> int:
    """Run the Windows hook and message loop."""
    return App(config, dry_run=dry_run, verbose=verbose, config_path=config_path).run()


def record(stop_key: str = "f12") -> int:
    """Record physical keyboard and mouse transitions."""
    return InputRecorder(stop_key=stop_key).run()
