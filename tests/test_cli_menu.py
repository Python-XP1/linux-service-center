import contextlib
import copy
import io
import unittest
from unittest.mock import patch

from cli import menu


class ProcessInspectorCliTests(unittest.TestCase):
    def setUp(self):
        # Fail immediately if the inspector path attempts process/service execution.
        for target in (
            "subprocess.run", "subprocess.Popen", "os.system", "os.kill",
            "cli.menu.core_start_service", "cli.menu.core_stop_service",
            "cli.menu.core_restart_service",
        ):
            blocker = patch(target, side_effect=AssertionError("Unexpected execution"))
            blocker.start()
            self.addCleanup(blocker.stop)

    @patch.object(menu, "analyze_query", return_value=[])
    def test_menu_routes_all_supported_query_forms(self, analyze):
        for query in ("123", "python", "python worker.py", "demo.service"):
            with self.subTest(query=query), patch("builtins.input", side_effect=["6", f" {query} ", "0"]):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    menu.CliMenu().run()
                analyze.assert_called_with(query)
                self.assertIn("6) Process Inspector", output.getvalue())
                self.assertIn("No matching processes found.", output.getvalue())
                self.assertIn("Bye.", output.getvalue())

    @patch.object(menu, "analyze_query")
    def test_blank_query_does_not_analyze(self, analyze):
        with patch("builtins.input", return_value="  "), contextlib.redirect_stdout(io.StringIO()) as output:
            menu.CliMenu().show_process_inspector()
        analyze.assert_not_called()
        self.assertIn("No query entered.", output.getvalue())

    @patch.object(menu, "analyze_query")
    def test_grouped_output_labels_commands_without_mutation_or_execution(self, analyze):
        primary = {
            "group_key": "systemd-system:demo.service",
            "process": {"pid": 123, "ppid": 42, "name": "worker",
                        "cmdline": "python worker.py", "exe": "/usr/bin/python3", "cwd": "/srv/demo"},
            "owner_hint": "systemd system service",
            "manager": {"type": "systemd-system", "unit": "demo.service", "slice": "demo.slice",
                        "health": "healthy", "restart_policy": "always", "description": "Managed worker"},
            "confidence": {"score": 90, "signals": ["Detected unit"], "warnings": ["Example warning"]},
            "recovery_advice": {"summary": "Review restart behavior", "details": ["Example detail"],
                                "recommended_order": ["Inspect logs"]},
            "parent_chain": [{"pid": 42, "name": "parent", "cmdline": "launcher"}],
            "suggested_commands": ["systemctl status demo.service", "sudo systemctl stop demo.service"],
            "respawn_test_commands": ["kill 123"],
            "slice_recovery_commands": ["systemctl restart demo.slice"],
        }
        related = {**primary, "process": {"pid": 124, "name": "child", "cmdline": "child worker"}}
        analyze.return_value = [primary, related]
        original = copy.deepcopy(analyze.return_value)
        with patch("builtins.input", return_value="demo"), contextlib.redirect_stdout(io.StringIO()) as output:
            menu.CliMenu().show_process_inspector()
        text = output.getvalue()
        for expected in (
            "Key: systemd-system:demo.service", "Process count: 2", "PIDs: 123, 124",
            "PID: 123", "PPID: 42", "Name: worker", "Command: python worker.py",
            "Exe: /usr/bin/python3", "CWD: /srv/demo", "Owner hint: systemd system service",
            "Type: systemd-system", "Unit: demo.service", "Slice: demo.slice", "Health: Healthy",
            "Restart policy: always", "Description: Managed worker", "Score: 90/100",
            "Signals:", "Detected unit", "Warnings:", "Example warning", "Recovery advisor:",
            "Review restart behavior", "Example detail", "Recommended order:", "1. Inspect logs",
            "Parent chain:", "42 -> parent -> launcher", "Related processes:", "124 -> child -> child worker",
            "[READ-ONLY] systemctl status demo.service", "[ADVANCED] sudo systemctl stop demo.service",
            "[ADVANCED] kill 123", "[ADVANCED] systemctl restart demo.slice",
            "commands are never executed",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertEqual(analyze.return_value, original)
        analyze.assert_called_once_with("demo")

    def test_cli_and_gui_share_command_item_builder(self):
        from diagnostics import process_inspector_adapter as adapter
        self.assertIs(menu.build_command_items, adapter.build_command_items)

    @patch.object(menu, "analyze_query")
    def test_cli_renders_future_command_group_from_shared_items(self, analyze):
        from diagnostics import process_inspector_adapter as adapter
        primary = {"process": {"pid": 123}, "future_commands": ["unknown-command foo"]}
        analyze.return_value = [primary]
        future_item = {
            "command": "unknown-command foo", "category": "future",
            "label": "Future check", "source_key": "future_commands", "requires_advanced": True,
        }
        with patch.object(menu, "build_command_items", return_value=[future_item]) as build, \
                patch("builtins.input", return_value="demo"), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            menu.CliMenu().show_process_inspector()
        build.assert_called_once_with(primary)
        self.assertIn("Future check: [ADVANCED] unknown-command foo", output.getvalue())
        self.assertIn("Suggested commands are never executed automatically.", output.getvalue())
        self.assertEqual(primary["future_commands"], ["unknown-command foo"])
        with patch.object(adapter, "build_command_items", return_value=[future_item]) as build, \
                patch.object(adapter, "analyze_query", return_value=[primary]):
            groups = adapter.analyze_grouped_query("demo")
        build.assert_called_once_with(primary)
        self.assertEqual(groups[0]["primary"]["command_items"], [future_item])


if __name__ == "__main__":
    unittest.main()
