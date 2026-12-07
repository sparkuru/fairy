# -*- coding: utf-8 -*-
"""Command line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable, Optional

from . import style
from .backends import UnsupportedPlatformError, load_backend
from .config import describe, load_config, write_default
from .engine import replay_once
from .model import AppConfig, ConfigError, Macro, Step


class ColoredParser(argparse.ArgumentParser):
    """Argument parser with a colored, grouped help layout."""

    def _format_action_invocation(self, action: argparse.Action) -> str:
        if not action.option_strings:
            (metavar,) = self._metavar_formatter(action, action.dest)(1)
            return metavar
        parts = []
        if action.nargs == 0:
            parts.extend(style.paint(x, style.OK) for x in action.option_strings)
        else:
            args = self._format_args(action, action.dest.upper())
            parts.extend(style.paint(f"{name} {args}", style.OK) for name in action.option_strings)
        return ", ".join(parts)

    def format_help(self) -> str:
        formatter = self._get_formatter()
        if self.description:
            formatter.add_text(style.paint(self.description, style.TITLE))
        formatter.add_usage(self.usage, self._actions, self._mutually_exclusive_groups)
        formatter.add_text(style.paint("\noptions:", style.TITLE))
        for group in self._action_groups:
            formatter.start_section(group.title)
            formatter.add_arguments(group._group_actions)
            formatter.end_section()
        if self.epilog:
            formatter.add_text(self.epilog)
        return formatter.format_help()


def build_parser(prog: str) -> ColoredParser:
    """Build the command tree."""
    parser = ColoredParser(
        prog=prog,
        description="Configurable side-button mouse macros, no vendor software",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "\nexamples:\n"
            f"  {prog} init-config configs/my.json\n"
            f"  {prog} validate --config configs/template.json\n"
            f"  {prog} list --config configs/template.json\n"
            f"  {prog} run --config configs/template.json\n"
            f"  {prog} test 2 --config configs/template.json --dry-run\n"
            f"  {prog} record\n"
            f"  {prog} selftest\n"
        ),
    )
    sub = parser.add_subparsers(dest="command")

    for name, text in (
        ("run", "start the native input monitor and replay macros"),
        ("list", "print profiles, macros and bindings"),
        ("validate", "parse the config and report problems"),
        ("selftest", "check Win32 layouts and step parsing"),
    ):
        sub.add_parser(name, help=style.paint(text, style.OK), description=text)

    init = sub.add_parser("init-config", help=style.paint("write a starter config", style.OK))
    init.add_argument("path", type=Path, help=style.paint("destination JSON path", style.OK))

    test = sub.add_parser("test", help=style.paint("replay one macro and exit", style.OK))
    test.add_argument("index", type=int, help=style.paint("1-based macro index across profiles", style.OK))

    record = sub.add_parser("record", help=style.paint("print keyboard and mouse steps", style.OK))
    record.add_argument("--stop-key", type=str.lower, default="f12", choices=[f"f{i}" for i in range(1, 25)],
                        help=style.paint("function key used to stop recording (default: F12)", style.OK))

    for name in ("run", "list", "validate", "test"):
        sub.choices[name].add_argument("--config", type=Path, required=True,
                                       help=style.paint("config JSON path", style.OK))
        sub.choices[name].add_argument("--dry-run", action="store_true",
                                       help=style.paint("never send input events", style.OK))
        sub.choices[name].add_argument("--log", action="store_true",
                                       help=style.paint("trace every step", style.OK))
    return parser


def load_or_fail(path: Path) -> Optional[AppConfig]:
    """Load a config, printing a readable error instead of a traceback."""
    try:
        return load_config(path)
    except ConfigError as exc:
        print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
        return None


def flatten(config: AppConfig) -> list[Macro]:
    """All macros across profiles, in display order."""
    return [macro for profile in config.profiles for macro in profile.macros]


def _requires_keyboard(steps: Iterable[Step]) -> bool:
    """Check nested groups without expanding their repetition counts."""
    for step in steps:
        if step.action in ("key_down", "key_up"):
            return True
        if step.action == "loop" and _requires_keyboard(step.steps):
            return True
    return False


def _trace_step(step: Step) -> None:
    """Print one step while replaying from the CLI."""
    if step.action == "delay":
        print(f"  delay {step.delay_ms:g} ms")
    elif step.action == "move":
        print(f"  move {step.dx} x {step.dy}")
    else:
        print(f"  {step.action} {step.key if step.key is not None else step.button}")


def run_selftest() -> int:
    """Check structure sizes and macro parsing without touching the device."""
    checks = []
    if sys.platform == "win32":
        sizes = load_backend().structure_sizes()
        wide = sizes["pointer"] == 8
        expected = {
            "INPUT": 40 if wide else 28,
            "MOUSEINPUT": 32 if wide else 24,
            "KEYBDINPUT": 24 if wide else 16,
            "MSLLHOOKSTRUCT": 32 if wide else 24,
        }
        checks = [(f"sizeof({name})", sizes[name], value) for name, value in expected.items()]
    else:
        print(style.paint("skip Win32 layout checks on this platform", style.WARN))
    try:
        parsed = Step.parse(["delay", 25])
        step_ok = parsed.action == "delay" and parsed.delay_ms == 25
    except ConfigError:
        step_ok = False
    checks.append(("step parsing", 1 if step_ok else 0, 1))
    try:
        moved = Step.parse(["move", -12, 0])
        move_ok = moved.action == "move" and moved.dx == -12 and moved.dy == 0
    except ConfigError:
        move_ok = False
    checks.append(("move parsing", 1 if move_ok else 0, 1))
    try:
        repeated = Step.parse(["loop", 2, 5, [["mouse_click", "left"]]])
        loop_ok = repeated.count == 2 and repeated.interval_ms == 5 and len(repeated.steps) == 1
    except ConfigError:
        loop_ok = False
    checks.append(("loop parsing", 1 if loop_ok else 0, 1))
    rejected = 0
    invalid = (
        ["delay"],
        ["mouse_down", "wheel"],
        ["wait", 10],
        ["move", 1],
        ["move", "a", 0],
        ["move", 1, 20000],
    )
    for bad in invalid:
        try:
            Step.parse(bad)
        except ConfigError:
            rejected += 1
    checks.append(("invalid steps rejected", rejected, len(invalid)))

    failed = 0
    for label, actual, want in checks:
        ok = actual == want
        print(f"{'ok  ' if ok else 'FAIL'} {label}: {actual}")
        failed += 0 if ok else 1
    print(f"platform: {'windows' if sys.platform == 'win32' else sys.platform}")
    return 0 if failed == 0 else 1


def main(argv: Optional[list[str]] = None) -> int:
    """Dispatch one command."""
    parser = build_parser(f"{Path(sys.executable).name} -m fairy")
    args = parser.parse_args(argv)
    command = args.command

    if command is None:
        parser.print_help(sys.stderr)
        return 2

    if command == "init-config":
        try:
            write_default(args.path)
        except ConfigError as exc:
            print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
            return 1
        print(f"wrote {args.path}")
        return 0
    if command == "selftest":
        return run_selftest()
    if command == "record":
        try:
            return load_backend().record(stop_key=args.stop_key)
        except (UnsupportedPlatformError, OSError, RuntimeError) as exc:
            print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
            return 1

    config = load_or_fail(args.config)
    if config is None:
        return 1

    if command == "validate":
        print(style.paint("config ok", style.OK))
        return 0
    if command == "list":
        for line in describe(config):
            print(line)
        return 0
    if command == "test":
        macros = flatten(config)
        if not 1 <= args.index <= len(macros):
            print(style.paint(f"macro index must be 1..{len(macros)}", style.ERROR), file=sys.stderr)
            return 1
        macro = macros[args.index - 1]
        injector = None
        key_injector = None
        mover = None
        if not args.dry_run:
            try:
                backend = load_backend()
            except UnsupportedPlatformError as exc:
                print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
                return 1
            injector = backend.send_mouse
            key_injector = getattr(backend, "send_key", None)
            if key_injector is None and _requires_keyboard(macro.steps):
                print(style.paint("Error: backend does not support keyboard input", style.ERROR), file=sys.stderr)
                return 1
            mover = getattr(backend, "send_move", None)
        trace = None
        if args.log:
            trace = _trace_step
        print(f"replay {macro.name}: {len(macro.steps)} configured steps, loop={macro.loop}, hold={macro.hold}")
        try:
            applied = replay_once(macro, inject=injector, inject_key=key_injector, move=mover, on_step=trace,
                                  timeout=3.0 if macro.loop else 30.0)
        except (OSError, RuntimeError, ValueError) as exc:
            print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
            return 1
        print(f"applied {applied} steps")
        return 0

    try:
        backend = load_backend()
    except UnsupportedPlatformError as exc:
        print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
        return 1
    try:
        return backend.run(config, dry_run=args.dry_run, verbose=args.log, config_path=args.config)
    except (OSError, RuntimeError, ValueError, ConfigError) as exc:
        print(style.paint(f"Error: {exc}", style.ERROR), file=sys.stderr)
        return 1
