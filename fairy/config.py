# -*- coding: utf-8 -*-
"""Loading, validating and describing config files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .model import AppConfig, ConfigError

DEFAULT_CONFIG: dict[str, Any] = {
    "switch_button": "x1",
    "fire_button": "x2",
    "auto_window": True,
    "hotkeys": {
        "next_macro": "F8",
        "fire": "F9",
        "next_profile": "F10",
        "quit": "F12",
    },
    "profiles": [
        {
            "name": "默认",
            "window": "",
            "macros": [
                {
                    "name": "左键1290",
                    "steps": [["mouse_down", "left"], ["delay", 1290], ["mouse_up", "left"]],
                },
                {
                    "name": "左右连招",
                    "steps": [
                        ["mouse_down", "left"], ["delay", 200],
                        ["mouse_down", "right"], ["delay", 200],
                        ["mouse_up", "left"], ["delay", 30],
                        ["mouse_up", "right"], ["delay", 60],
                        ["mouse_down", "left"], ["delay", 150],
                        ["mouse_down", "right"], ["delay", 100],
                        ["mouse_up", "right"], ["delay", 50],
                        ["mouse_up", "left"],
                    ],
                },
                {
                    "name": "左键循环",
                    "loop": True,
                    "steps": [["mouse_down", "left"], ["delay", 700], ["mouse_up", "left"], ["delay", 200]],
                },
            ],
        }
    ],
}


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
    """Write the bundled default config to disk."""
    path.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")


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
