import contextlib
import io
import unittest
from unittest.mock import patch

from cli import menu
from models.service_entry import ServiceEntry


class CliServiceParityTests(unittest.TestCase):
    def test_normal_mode_blocks_all_service_writes(self):
        app = menu.CliMenu()
        targets = (
            ("start_service", "core_start_service"),
            ("stop_service", "core_stop_service"),
            ("restart_service", "core_restart_service"),
            ("enable_service", "core_enable_service"),
            ("disable_service", "core_disable_service"),
        )

        for method_name, target_name in targets:
            with self.subTest(method=method_name), patch.object(menu, target_name) as action, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                getattr(app, method_name)()
                action.assert_not_called()
                self.assertIn("Advanced Mode required", output.getvalue())

    @patch.object(menu, "verify_sudo_password", return_value=True)
    @patch.object(menu.getpass, "getpass", return_value="secret")
    @patch.object(menu.time, "monotonic", return_value=100.0)
    def test_advanced_mode_requires_authentication_and_sets_timeout(
        self, monotonic, getpass_mock, verify
    ):
        app = menu.CliMenu()

        with patch("builtins.input", return_value="y"), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.enable_advanced_mode()

        self.assertTrue(app.advanced_mode)
        self.assertEqual(app.advanced_expires_at, 400.0)
        getpass_mock.assert_called_once()
        verify.assert_called_once_with("secret")
        self.assertIn("Advanced Mode enabled", output.getvalue())

    @patch.object(menu, "verify_sudo_password", return_value=False)
    @patch.object(menu.getpass, "getpass", return_value="wrong")
    def test_failed_authentication_keeps_normal_mode(self, getpass_mock, verify):
        app = menu.CliMenu()

        with patch("builtins.input", return_value="y"), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.enable_advanced_mode()

        self.assertFalse(app.advanced_mode)
        self.assertIsNone(app.advanced_expires_at)
        self.assertIn("Permission denied", output.getvalue())

    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(menu, "core_start_service", return_value=(True, "started"))
    def test_advanced_system_action_keeps_confirmation(self, start, monotonic):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch("builtins.input", side_effect=["system", "demo", "y"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.start_service()

        start.assert_called_once_with("system", "demo.service")
        self.assertEqual(app.advanced_expires_at, 400.0)
        self.assertIn("OK", output.getvalue())
        self.assertIn("started", output.getvalue())

    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(menu, "core_enable_service", return_value=(True, "enabled"))
    def test_advanced_user_action_uses_same_backend_without_system_confirmation(
        self, enable, monotonic
    ):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch("builtins.input", side_effect=["user", "demo"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.enable_service()

        enable.assert_called_once_with("user", "demo.service")
        self.assertIn("enabled", output.getvalue())

    @patch.object(menu, "list_service_entries")
    def test_user_service_listing_uses_shared_service_manager(self, list_entries):
        list_entries.return_value = (
            True,
            [
                ServiceEntry(
                    name="Demo User Service",
                    service="demo.service",
                    scope="user",
                    status="active",
                    startup="loaded",
                )
            ],
        )
        app = menu.CliMenu()

        with contextlib.redirect_stdout(io.StringIO()) as output:
            app.show_user_services()

        list_entries.assert_called_once_with("user")
        text = output.getvalue()
        self.assertIn("User services: 1", text)
        self.assertIn("demo.service | active | loaded | Demo User Service", text)

    @patch.object(menu, "core_get_service_logs", return_value=(True, "log line"))
    def test_logs_remain_available_in_normal_mode(self, get_logs):
        app = menu.CliMenu()

        with patch("builtins.input", side_effect=["user", "demo"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.show_service_logs()

        get_logs.assert_called_once_with("user", "demo.service")
        self.assertIn("OK", output.getvalue())
        self.assertIn("log line", output.getvalue())

    @patch.object(menu.time, "monotonic", return_value=60.0)
    def test_advanced_mode_expires_fail_closed(self, monotonic):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 50.0

        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertFalse(app.require_advanced_mode())

        self.assertFalse(app.advanced_mode)
        self.assertIsNone(app.advanced_expires_at)
        self.assertIn("expired due to inactivity", output.getvalue())
        self.assertIn("Advanced Mode required", output.getvalue())


if __name__ == "__main__":
    unittest.main()
