# -*- coding: utf-8 -*-
"""Application wiring: config, hook, hotkeys, runner and message pump."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
import time
from pathlib import Path
from typing import Optional

from ... import style
from ...config import parse_config
from ...engine import MacroRunner, Replayer
from ...hold import HoldController
from .hook import MouseHook
from .hotkeys import (
    DEFAULT_HOTKEYS,
    SLOT_FIRE,
    SLOT_NEXT_MACRO,
    SLOT_NEXT_PROFILE,
    SLOT_QUIT,
    HotkeyRegistry,
    vk_from_name,
)
from ...model import AppConfig, ConfigError, Macro, Profile, Step
from .win32 import (
    PM_REMOVE,
    WM_HOTKEY,
    WM_QUIT,
    begin_timer_precision,
    end_timer_precision,
    foreground_title,
    send_key,
    send_mouse,
    send_move_relative,
    user32,
)


def _hotkey_mapping(config: AppConfig) -> dict[int, str]:
    """Build the effective hotkey assignments for a configuration."""
    return {
        SLOT_NEXT_MACRO: config.hotkey("next_macro", DEFAULT_HOTKEYS[SLOT_NEXT_MACRO]),
        SLOT_FIRE: config.hotkey("fire", DEFAULT_HOTKEYS[SLOT_FIRE]),
        SLOT_NEXT_PROFILE: config.hotkey("next_profile", DEFAULT_HOTKEYS[SLOT_NEXT_PROFILE]),
        SLOT_QUIT: config.hotkey("quit", DEFAULT_HOTKEYS[SLOT_QUIT]),
    }


def _matching_index(names: list[str], name: str, previous: int) -> int:
    """Keep a matching selection when a configuration is reordered."""
    if previous < len(names) and names[previous] == name:
        return previous
    return next((index for index, candidate in enumerate(names) if candidate == name), 0)


class App:
    """Runs the macro layer until F12, Ctrl+C or a WM_QUIT."""

    def __init__(
        self, config: AppConfig, dry_run: bool = False, verbose: bool = False,
        config_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.dry_run = dry_run
        self.verbose = verbose
        self.profile_index = 0
        self.macro_index = 0
        self._quit = False
        self.config_path = config_path.absolute() if config_path is not None else None
        self._config_snapshot: Optional[bytes] = None
        self._config_unavailable = False
        self._retry_reload_at = 0.0
        self._reload_error: Optional[str] = None
        self._foreground_match: Optional[int] = None
        self._registry_started = False

        injector = None if dry_run else send_mouse
        key_injector = None if dry_run else send_key
        mover = None if dry_run else send_move_relative
        on_step = self._trace if verbose else None
        self.runner = MacroRunner(Replayer(inject=injector, inject_key=key_injector, on_step=on_step, move=mover))
        self.hold = HoldController(self.runner)
        self.hook = MouseHook(self.on_press, self.on_release)
        self.registry = HotkeyRegistry(_hotkey_mapping(config))

    @property
    def profile(self) -> Profile:
        """Currently selected profile."""
        return self.config.profiles[self.profile_index]

    @property
    def macro(self) -> Macro:
        """Currently selected macro inside the profile."""
        return self.profile.macros[self.macro_index % len(self.profile.macros)]

    def announce(self) -> None:
        """Print the active selection, which is the only feedback on a console."""
        suffix = " (hold)" if self.macro.hold else ""
        print(style.paint(f"[{self.profile.name}] {self.macro.name}{suffix}", style.OK), flush=True)

    def next_macro(self) -> None:
        """Advance the macro cursor inside the current profile."""
        self.hold.stop()
        self.macro_index = (self.macro_index + 1) % len(self.profile.macros)
        self.announce()

    def next_profile(self) -> None:
        """Advance to the next profile and reset the macro cursor."""
        self.hold.stop()
        self.profile_index = (self.profile_index + 1) % len(self.config.profiles)
        self.macro_index = 0
        self.announce()

    def switch_to(self, index: int) -> None:
        """Select a profile by index, used by the window watcher."""
        self.hold.stop()
        self.profile_index = index
        self.macro_index = 0
        self.announce()

    def _replace_hotkeys(self, mapping: dict[int, str]) -> Optional[str]:
        """Try new hotkeys on the message thread, restoring the previous set on failure."""
        previous = self.registry
        previous_slots = previous.registered_slots
        previous.unregister_all()
        candidate = HotkeyRegistry(mapping)
        expected = {slot for slot, name in mapping.items() if name}
        try:
            registered = set(candidate.register_all())
        except Exception as exc:
            registered = None
            reason = f"hotkey registration failed: {exc}"
        else:
            reason = "one or more new hotkeys could not be registered"
        if registered == expected:
            self.registry = candidate
            return None
        try:
            candidate.unregister_all()
            restored = set(previous.register_all())
        except Exception as exc:
            return f"{reason}; could not restore previous hotkeys: {exc}"
        if not previous_slots.issubset(restored):
            return f"{reason}; some previous hotkeys could not be restored"
        return reason

    def _apply_config(self, config: AppConfig) -> Optional[str]:
        """Stop the current task and replace the configuration after validation."""
        old_keys = _hotkey_mapping(self.config)
        new_keys = _hotkey_mapping(config)
        if new_keys != old_keys:
            try:
                for name in new_keys.values():
                    if name:
                        vk_from_name(name)
            except ValueError as exc:
                return str(exc)

        profile_name, macro_name = self.profile.name, self.macro.name
        self.hold.stop()
        self.runner.stop()
        if not self.runner.wait(timeout=2.0):
            return "the running macro did not stop"
        if new_keys != old_keys:
            if self._registry_started:
                error = self._replace_hotkeys(new_keys)
                if error is not None:
                    return error
            else:
                self.registry = HotkeyRegistry(new_keys)

        profile_index = _matching_index([profile.name for profile in config.profiles], profile_name, self.profile_index)
        profile = config.profiles[profile_index]
        macro_index = _matching_index([macro.name for macro in profile.macros], macro_name, self.macro_index)
        self.config = config
        self.profile_index = profile_index
        self.macro_index = macro_index
        self._foreground_match = None
        return None

    def _report_reload_error(self, message: str) -> None:
        if message != self._reload_error:
            print(style.paint(f"config reload failed: {message}; keeping previous configuration", style.WARN),
                  file=sys.stderr, flush=True)
            self._reload_error = message

    def _poll_config(self, now: float) -> None:
        """Reload a changed file snapshot without disturbing the last valid configuration."""
        if self.config_path is None:
            return
        try:
            content = self.config_path.read_bytes()
        except OSError as exc:
            self._config_unavailable = True
            self._report_reload_error(str(exc))
            return
        if self._config_unavailable:
            self._config_unavailable = False
            self._config_snapshot = None
        if content == self._config_snapshot and (not self._retry_reload_at or now < self._retry_reload_at):
            return
        try:
            config = parse_config(content.decode("utf-8-sig"))
        except (ConfigError, UnicodeError) as exc:
            self._config_snapshot = content
            self._retry_reload_at = 0.0
            self._report_reload_error(str(exc))
            return
        if config == self.config:
            self._config_snapshot = content
            self._retry_reload_at = 0.0
            self._reload_error = None
            return
        error = self._apply_config(config)
        self._config_snapshot = content
        if error is not None:
            self._retry_reload_at = now + 2.0
            self._report_reload_error(error)
            return
        self._retry_reload_at = 0.0
        self._reload_error = None
        print(style.paint(f"reloaded config: {self.config_path}", style.OK), flush=True)
        self.announce()

    def _poll_foreground(self) -> None:
        """Apply the active configuration's foreground-window matching rules."""
        if not self.config.auto_window:
            self._foreground_match = None
            return
        title = foreground_title().lower()
        match = next((index for index, profile in enumerate(self.config.profiles)
                      if profile.window and profile.window.lower() in title), None)
        if match != self._foreground_match:
            self._foreground_match = match
            if match is not None and match != self.profile_index:
                self.switch_to(match)

    def on_press(self, button: str) -> None:
        """Route one physical side-button press."""
        if button == self.config.switch_button:
            if len(self.config.profiles) > 1:
                self.next_profile()
            else:
                self.next_macro()
            return
        if button == self.config.fire_button:
            if self.macro.hold:
                # Press starts, release stops; a repeated press is ignored.
                if self.hold.start(self.macro):
                    print(style.paint(f"hold {self.macro.name}", style.WARN), flush=True)
                return
            queued = self.runner.submit(self.macro)
            if not queued:
                print(style.paint("stop", style.WARN), flush=True)

    def on_release(self, button: str) -> None:
        """Cancel the hold task as soon as the fire button comes back up."""
        if button == self.config.fire_button:
            self.hold.stop()

    def on_hotkey(self, slot: int) -> None:
        """Route one global hotkey."""
        if slot == SLOT_NEXT_MACRO:
            self.next_macro()
        elif slot == SLOT_FIRE:
            if self.macro.hold:
                self.hold.toggle(self.macro)
            else:
                self.runner.submit(self.macro)
        elif slot == SLOT_NEXT_PROFILE:
            self.next_profile()
        elif slot == SLOT_QUIT:
            self._quit = True

    def run(self) -> int:
        """Install everything and pump messages until exit."""
        precise_timer = begin_timer_precision()
        self.runner.start()
        self.hook.install()
        registered = self.registry.register_all()
        self._registry_started = True
        self.announce()
        keys = ", ".join(self.registry.name_for(slot) or "-" for slot in registered) or "none"
        print(style.paint(f"hotkeys: {keys}; quit key: {self.registry.name_for(SLOT_QUIT)}", style.WARN), flush=True)
        try:
            msg = wintypes.MSG()
            next_config_check = 0.0
            next_foreground_check = 0.0
            while not self._quit:
                now = time.monotonic()
                if now >= next_config_check:
                    self._poll_config(now)
                    next_config_check = now + 0.5
                if now >= next_foreground_check:
                    self._poll_foreground()
                    next_foreground_check = now + 0.5
                if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_QUIT:
                        break
                    if msg.message == WM_HOTKEY:
                        self.on_hotkey(int(msg.wParam))
                        continue
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                else:
                    time.sleep(0.005)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
            if precise_timer:
                end_timer_precision()
        return 0

    def shutdown(self) -> None:
        """Cancel any hold task, release the hook and stop the worker."""
        self.hold.stop()
        self.registry.unregister_all()
        self._registry_started = False
        self.hook.uninstall()
        self.runner.shutdown()

    def _trace(self, step: Step) -> None:
        if step.action == "delay":
            print(style.paint(f"  delay {step.delay_ms:g} ms", style.WARN), flush=True)
            return
        if step.action == "move":
            print(style.paint(f"  move {step.dx} x {step.dy}", style.WARN), flush=True)
            return
        print(style.paint(f"  {step.action} {step.key if step.key is not None else step.button}", style.WARN), flush=True)
