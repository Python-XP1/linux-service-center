import unittest

from core import command_safety as safety


class CommandSafetyM7Tests(unittest.TestCase):
    def test_unknown_systemctl_options_fail_closed_before_action(self):
        commands = [
            "systemctl --future-option status demo.service",
            "systemctl --future-option=value status demo.service",
            "systemctl -Z status demo.service",
            "sudo systemctl --future-option status demo.service",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(
                    safety.command_requires_advanced(command)
                )

    def test_unknown_systemctl_options_fail_closed_after_action(self):
        commands = [
            "systemctl status demo.service --future-option",
            "systemctl status --future-option=value demo.service",
            "systemctl show demo.service -Z",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(
                    safety.command_requires_advanced(command)
                )

    def test_known_systemctl_options_remain_read_only(self):
        commands = [
            "systemctl --user status demo.service",
            "systemctl --no-pager status demo.service",
            "systemctl status --no-pager -- demo.service",
            "systemctl --property Restart show demo.service",
            "systemctl show demo.service --property=Restart --value",
            "systemctl --type=service list-units --all",
            "systemctl --root /tmp/root status demo.service",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(
                    safety.command_requires_advanced(command)
                )

    def test_arbitrary_executable_paths_fail_closed(self):
        commands = [
            "/tmp/systemctl status demo.service",
            "./systemctl status demo.service",
            "/opt/tools/systemctl status demo.service",
            "/tmp/journalctl -u demo.service",
            "/tmp/ps -fp 123",
            "/tmp/pstree -sp 123",
            "/tmp/systemd-cgls",
            "/tmp/sleep 2",
            "/tmp/sudo systemctl status demo.service",
            "sudo /tmp/systemctl status demo.service",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(
                    safety.command_requires_advanced(command)
                )

    def test_known_system_absolute_paths_remain_supported(self):
        commands = [
            "/usr/bin/systemctl status demo.service",
            "/bin/systemctl status demo.service",
            "/usr/bin/ps -fp 123",
            "/usr/bin/pstree -sp 123",
            "/usr/bin/journalctl -u demo.service",
            "/usr/bin/systemd-cgls --user",
            "/usr/bin/sleep 2",
            "/usr/bin/sudo /usr/bin/systemctl status demo.service",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(
                    safety.command_requires_advanced(command)
                )

    def test_python_execution_is_never_labelled_normal(self):
        commands = [
            "python diagnostics/process_inspector.py demo",
            "python3 diagnostics/process_inspector.py demo",
            "/usr/bin/python diagnostics/process_inspector.py demo",
            "/usr/bin/python3 diagnostics/process_inspector.py demo",
        ]

        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(
                    safety.command_requires_advanced(command)
                )

    def test_explicit_option_terminator_keeps_read_only_unit_argument_safe(self):
        self.assertFalse(
            safety.command_requires_advanced(
                "systemctl status -- --looks-like-an-option.service"
            )
        )


if __name__ == "__main__":
    unittest.main()
