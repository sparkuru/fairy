# -*- coding: utf-8 -*-
"""Run configured macros using XInput2 and XTest."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Optional

from ... import style
from ...config import parse_snapshot, read_snapshot
from ...engine import MacroRunner, Replayer
from ...hold import HoldController
from ...model import AppConfig, ConfigError, Macro, Profile, Step
from .x11 import InputEvent, X11Connection


def _matching_index(names: list[str], name: str, previous: int) -> int:
    if previous < len(names) and names[previous] == name:
        return previous
    return next((index for index, candidate in enumerate(names) if candidate == name), 0)


class App:
    """Route X11 input to a macro runner and reload configuration."""

    def __init__(self, config: AppConfig, connection: X11Connection, dry_run: bool = False,
                 verbose: bool = False, config_path: Optional[Path] = None) -> None:
        self.config = config
        self.connection = connection
        self.profile_index = 0
        self.macro_index = 0
        self._quit = False
        self.config_path = config_path.absolute() if config_path is not None else None
        self._snapshot: Optional[dict[Path, bytes]] = None
        self._unavailable = False
        self._reload_error: Optional[str] = None
        self._foreground_match: Optional[int] = None
        self._pressed_keys: set[str] = set()
        self.runner = MacroRunner(Replayer(
            inject=None if dry_run else connection.send_mouse,
            inject_key=None if dry_run else connection.send_key,
            move=None if dry_run else connection.send_move,
            on_step=self._trace if verbose else None,
        ))
        self.hold = HoldController(self.runner)
        self.dry_run = dry_run

    @property
    def profile(self) -> Profile:
        """Return the currently selected profile."""
        return self.config.profiles[self.profile_index]

    @property
    def macro(self) -> Macro:
        """Return the currently selected macro."""
        return self.profile.macros[self.macro_index % len(self.profile.macros)]

    def announce(self) -> None:
        """Show the current profile and macro."""
        suffix = " (hold)" if self.macro.hold else ""
        print(style.paint(f"[{self.profile.name}] {self.macro.name}{suffix}", style.OK), flush=True)

    def next_macro(self) -> None:
        """Select the next macro in the current profile."""
        self.hold.stop()
        self.macro_index = (self.macro_index + 1) % len(self.profile.macros)
        self.announce()

    def next_profile(self) -> None:
        """Select the next profile."""
        self.hold.stop()
        self.profile_index = (self.profile_index + 1) % len(self.config.profiles)
        self.macro_index = 0
        self.announce()

    def _validate_hotkeys(self, config: AppConfig) -> None:
        keys = [name.strip().lower() for name in config.hotkeys.values() if name.strip()]
        if len(keys) != len(set(keys)):
            raise ConfigError("hotkey bindings must differ on X11")
        for name in keys:
            try:
                self.connection.keycode(name)
            except ValueError as exc:
                raise ConfigError(str(exc)) from exc

    def _fire(self, keyboard: bool = False) -> None:
        if self.macro.hold:
            if keyboard:
                self.hold.toggle(self.macro)
            elif self.hold.start(self.macro):
                print(style.paint(f"hold {self.macro.name}", style.WARN), flush=True)
        elif not self.runner.submit(self.macro):
            print(style.paint("stop", style.WARN), flush=True)

    def on_event(self, event: InputEvent) -> None:
        """Apply a mouse or keyboard transition."""
        if event.kind == "mouse":
            if event.name == self.config.fire_button:
                if event.down:
                    self._fire()
                else:
                    self.hold.stop()
            elif event.down and event.name == self.config.switch_button:
                self.next_profile() if len(self.config.profiles) > 1 else self.next_macro()
            return
        if not event.down:
            self._pressed_keys.discard(event.name)
            return
        if event.repeat or event.name in self._pressed_keys:
            return
        self._pressed_keys.add(event.name)
        action = next((slot for slot, name in self.config.hotkeys.items()
                       if name.strip().lower() == event.name), None)
        if action == "next_macro":
            self.next_macro()
        elif action == "fire":
            self._fire(keyboard=True)
        elif action == "next_profile":
            self.next_profile()
        elif action == "quit":
            self._quit = True

    def _apply_config(self, config: AppConfig) -> Optional[str]:
        try:
            self._validate_hotkeys(config)
        except ConfigError as exc:
            return str(exc)
        profile_name, macro_name = self.profile.name, self.macro.name
        self.hold.stop()
        self.runner.stop()
        if not self.runner.wait(timeout=2.0):
            return "the running macro did not stop"
        profile_index = _matching_index([profile.name for profile in config.profiles], profile_name, self.profile_index)
        profile = config.profiles[profile_index]
        self.macro_index = _matching_index([macro.name for macro in profile.macros], macro_name, self.macro_index)
        self.profile_index = profile_index
        self.config = config
        self._foreground_match = None
        return None

    def _poll_config(self) -> None:
        if self.config_path is None:
            return
        try:
            content = read_snapshot(self.config_path, self._snapshot)
        except (OSError, ConfigError, UnicodeError) as exc:
            self._unavailable = True
            self._report_reload_error(str(exc))
            return
        if self._unavailable:
            self._unavailable = False
            self._snapshot = None
        if content == self._snapshot:
            return
        try:
            config = parse_snapshot(content)
        except (ConfigError, UnicodeError) as exc:
            self._snapshot = content
            self._report_reload_error(str(exc))
            return
        if config == self.config:
            self._snapshot = content
            self._reload_error = None
            return
        error = self._apply_config(config)
        if error:
            self._report_reload_error(error)
            return
        self._snapshot = content
        self._reload_error = None
        print(style.paint(f"reloaded config: {self.config_path}", style.OK), flush=True)
        self.announce()

    def _report_reload_error(self, message: str) -> None:
        if message != self._reload_error:
            print(style.paint(f"config reload failed: {message}; keeping previous configuration", style.WARN),
                  file=sys.stderr, flush=True)
            self._reload_error = message

    def _poll_foreground(self) -> None:
        if not self.config.auto_window:
            self._foreground_match = None
            return
        title = self.connection.foreground_title().lower()
        match = next((index for index, profile in enumerate(self.config.profiles)
                      if profile.window and profile.window.lower() in title), None)
        if match != self._foreground_match:
            self._foreground_match = match
            if match is not None and match != self.profile_index:
                self.hold.stop()
                self.profile_index = match
                self.macro_index = 0
                self.announce()

    def run(self) -> int:
        """Monitor input and periodically reload the selected configuration."""
        self._validate_hotkeys(self.config)
        if not self.dry_run:
            self.connection.check_xtest()
        self.connection.listen()
        self.runner.start()
        self.announce()
        print(style.paint("X11 hotkeys are also delivered to the focused application", style.WARN), flush=True)
        next_check = 0.0
        try:
            while not self._quit:
                now = time.monotonic()
                if now >= next_check:
                    self._poll_config()
                    self._poll_foreground()
                    next_check = now + 0.5
                for event in self.connection.poll(0.05):
                    self.on_event(event)
                    if self._quit:
                        break
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def shutdown(self) -> None:
        """Stop the active macro and release any held inputs."""
        self.hold.stop()
        self.runner.shutdown()

    def _trace(self, step: Step) -> None:
        if step.action == "delay":
            text = f"delay {step.delay_ms:g} ms"
        elif step.action == "move":
            text = f"move {step.dx} x {step.dy}"
        else:
            text = f"{step.action} {step.key if step.key is not None else step.button}"
        print(style.paint(f"  {text}", style.WARN), flush=True)
