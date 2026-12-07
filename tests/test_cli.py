# -*- coding: utf-8 -*-
"""Test portable CLI commands and native backend dispatch."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from fairy.backends import UnsupportedPlatformError, load_backend
from fairy.cli import main


class BackendTests(unittest.TestCase):
    def test_windows_backend_is_selected(self) -> None:
        """Load the Windows implementation when Windows is selected."""
        backend = object()
        with patch("fairy.backends.sys.platform", "win32"):
            with patch("fairy.backends.import_module", return_value=backend) as importer:
                self.assertIs(load_backend(), backend)
        importer.assert_called_once_with(".windows", "fairy.backends")

    def test_linux_backend_is_selected(self) -> None:
        """Load the Linux implementation when Linux is selected."""
        backend = object()
        with patch("fairy.backends.sys.platform", "linux"):
            with patch("fairy.backends.import_module", return_value=backend) as importer:
                self.assertIs(load_backend(), backend)
        importer.assert_called_once_with(".linux", "fairy.backends")

    def test_unimplemented_platforms_explain_dry_run(self) -> None:
        """Unsupported platforms receive a useful preview hint."""
        for platform in ("darwin", "freebsd"):
            with self.subTest(platform=platform):
                with patch("fairy.backends.sys.platform", platform):
                    with self.assertRaisesRegex(UnsupportedPlatformError, "test --dry-run"):
                        load_backend()


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        """Create a short macro that does not require timing delays."""
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.config = Path(self.workspace.name) / "config.json"
        self.config.write_text(json.dumps({
            "profiles": [{"name": "test", "macros": [{
                "name": "click",
                "steps": [["mouse_click", "left"]],
            }]}],
        }), encoding="utf-8")

    def invoke(self, *args: str) -> tuple[int, str, str]:
        """Run a command and capture its output."""
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = main(list(args))
        return result, stdout.getvalue(), stderr.getvalue()

    def test_validate_and_dry_run_do_not_load_backend(self) -> None:
        """Portable commands never load a native input backend."""
        with patch("fairy.cli.load_backend") as loader:
            result, _, _ = self.invoke("validate", "--config", str(self.config))
            self.assertEqual(result, 0)
            result, stdout, _ = self.invoke("test", "1", "--config", str(self.config), "--dry-run")
            self.assertEqual(result, 0)
            self.assertIn("applied 1 steps", stdout)
            loader.assert_not_called()

    def test_init_config_copies_the_template(self) -> None:
        """The generated configuration comes from the shared template."""
        destination = self.config.parent / "generated.json"
        result, _, stderr = self.invoke("init-config", str(destination))
        self.assertEqual((result, stderr), (0, ""))
        template_path = Path(__file__).resolve().parent.parent / "configs" / "template.json"
        self.assertEqual(destination.read_text(encoding="utf-8"), template_path.read_text(encoding="utf-8"))

    def test_init_config_reports_missing_template_without_traceback(self) -> None:
        """A missing template is reported without writing the destination."""
        destination = self.config.parent / "generated.json"
        with patch("fairy.template.TEMPLATE_CONFIG_PATH", self.config.parent / "missing.json"):
            result, _, stderr = self.invoke("init-config", str(destination))
        self.assertEqual(result, 1)
        self.assertIn("cannot read config template", stderr)
        self.assertNotIn("Traceback", stderr)
        self.assertFalse(destination.exists())

    def test_record_dispatches_without_config(self) -> None:
        """Recording uses the native backend and supports a different stop key."""
        record = Mock(return_value=0)
        with patch("fairy.cli.load_backend", return_value=SimpleNamespace(record=record)):
            result, _, stderr = self.invoke("record", "--stop-key", "F11")
        self.assertEqual((result, stderr), (0, ""))
        record.assert_called_once_with(stop_key="f11")

    def test_record_reports_unsupported_platform(self) -> None:
        """Recording explains when there is no native backend."""
        with patch("fairy.cli.load_backend", side_effect=UnsupportedPlatformError("unsupported")):
            result, _, stderr = self.invoke("record")
        self.assertEqual(result, 1)
        self.assertIn("unsupported", stderr)
        self.assertNotIn("Traceback", stderr)

    def test_live_commands_report_unsupported_platform(self) -> None:
        """Live commands return a readable error without a backend."""
        with patch("fairy.cli.load_backend", side_effect=UnsupportedPlatformError("unsupported")):
            for args in (("run",), ("run", "--dry-run"), ("test", "1")):
                with self.subTest(args=args):
                    result, _, stderr = self.invoke(*args, "--config", str(self.config))
                    self.assertEqual(result, 1)
                    self.assertIn("unsupported", stderr)
                    self.assertNotIn("Traceback", stderr)

    def test_live_commands_use_native_backend(self) -> None:
        """Route live playback and the application loop to the backend."""
        injector = Mock()
        run = Mock(return_value=7)
        backend = SimpleNamespace(send_mouse=injector, run=run)
        with patch("fairy.cli.load_backend", return_value=backend):
            result, _, _ = self.invoke("test", "1", "--config", str(self.config))
            self.assertEqual(result, 0)
            self.assertEqual(injector.call_args_list, [call("left", True), call("left", False)])
            result, _, _ = self.invoke("run", "--config", str(self.config), "--dry-run", "--log")
            self.assertEqual(result, 7)
            self.assertEqual(run.call_args.kwargs, {"dry_run": True, "verbose": True, "config_path": self.config})
            self.assertEqual(run.call_args.args[0].profiles[0].macros[0].name, "click")

    def test_live_keyboard_replay_routes_and_traces_keys(self) -> None:
        """Keyboard steps reach the native backend and appear in the trace."""
        self.config.write_text(json.dumps({"profiles": [{"macros": [{
            "steps": [["key_down", "shift"], ["key_up", "shift"]],
        }]}]}), encoding="utf-8")
        backend = SimpleNamespace(send_mouse=Mock(), send_key=Mock())
        with patch("fairy.cli.load_backend", return_value=backend):
            result, stdout, _ = self.invoke("test", "1", "--config", str(self.config), "--log")
        self.assertEqual(result, 0)
        self.assertEqual(backend.send_key.call_args_list, [call("shift", True), call("shift", False)])
        self.assertIn("key_down shift", stdout)
        self.assertIn("key_up shift", stdout)

    def test_keyboard_replay_requires_backend_support(self) -> None:
        """A backend without keyboard input cannot silently skip key steps."""
        self.config.write_text(json.dumps({"profiles": [{"macros": [{
            "steps": [["key_down", "w"], ["key_up", "w"]],
        }]}]}), encoding="utf-8")
        backend = SimpleNamespace(send_mouse=Mock())
        with patch("fairy.cli.load_backend", return_value=backend):
            result, _, stderr = self.invoke("test", "1", "--config", str(self.config))
        self.assertEqual(result, 1)
        self.assertIn("does not support keyboard input", stderr)

    def test_nested_keyboard_replay_requires_backend_support(self) -> None:
        """Keys inside repeated groups are checked without expanding the group."""
        self.config.write_text(json.dumps({"profiles": [{"macros": [{
            "steps": [["loop", 1000000000, [["loop", 2, [["key_down", "w"]]]]]],
        }]}]}), encoding="utf-8")
        backend = SimpleNamespace(send_mouse=Mock())
        with patch("fairy.cli.load_backend", return_value=backend):
            result, _, stderr = self.invoke("test", "1", "--config", str(self.config))
        self.assertEqual(result, 1)
        self.assertIn("does not support keyboard input", stderr)

    def test_nested_keyboard_replay_uses_backend_for_each_iteration(self) -> None:
        """A repeated key sequence reaches the backend in order."""
        self.config.write_text(json.dumps({"profiles": [{"macros": [{
            "steps": [["loop", 2, 0, [["key_down", "w"], ["key_up", "w"]]]],
        }]}]}), encoding="utf-8")
        backend = SimpleNamespace(send_mouse=Mock(), send_key=Mock())
        with patch("fairy.cli.load_backend", return_value=backend):
            result, stdout, _ = self.invoke("test", "1", "--config", str(self.config))
        self.assertEqual(result, 0)
        self.assertEqual(backend.send_key.call_args_list, [call("w", True), call("w", False)] * 2)
        self.assertIn("applied 4 steps", stdout)

    def test_no_command_prints_help(self) -> None:
        """A missing command shows usage instead of raising an exception."""
        result, _, stderr = self.invoke()
        self.assertEqual(result, 2)
        self.assertIn("-m fairy", stderr)


if __name__ == "__main__":
    unittest.main()
