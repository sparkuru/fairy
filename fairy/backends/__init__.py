# -*- coding: utf-8 -*-
"""Load the native backend for the current platform."""

from __future__ import annotations

import sys
from importlib import import_module
from types import ModuleType


class UnsupportedPlatformError(RuntimeError):
    """The current platform has no native input backend."""


def load_backend() -> ModuleType:
    """Return the native input backend or explain the available alternatives."""
    if sys.platform == "win32":
        return import_module(".windows", __name__)
    raise UnsupportedPlatformError(
        f"native input is not implemented on {sys.platform}; "
        "the runtime currently supports Windows only. "
        "Use 'test --dry-run' to preview a macro without native input."
    )
