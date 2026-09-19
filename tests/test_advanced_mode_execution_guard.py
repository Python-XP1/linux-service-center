import contextlib
import io
import unittest
from unittest.mock import Mock, patch

from cli import menu
from models.service_entry import ServiceEntry
from ui import application_window


class CliExecutionBoundaryTests(unittest.TestCase):
    @patch.object(menu, "core_stop_service", return_value=(True, "stopped"))
    def test_service_action_rechecks_advanced_mode_after_confirmation(self, stop_service):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch.object(
            menu.time,
            "monotonic",
            side_effect=[100.0, 100.0, 1000.0],
        ), patch(
            "builtins.input",
            side_effect=["system", "demo", "y"],
        ), contextlib.redirect_stdout(io.StringIO()) as output:
            app.stop_service()

        stop_service.assert_not_called()
        self.assertFalse(app.advanced_mode)
        self.assertIn("expired due to inactivity", output.getvalue())

    @patch.object(menu, "add_service_to_config", return_value=True)
    def test_add_saved_service_rechecks_before_config_write(self, add_service):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch.object(
            menu.time,
            "monotonic",
            side_effect=[100.0, 100.0, 1000.0],
        ), patch(
            "builtins.input",
            side_effect=["user", "demo"],
        ), contextlib.redirect_stdout(io.StringIO()):
            app.add_saved_service()

        add_service.assert_not_called()
        self.assertFalse(app.advanced_mode)

    @patch.object(menu, "remove_service_from_config", return_value=True)
    def test_remove_saved_service_rechecks_after_confirmation(self, remove_service):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch.object(
            menu.time,
            "monotonic",
            side_effect=[100.0, 100.0, 1000.0],
        ), patch(
            "builtins.input",
            side_effect=["user", "demo", "y"],
        ), contextlib.redirect_stdout(io.StringIO()):
            app.remove_saved_service()

        remove_service.assert_not_called()
        self.assertFalse(app.advanced_mode)


class GuiAdvancedModeTests(unittest.TestCase):
    def make_app(self):
        return application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )

    def test_gui_sudo_validation_delegates_to_shared_core_helper(self):
        app = self.make_app()

        with patch.object(
            application_window,
            "core_verify_sudo_password",
            return_value=True,
        ) as verify:
            self.assertTrue(app.verify_sudo_password("secret"))

        verify.assert_called_once_with("secret")

    def test_gui_monotonic_deadline_fails_closed_if_tk_callback_is_delayed(self):
        app = self.make_app()
        app.advanced_mode = True
        app.advanced_deadline = 50.0
        app.stop_advanced_timer = Mock()
        app.advanced_timeout = Mock()

        with patch.object(application_window.time, "monotonic", return_value=60.0):
            self.assertFalse(app.is_advanced_mode())

        app.stop_advanced_timer.assert_called_once_with()
        app.advanced_timeout.assert_called_once_with()

    def test_expired_gui_advanced_mode_is_not_revived_by_user_activity(self):
        app = self.make_app()
        app.advanced_mode = True
        app.advanced_deadline = 50.0
        app.stop_advanced_timer = Mock()
        app.advanced_timeout = Mock()
        app.start_advanced_timer = Mock()

        with patch.object(application_window.time, "monotonic", return_value=60.0):
            app.register_user_activity()

        app.stop_advanced_timer.assert_called_once_with()
        app.advanced_timeout.assert_called_once_with()
        app.start_advanced_timer.assert_not_called()

    def test_stale_auth_success_cannot_override_explicit_normal_mode(self):
        app = self.make_app()
        app._auth_generation = 0
        app.advanced_mode = False
        app.advanced_deadline = None
        app.advanced_timer_id = None
        app.safe_mode = Mock()
        app.update_action_button_state = Mock()
        app.start_advanced_timer = Mock()
        app.ask_sudo_password = Mock(return_value="secret")
        app.task_runner = Mock()
        app.task_runner.submit.return_value = True

        with patch.object(
            application_window,
            "get_skip_advanced_warning",
            return_value=True,
        ), patch("ui.main_window.set_mode") as legacy_set_mode:
            app.switch_to_advanced_mode()
            success_callback = app.task_runner.submit.call_args.kwargs["on_success"]

            app.switch_to_normal_mode()
            success_callback(True)

        self.assertFalse(app.advanced_mode)
        self.assertEqual(app.safe_mode.set.call_args.args[0], "normal")
        app.start_advanced_timer.assert_not_called()
        legacy_set_mode.assert_not_called()

    def test_current_auth_success_can_enable_advanced_mode(self):
        app = self.make_app()
        app._auth_generation = 0
        app.advanced_mode = False
        app.safe_mode = Mock()
        app.update_action_button_state = Mock()
        app.start_advanced_timer = Mock()
        app.ask_sudo_password = Mock(return_value="secret")
        app.task_runner = Mock()
        app.task_runner.submit.return_value = True

        with patch.object(
            application_window,
            "get_skip_advanced_warning",
            return_value=True,
        ), patch("ui.main_window.set_mode") as legacy_set_mode:
            app.switch_to_advanced_mode()
            success_callback = app.task_runner.submit.call_args.kwargs["on_success"]
            success_callback(True)

        self.assertTrue(app.advanced_mode)
        app.safe_mode.set.assert_called_with("advanced")
        legacy_set_mode.assert_not_called()
        app.start_advanced_timer.assert_called_once_with()

    def test_service_action_rechecks_immediately_before_backend_mutation(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(side_effect=[True, False])
        app.get_selected_service = Mock(
            return_value=ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="system",
            )
        )
        app.refresh_services = Mock()
        action = Mock(return_value=(True, "stopped"))

        with patch.object(
            application_window.messagebox,
            "askyesno",
            return_value=True,
        ), patch.object(application_window.messagebox, "showinfo"):
            app._run_selected_service_action("stop", action, "Stop service")

        self.assertEqual(app._require_advanced_for_mutation.call_count, 2)
        action.assert_not_called()
        app.refresh_services.assert_not_called()

    def test_add_rechecks_immediately_before_config_mutation(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(return_value=False)

        with patch.object(
            application_window,
            "add_service_to_config",
        ) as add:
            result = app._add_saved_service_target(
                "system",
                "demo.service",
            )

        self.assertIsNone(result)
        app._require_advanced_for_mutation.assert_called_once_with(parent=None)
        add.assert_not_called()

    def test_remove_rechecks_immediately_before_config_mutation(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(side_effect=[True, False])
        app.get_selected_service = Mock(
            return_value=ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="user",
            )
        )
        app.refresh_services = Mock()

        with patch.object(
            application_window.messagebox,
            "askyesno",
            return_value=True,
        ), patch.object(
            application_window,
            "remove_service_from_config",
        ) as remove:
            app.remove_selected_service()

        self.assertEqual(app._require_advanced_for_mutation.call_count, 2)
        remove.assert_not_called()
        app.refresh_services.assert_not_called()


if __name__ == "__main__":
    unittest.main()
