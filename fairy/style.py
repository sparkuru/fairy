# -*- coding: utf-8 -*-
"""Terminal coloring shared by the CLI."""

from __future__ import annotations

import sys

_CODES = {
    2: "\033[1;31m{}\033[0m",
    3: "\033[1;32m{}\033[0m",
    4: "\033[1;33m{}\033[0m",
    7: "\033[1;36m{}\033[0m",
}


def paint(text: str, color: int = 0) -> str:
    """Wrap text in an ANSI color, passing it through when output is redirected."""
    if not sys.stdout.isatty():
        return text
    return _CODES.get(color, "{}").format(text)


TITLE = 7
OK = 3
WARN = 4
ERROR = 2
