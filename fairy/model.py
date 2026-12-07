# -*- coding: utf-8 -*-
"""Configuration model: steps, macros, profiles and the app config."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .keys import KEYS, valid_key
from .template import TemplateConfigError, load_template

BUTTONS = ("left", "right", "middle", "x1", "x2")
ACTIONS = ("mouse_down", "mouse_up", "mouse_click", "delay", "move", "key_down", "key_up", "loop")
HOTKEY_SLOTS = ("next_macro", "fire", "next_profile", "quit")
MAX_DELAY_MS = 600_000
MAX_MOVE = 10_000
MAX_LOOP_DEPTH = 32


class ConfigError(Exception):
    """Raised when a config field cannot be used."""


@dataclass(frozen=True)
class Step:
    """A primitive input, delay, or finite group of repeated steps."""

    action: str
    button: Optional[str] = None
    delay_ms: float = 0.0
    dx: int = 0
    dy: int = 0
    key: Optional[str] = None
    count: int = 0
    steps: tuple[Step, ...] = ()
    interval_ms: float = 0.0

    @staticmethod
    def parse(raw: Any) -> "Step":
        """Validate one JSON step such as ["delay", 200]."""
        return Step._parse(raw, 0)

    @staticmethod
    def _parse(raw: Any, depth: int) -> "Step":
        if not isinstance(raw, (list, tuple)) or not raw:
            raise ConfigError(f"step must be a non-empty list, got {raw!r}")
        action = str(raw[0]).lower()
        if action not in ACTIONS:
            raise ConfigError(f"unknown step action {action!r}, use one of {ACTIONS}")
        if action == "loop":
            if len(raw) not in (3, 4):
                raise ConfigError('loop needs a count, optional interval and steps')
            count = raw[1]
            interval = Step._parse(["delay", raw[2]], depth).delay_ms if len(raw) == 4 else 0.0
            children = raw[-1]
            if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                raise ConfigError("loop count must be a positive integer")
            if not isinstance(children, (list, tuple)) or not children:
                raise ConfigError("loop needs a non-empty list of steps")
            if depth >= MAX_LOOP_DEPTH:
                raise ConfigError(f"loop nesting exceeds {MAX_LOOP_DEPTH} levels")
            return Step(action="loop", count=count, interval_ms=interval,
                        steps=tuple(Step._parse(item, depth + 1) for item in children))
        if action in ("key_down", "key_up"):
            if len(raw) < 2:
                raise ConfigError(f"{action} step needs a key name")
            key = str(raw[1]).lower()
            if not valid_key(key):
                raise ConfigError(f"unknown key {key!r}; see the configuration reference for supported keys")
            return Step(action=action, key=key)
        if action == "delay":
            if len(raw) < 2:
                raise ConfigError("delay step needs a millisecond value")
            try:
                delay = float(raw[1])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ConfigError(f"delay must be numeric, got {raw[1]!r}") from exc
            if not 0 <= delay <= MAX_DELAY_MS:
                raise ConfigError(f"delay {delay} outside 0..{MAX_DELAY_MS} ms")
            return Step(action="delay", delay_ms=delay)
        if action == "move":
            if len(raw) < 3:
                raise ConfigError('move step needs dx and dy, e.g. ["move", -12, 0]')
            try:
                dx, dy = int(raw[1]), int(raw[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ConfigError(f"move deltas must be integers, got {raw[1]!r}, {raw[2]!r}") from exc
            if abs(dx) > MAX_MOVE or abs(dy) > MAX_MOVE:
                raise ConfigError(f"move delta outside -{MAX_MOVE}..{MAX_MOVE}")
            return Step(action="move", dx=dx, dy=dy)
        if len(raw) < 2:
            raise ConfigError(f"{action} step needs a button name")
        button = str(raw[1]).lower()
        if button not in BUTTONS:
            raise ConfigError(f"unknown button {button!r}, use one of {BUTTONS}")
        return Step(action=action, button=button)


@dataclass
class Macro:
    """A named step list, optionally replayed forever.

    ``hold`` marks a macro that runs while the fire button is held down: the
    platform starts it on press, stops it on release, and never starts a
    second copy. Hold macros always repeat, because they drive continuous
    input (for example a relative mouse sweep) while the button stays down.
    """

    name: str
    steps: list[Step] = field(default_factory=list)
    loop: bool = False
    hold: bool = False

    @staticmethod
    def from_dict(raw: Any) -> "Macro":
        """Build a macro from its JSON form."""
        if not isinstance(raw, dict):
            raise ConfigError(f"macro must be an object, got {type(raw).__name__}")
        steps = [Step.parse(item) for item in raw.get("steps", [])]
        if not steps:
            raise ConfigError(f"macro {raw.get('name', '?')!r} has no steps")
        hold = bool(raw.get("hold", False))
        return Macro(
            name=str(raw.get("name", "macro")),
            steps=steps,
            loop=bool(raw.get("loop", False)) or hold,
            hold=hold,
        )


@dataclass
class Profile:
    """A macro set chosen by side-button cycling or a window title match."""

    name: str
    macros: list[Macro] = field(default_factory=list)
    window: str = ""

    @staticmethod
    def from_dict(raw: Any) -> "Profile":
        """Build a profile from its JSON form."""
        if not isinstance(raw, dict):
            raise ConfigError(f"profile must be an object, got {type(raw).__name__}")
        macros = [Macro.from_dict(item) for item in raw.get("macros", [])]
        if not macros:
            raise ConfigError(f"profile {raw.get('name', '?')!r} has no macros")
        return Profile(
            name=str(raw.get("name", "profile")),
            macros=macros,
            window=str(raw.get("window", "")),
        )


@dataclass
class AppConfig:
    """Everything the runtime needs."""

    switch_button: str
    fire_button: str
    auto_window: bool
    hotkeys: dict[str, str] = field(default_factory=dict)
    profiles: list[Profile] = field(default_factory=list)

    @staticmethod
    def from_dict(raw: Any) -> "AppConfig":
        """Validate the top-level config object."""
        if not isinstance(raw, dict):
            raise ConfigError(f"config root must be an object, got {type(raw).__name__}")
        try:
            defaults = load_template()
        except TemplateConfigError as exc:
            raise ConfigError(str(exc)) from exc
        for name in ("switch_button", "fire_button", "auto_window"):
            if name not in defaults:
                raise ConfigError(f"config template is missing {name}")
        default_hotkeys = defaults.get("hotkeys")
        if not isinstance(default_hotkeys, dict):
            raise ConfigError("config template hotkeys must be an object")
        switch = str(raw.get("switch_button", defaults["switch_button"])).lower()
        fire = str(raw.get("fire_button", defaults["fire_button"])).lower()
        for name, value in (("switch_button", switch), ("fire_button", fire)):
            if value not in BUTTONS:
                raise ConfigError(f"{name} must be one of {BUTTONS}, got {value!r}")
        if switch == fire:
            raise ConfigError("switch_button and fire_button must differ")
        hotkeys = raw.get("hotkeys", {})
        if not isinstance(hotkeys, dict):
            raise ConfigError("hotkeys must be an object")
        for slot in (*default_hotkeys, *hotkeys):
            if slot not in HOTKEY_SLOTS:
                raise ConfigError(f"unknown hotkey slot {slot!r}, use one of {HOTKEY_SLOTS}")
        profiles = [Profile.from_dict(item) for item in raw.get("profiles", [])]
        if not profiles:
            raise ConfigError("config needs at least one profile")
        return AppConfig(
            switch_button=switch,
            fire_button=fire,
            auto_window=bool(raw.get("auto_window", defaults["auto_window"])),
            hotkeys={str(k): str(v) for k, v in {**default_hotkeys, **hotkeys}.items()},
            profiles=profiles,
        )

    def hotkey(self, slot: str, default: str = "") -> str:
        """Return one hotkey name or the fallback."""
        return self.hotkeys.get(slot, default)
