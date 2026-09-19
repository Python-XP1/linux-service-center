import unittest

from core import command_safety as safety
from diagnostics import process_inspector_adapter as adapter


class CentralSafetyTests(unittest.TestCase):
    def test_adapter_uses_same_policy_objects(self):
        for name in (
            "READ_ONLY_SYSTEMCTL_ACTIONS", "DESTRUCTIVE_PROCESS_COMMANDS",
            "SYSTEMCTL_OPTIONS_WITH_VALUE", "split_command", "command_name",
            "systemctl_action", "command_requires_advanced",
        ):
            self.assertIs(getattr(adapter, name), getattr(safety, name))

    def test_complete_read_only_allowlist(self):
        actions = {
            "cat", "get-default", "help", "is-active", "is-enabled", "is-failed",
            "list-dependencies", "list-jobs", "list-sockets", "list-timers",
            "list-unit-files", "list-units", "show", "show-environment", "status",
        }
        self.assertEqual(safety.READ_ONLY_SYSTEMCTL_ACTIONS, actions)
        for executable in ("systemctl", "/usr/bin/systemctl", "/bin/systemctl"):
            for action in actions:
                with self.subTest(executable=executable, action=action):
                    self.assertFalse(safety.command_requires_advanced(f"{executable} {action}"))

    def test_unknown_missing_and_state_changing_actions_fail_closed(self):
        for action in ("", "--user", "future-action", "start", "stop", "restart",
                       "enable", "disable", "daemon-reload", "mask", "kill"):
            with self.subTest(action=action):
                self.assertTrue(safety.command_requires_advanced(f"systemctl {action}"))

    def test_process_commands_and_absolute_paths(self):
        for command in ("kill", "killall", "pkill"):
            for prefix in ("", "/bin/", "/usr/bin/"):
                with self.subTest(command=command, prefix=prefix):
                    self.assertTrue(safety.command_requires_advanced(f"{prefix}{command} 123"))

    def test_value_options_and_equals_options(self):
        for option in safety.SYSTEMCTL_OPTIONS_WITH_VALUE:
            with self.subTest(option=option):
                self.assertFalse(safety.command_requires_advanced(f"systemctl {option} value show"))
                self.assertTrue(safety.command_requires_advanced(f"systemctl {option} value stop"))
                self.assertTrue(safety.command_requires_advanced(f"systemctl {option}"))
        self.assertFalse(safety.command_requires_advanced("systemctl --property=Restart show demo.service"))
        self.assertTrue(safety.command_requires_advanced("systemctl --property=Restart stop demo.service"))
        self.assertFalse(safety.command_requires_advanced("systemctl -- status demo.service"))

    def test_sudo_plain_and_conservative_options(self):
        self.assertFalse(safety.command_requires_advanced("sudo systemctl status demo.service"))
        self.assertFalse(safety.command_requires_advanced("/usr/bin/sudo /bin/systemctl status demo.service"))
        self.assertTrue(safety.command_requires_advanced("sudo"))
        for action in ("status", "stop"):
            self.assertTrue(safety.command_requires_advanced(f"sudo -n systemctl {action} demo.service"))

    def test_malformed_blank_and_ordinary_commands_preserve_behavior(self):
        for command in ('systemctl "stop demo.service', 'systemctl "', 'kill "123'):
            with self.subTest(command=command):
                self.assertTrue(safety.command_requires_advanced(command))
        for command in ("", "   ", "ps -fp 123", "pstree -sp 123", "journalctl -u demo.service"):
            with self.subTest(command=command):
                self.assertFalse(safety.command_requires_advanced(command))

    def test_unknown_executables_and_shell_wrappers_are_advanced(self):
        for command in (
            "rm -rf /tmp/example", "reboot", "shutdown -h now",
            'bash -c "echo hello"', 'sh -c "echo hello"', "unknown-command foo",
            "python arbitrary_script.py", "python3 arbitrary_script.py",
            "python other.py", "python3 /tmp/test.py", "sudo unknown-command foo",
        ):
            with self.subTest(command=command):
                self.assertTrue(safety.command_requires_advanced(command))

    def test_only_specific_diagnostic_forms_are_normal(self):
        for command in (
            "ps -fp 123", "pstree -sp 123", "systemd-cgls", "systemd-cgls --user",
            "sleep 2",
            "sudo journalctl -u demo.service -n 80 --no-pager",
            "journalctl --user -u demo.service -n 80 --no-pager",
        ):
            with self.subTest(command=command):
                self.assertFalse(safety.command_requires_advanced(command))
        for command in (
            "ps --unknown", "pstree --unknown", "systemd-cgls --unknown", "sleep forever",
            "python -c pass", "python -m diagnostics.process_inspector demo",
            "python diagnostics/process_inspector.py demo",
            "python3 diagnostics/process_inspector.py demo",
            'python diagnostics/process_inspector.py "python worker.py"',
            "python diagnostics/process_inspector.py demo extra",
            "python /tmp/diagnostics/process_inspector.py demo",
            "python diagnostics/process_inspector.py", "ps -fp -1",
        ):
            with self.subTest(command=command):
                self.assertTrue(safety.command_requires_advanced(command))

    def test_journalctl_maintenance_and_unknown_options_fail_closed(self):
        for option in (
            "--rotate", "--vacuum-time=1s", "--vacuum-size=1M", "--flush",
            "--sync", "--relinquish-var", "--setup-keys", "--update-catalog",
            "--smart-relinquish-var", "--unknown", "--output=export",
        ):
            for command in (f"journalctl {option}", f"journalctl -u demo.service {option}"):
                with self.subTest(command=command):
                    self.assertTrue(safety.command_requires_advanced(command))
        for command in ("journalctl", "journalctl -u", "journalctl -u --rotate", "journalctl -u demo -n"):
            self.assertTrue(safety.command_requires_advanced(command))

    def test_shell_syntax_and_malformed_read_commands_fail_closed(self):
        for command in (
            "systemctl status demo; reboot", "ps -fp 123 > output",
            "systemctl status demo && reboot", "systemctl status $(reboot)",
            "systemctl status `reboot`", 'journalctl -u "demo',
            'systemctl status "demo', "systemctl status demo\nreboot",
        ):
            with self.subTest(command=command):
                self.assertTrue(safety.command_requires_advanced(command))

    def test_additional_sudo_options_fail_closed(self):
        for option in ("-n", "-u root", "--preserve-env"):
            self.assertTrue(safety.command_requires_advanced(f"sudo {option} systemctl status demo"))


if __name__ == "__main__":
    unittest.main()
