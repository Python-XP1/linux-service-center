import unittest
from unittest.mock import patch

from diagnostics.process_inspector_adapter import (
    analyze_grouped_query,
    build_command_items,
    command_requires_advanced,
)


class CommandSafetyTests(unittest.TestCase):
    def test_read_only_commands_do_not_require_advanced_mode(self):
        commands = [
            "ps -fp 123",
            "pstree -sp 123",
            "sudo systemctl status demo.service",
            "sudo journalctl -u demo.service -n 80 --no-pager",
            "systemctl --user list-units --all",
            "systemctl --user --no-pager status demo.service",
            "systemctl show demo.service --property=Restart --value",
            "systemctl --property Restart show demo.service",
            "/usr/bin/systemctl is-active demo.service",
            "/usr/bin/systemctl list-unit-files",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(command_requires_advanced(command))

    def test_all_explicit_read_only_systemctl_actions_are_allowed(self):
        actions = [
            "cat",
            "get-default",
            "help",
            "is-active",
            "is-enabled",
            "is-failed",
            "list-dependencies",
            "list-jobs",
            "list-sockets",
            "list-timers",
            "list-unit-files",
            "list-units",
            "show",
            "show-environment",
            "status",
        ]
        for action in actions:
            with self.subTest(action=action):
                self.assertFalse(command_requires_advanced(f"systemctl --user {action}"))

    def test_destructive_commands_require_advanced_mode(self):
        commands = [
            "kill 123",
            "killall demo",
            "pkill demo",
            "/usr/bin/kill 123",
            "sudo systemctl stop demo.service",
            "sudo systemctl disable demo.service",
            "systemctl --user stop demo.service",
            "/usr/bin/systemctl restart demo.service",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command_requires_advanced(command))

    def test_state_changing_systemctl_actions_fail_closed(self):
        actions = [
            "clean",
            "daemon-reexec",
            "daemon-reload",
            "disable",
            "edit",
            "enable",
            "freeze",
            "isolate",
            "kill",
            "link",
            "mask",
            "preset",
            "reenable",
            "reload",
            "reload-or-restart",
            "reset-failed",
            "restart",
            "revert",
            "set-default",
            "set-environment",
            "set-property",
            "start",
            "stop",
            "thaw",
            "try-reload-or-restart",
            "try-restart",
            "unmask",
            "unset-environment",
        ]
        for action in actions:
            with self.subTest(action=action):
                self.assertTrue(
                    command_requires_advanced(f"systemctl --user {action} demo.service")
                )

    def test_unknown_or_missing_systemctl_action_requires_advanced_mode(self):
        commands = [
            "systemctl",
            "systemctl --user",
            "systemctl future-action demo.service",
            "systemctl --future-option future-value status demo.service",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command_requires_advanced(command))

    def test_systemctl_options_with_values_do_not_hide_action(self):
        read_only = [
            "systemctl --host remote.example status demo.service",
            "systemctl -H remote.example show demo.service",
            "systemctl --machine demo list-units",
            "systemctl -M demo list-unit-files",
            "systemctl --root /tmp/root status demo.service",
            "systemctl --type service list-units",
            "systemctl -t service list-units",
        ]
        destructive = [
            "systemctl --host remote.example stop demo.service",
            "systemctl -H remote.example restart demo.service",
            "systemctl --machine demo start demo.service",
            "systemctl --root /tmp/root enable demo.service",
        ]
        for command in read_only:
            with self.subTest(command=command):
                self.assertFalse(command_requires_advanced(command))
        for command in destructive:
            with self.subTest(command=command):
                self.assertTrue(command_requires_advanced(command))

    def test_sudo_with_options_is_conservatively_advanced(self):
        commands = [
            "sudo",
            "sudo -n systemctl status demo.service",
            "sudo -u root systemctl status demo.service",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command_requires_advanced(command))

    def test_blank_and_non_systemctl_commands_remain_non_advanced(self):
        commands = [
            "",
            "   ",
            "sleep 2",
            "journalctl -u demo.service",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(command_requires_advanced(command))

    def test_python_inspector_command_requires_advanced_mode(self):
        commands = [
            "python diagnostics/process_inspector.py demo",
            "python3 diagnostics/process_inspector.py demo",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command_requires_advanced(command))

    def test_malformed_command_is_still_classified_safely(self):
        self.assertTrue(command_requires_advanced('systemctl "stop demo.service'))


class CommandItemTests(unittest.TestCase):
    def test_build_command_items_keeps_category_label_order_and_safety(self):
        result = {
            "suggested_commands": [
                "systemctl status demo.service",
                "systemctl stop demo.service",
            ],
            "respawn_test_commands": ["systemctl show demo.service"],
            "slice_recovery_commands": ["systemctl restart demo.slice"],
        }

        items = build_command_items(result)

        self.assertEqual(
            [(item["category"], item["label"]) for item in items],
            [
                ("suggested", "Suggested command"),
                ("suggested", "Suggested command"),
                ("respawn-test", "Respawn test"),
                ("slice-recovery", "Slice recovery"),
            ],
        )
        self.assertEqual(
            [item["requires_advanced"] for item in items],
            [False, True, False, True],
        )

    def test_build_command_items_tolerates_missing_command_groups(self):
        self.assertEqual(build_command_items({}), [])


class GroupedAnalysisTests(unittest.TestCase):
    @patch("diagnostics.process_inspector_adapter.analyze_query")
    @patch("diagnostics.process_inspector_adapter.group_results")
    def test_grouped_results_receive_structured_command_items(
        self,
        group_results_mock,
        analyze_mock,
    ):
        analyze_mock.return_value = [{"process": {"pid": 123}}]
        group_results_mock.return_value = [
            {
                "group_key": "systemd-system:demo.service",
                "primary": {
                    "suggested_commands": [
                        "sudo systemctl status demo.service",
                        "sudo systemctl stop demo.service",
                    ],
                    "respawn_test_commands": [],
                    "slice_recovery_commands": [],
                },
                "process_count": 1,
                "pids": [123],
                "processes": [{"pid": 123}],
            }
        ]

        groups = analyze_grouped_query("demo")
        items = groups[0]["primary"]["command_items"]

        self.assertEqual(len(items), 2)
        self.assertFalse(items[0]["requires_advanced"])
        self.assertTrue(items[1]["requires_advanced"])
        analyze_mock.assert_called_once_with("demo")
        group_results_mock.assert_called_once_with(analyze_mock.return_value)

    @patch("diagnostics.process_inspector_adapter.analyze_query", return_value=[])
    @patch("diagnostics.process_inspector_adapter.group_results", return_value=[])
    def test_grouped_analysis_handles_empty_results(self, group_results_mock, analyze_mock):
        self.assertEqual(analyze_grouped_query("missing"), [])
        analyze_mock.assert_called_once_with("missing")
        group_results_mock.assert_called_once_with([])


if __name__ == "__main__":
    unittest.main()
