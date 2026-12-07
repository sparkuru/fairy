# -*- coding: utf-8 -*-
"""Loading, validating and describing config files."""

from __future__ import annotations

import json
from pathlib import Path

from .model import AppConfig, ConfigError
from .template import TemplateConfigError, read_template_text


def parse_config(text: str) -> AppConfig:
    """Parse and validate one complete JSON configuration snapshot."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config is not valid JSON: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"invalid JSON value: {exc}") from exc
    except RecursionError as exc:
        raise ConfigError("config nesting is too deep") from exc
    try:
        return AppConfig.from_dict(raw)
    except ConfigError:
        raise
    except (TypeError, ValueError, OverflowError, AttributeError, RecursionError) as exc:
        raise ConfigError(f"invalid config: {exc}") from exc


def load_config(path: Path) -> AppConfig:
    """Read and validate a JSON config."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ConfigError(f"config not found: {path}") from exc
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"cannot read config: {exc}") from exc
    return parse_config(text)


def write_default(path: Path) -> None:
    """Write the bundled configuration template to disk."""
    try:
        text = read_template_text()
    except TemplateConfigError as exc:
        raise ConfigError(str(exc)) from exc
    parse_config(text)
    try:
        path.write_text(text, encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"cannot write config {path}: {exc}") from exc


def describe(config: AppConfig) -> list[str]:
    """Render a human-readable summary of a loaded config."""
    lines = [f"switch_button={config.switch_button} fire_button={config.fire_button} auto_window={config.auto_window}"]
    if config.hotkeys:
        pairs = ", ".join(f"{k}={v}" for k, v in config.hotkeys.items())
        lines.append(f"hotkeys: {pairs}")
    for profile in config.profiles:
        head = f"profile {profile.name}"
        if profile.window:
            head += f" (window contains {profile.window!r})"
        lines.append(head)
        for macro in profile.macros:
            if macro.hold:
                suffix = ", hold (loop while pressed)"
            elif macro.loop:
                suffix = ", loop"
            else:
                suffix = ""
            lines.append(f"  - {macro.name}: {len(macro.steps)} steps{suffix}")
    return lines
