# -*- coding: utf-8 -*-
"""Loading, validating and describing config files."""

from __future__ import annotations

import json
import re
from pathlib import Path, PureWindowsPath
from typing import Any, Optional

from .model import AppConfig, ConfigError
from .template import TemplateConfigError, read_template_text


def _decode(text: str) -> Any:
    """Parse and validate one complete JSON configuration snapshot."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config is not valid JSON: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"invalid JSON value: {exc}") from exc
    except RecursionError as exc:
        raise ConfigError("config nesting is too deep") from exc
    return raw


def parse_config(text: str) -> AppConfig:
    """Validate standalone configuration text."""
    raw = _decode(text)
    if isinstance(raw, dict) and "include" in raw:
        raise ConfigError("include requires a config file path")
    _macro_index(raw)
    return _validate(raw)


def _validate(raw: Any) -> AppConfig:
    """Normalize configuration validation errors."""
    try:
        return AppConfig.from_dict(raw)
    except ConfigError:
        raise
    except (TypeError, ValueError, OverflowError, AttributeError, RecursionError) as exc:
        raise ConfigError(f"invalid config: {exc}") from exc


def _references(raw: Any) -> list[tuple[str, Optional[str]]]:
    """Resolve ordered include entries to sibling filenames and optional macro IDs."""
    entries = raw.get("include", []) if isinstance(raw, dict) else []
    if not isinstance(entries, list):
        raise ConfigError("include must be a list of filenames or file.id references")
    refs = []
    seen = set()
    for entry in entries:
        if (not isinstance(entry, str) or PureWindowsPath(entry).name != entry
                or ":" in entry or "\x00" in entry):
            raise ConfigError(f"expected a sibling JSON file or file.id: {entry!r}")
        if entry in seen:
            raise ConfigError(f"repeated include: {entry}")
        seen.add(entry)
        if entry.lower().endswith(".json"):
            refs.append((entry, None))
            continue
        stem, _, key = entry.rpartition(".")
        if not stem or not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ConfigError(f"invalid macro reference: {entry!r}")
        refs.append((stem + ".json", key))
    return refs


def _macro_index(raw: Any) -> dict[str, dict]:
    """Index named macros within one file, retaining their profile settings."""
    index = {}
    if not isinstance(raw, dict) or not isinstance(raw.get("profiles"), list):
        return index
    for profile in raw["profiles"]:
        if not isinstance(profile, dict) or not isinstance(profile.get("macros"), list):
            raise ConfigError("expected a profile with a macros list")
        for macro in profile["macros"]:
            if not isinstance(macro, dict) or "id" not in macro:
                continue
            key = macro["id"]
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key.lower() == "json":
                raise ConfigError(f"invalid macro id: {key!r}")
            if key in index:
                raise ConfigError(f"duplicate macro id: {key}")
            index[key] = {**profile, "macros": [macro]}
    return index


def read_snapshot(path: Path, previous: Optional[dict[Path, bytes]] = None) -> dict[Path, bytes]:
    """Capture each dependency once, even when multiple macros share a source."""
    snapshot = {path: path.read_bytes()}
    if previous and previous.get(path) == snapshot[path]:
        sources = [source for source in previous if source != path]
    else:
        raw = _decode(snapshot[path].decode("utf-8-sig"))
        sources = list(dict.fromkeys(path.parent / name for name, _ in _references(raw)))
    for source in sources:
        if source == path or source.is_symlink() or not source.is_file():
            raise ConfigError(f"missing or invalid include: {source}")
        snapshot[source] = source.read_bytes()
    return snapshot


def parse_snapshot(snapshot: dict[Path, bytes]) -> AppConfig:
    """Expand whole profiles and single-macro profiles in declaration order."""
    files = iter(snapshot.items())
    path, content = next(files)
    raw = _decode(content.decode("utf-8-sig"))
    _macro_index(raw)
    imports = {}
    for source, data in files:
        try:
            imported = _decode(data.decode("utf-8-sig"))
            if not isinstance(imported, dict) or "include" in imported:
                raise ConfigError("expected a config object without nested includes")
            if not isinstance(imported.get("profiles"), list) or not imported["profiles"]:
                raise ConfigError("expected a non-empty profiles list")
            imports[source] = imported["profiles"], _macro_index(imported)
        except (ConfigError, UnicodeError) as exc:
            raise ConfigError(f"{source}: {exc}") from exc
    for name, key in _references(raw):
        profiles = raw.setdefault("profiles", [])
        if not isinstance(profiles, list):
            raise ConfigError("profiles must be a list")
        groups, index = imports[path.parent / name]
        if key is None:
            profiles.extend(groups)
        elif key in index:
            profiles.append(index[key])
        else:
            raise ConfigError(f"{name}: unknown macro id {key!r}")
    return _validate(raw)


def load_config(path: Path) -> AppConfig:
    """Read and validate a JSON config and its included profiles."""
    try:
        return parse_snapshot(read_snapshot(path))
    except FileNotFoundError as exc:
        raise ConfigError(f"config not found: {exc.filename or path}") from exc
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"cannot read config: {exc}") from exc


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
