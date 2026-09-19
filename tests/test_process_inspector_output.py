import contextlib
import io
import sys
import unittest
from unittest.mock import patch

from diagnostics import process_inspector as inspector


class ProcessInspectorOutputTests(unittest.TestCase):
    def test_print_list_handles_values_and_empty_lists(self):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            inspector.print_list("Values:", ["one", "two"])
            inspector.print_list("Empty:", [])

        text = output.getvalue()
        self.assertIn("Values:", text)
        self.assertIn("- one", text)
        self.assertIn("- two", text)
        self.assertIn("Empty:", text)
        self.assertIn("- None", text)

    def test_print_group_result_renders_primary_and_related_processes(self):
        primary = {
            "process": {
                "pid": 123,
                "ppid": 1,
                "uid": 1000,
                "name": "demo",
                "cmdline": "python demo.py",
                "exe": "/usr/bin/python3",
                "cwd": "/srv/demo",
                "cgroup": "0::/system.slice/demo.service",
            },
            "owner_hint": "systemd system service",
            "manager": {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
                "description": "Managed by systemd as a system service.",
                "health": "healthy",
                "restart_policy": "no",
                "warning": "",
            },
            "confidence": {
                "score": 90,
                "signals": ["Unit detected."],
                "warnings": [],
            },
            "suggested_commands": ["sudo systemctl status demo.service"],
            "respawn_test_commands": ["systemctl status --no-pager -- demo.service"],
            "slice_recovery_commands": [],
            "recovery_advice": {
                "summary": "No automatic restart expected.",
                "details": ["Unit: demo.service"],
                "recommended_order": ["Inspect status."],
            },
            "parent_chain": [
                {"pid": 123, "name": "demo", "cmdline": "python demo.py"}
            ],
        }
        group = {
            "group_key": "systemd-system:demo.service",
            "primary": primary,
            "process_count": 2,
            "pids": [123, 124],
            "processes": [
                primary["process"],
                {
                    "pid": 124,
                    "name": "worker",
                    "cmdline": "python worker.py",
                },
            ],
        }

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            inspector.print_group_result(group)

        text = output.getvalue()
        self.assertIn("Process group:", text)
        self.assertIn("systemd-system:demo.service", text)
        self.assertIn("PIDs: 123, 124", text)
        self.assertIn("Detected manager:", text)
        self.assertIn("demo.service", text)
        self.assertIn("Related processes:", text)
        self.assertIn("124 -> worker -> python worker.py", text)

    def test_main_handles_usage_no_matches_and_grouped_results(self):
        with patch.object(sys, "argv", ["process_inspector.py"]):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                inspector.main()
            self.assertIn("Usage:", output.getvalue())

        with patch.object(sys, "argv", ["process_inspector.py", "missing"]), \
                patch(
                    "diagnostics.process_analysis.analyze_query",
                    return_value=[],
                ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                inspector.main()
            self.assertIn("No matching processes found.", output.getvalue())

        fake_results = [{"process": {"pid": 123}}]
        fake_groups = [{"group_key": "pid:123"}]
        with patch.object(sys, "argv", ["process_inspector.py", "demo"]), \
                patch(
                    "diagnostics.process_analysis.analyze_query",
                    return_value=fake_results,
                ) as analyze, \
                patch.object(
                    inspector,
                    "group_results",
                    return_value=fake_groups,
                ) as group_results, \
                patch.object(inspector, "print_group_result") as print_group:
            inspector.main()

        analyze.assert_called_once_with("demo")
        group_results.assert_called_once_with(fake_results)
        print_group.assert_called_once_with(fake_groups[0])


if __name__ == "__main__":
    unittest.main()
