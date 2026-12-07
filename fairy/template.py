# -*- coding: utf-8 -*-
"""Read the configuration shared by the CLI and runtime defaults."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TEMPLATE_CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "template.json"


class TemplateConfigError(Exception):
    """Raised when the bundled configuration template cannot be read."""


def read_template_text() -> str:
    """Read the configuration template independently of the working directory."""
    try:
        return TEMPLATE_CONFIG_PATH.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise TemplateConfigError(f"cannot read config template {TEMPLATE_CONFIG_PATH}: {exc}") from exc


def load_template() -> dict[str, Any]:
    """Read the template values used for omitted configuration fields."""
    try:
        raw = json.loads(read_template_text())
    except (ValueError, RecursionError) as exc:
        raise TemplateConfigError(f"invalid config template: {exc}") from exc
    if not isinstance(raw, dict):
        raise TemplateConfigError("config template root must be an object")
    return raw
