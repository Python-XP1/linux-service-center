import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backends import systemctl_backend
from cli import menu
from core import config_loader, service_manager
from core.service_target import validate_service_target
from models.service_entry import ServiceEntry
from ui import application_window


class ImmediateTaskRunner:
    def submit(self, func, **kwargs):
        try:
            value = func()
        except Exception as error:
            callback = kwargs.get("on_error")
            if callback is not None:
                callback(error)
        else:
            callback = kwargs.get("on_success")
            if callback is not None:
                callback(value)
        return True


class ServiceTargetValidationTests(unittest.TestCase):
    def test_valid_target_is_normalized_without_changing_identity(self):
        target = validate_service_target(" SYSTEM ", "demo.service")

        self.assertEqual(target.scope, "system")
        self.assertEqual(target.service, "demo.service")

    def test_config_convenience_can_append_service_suffix(self):
        target = validate_service_target(
            "user",
            "demo",
            append_service_suffix=True,
        )

        self.assertEqual(target.scope, "user")
        self.assertEqual(target.service, "demo.service")

    def test_invalid_scope_is_rejected_instead_of_becoming_system(self):
        with self.assertRaisesRegex(ValueError, "system.*user"):
            validate_service_target("usr", "demo.service")

    def test_wildcards_paths_options_whitespace_and_wrong_suffix_are_rejected(self):
        invalid_names = (
            "*.service",
            "demo?.service",
            "demo[1].service",
            "-demo.service",
            "/tmp/demo.service",
            "demo service.service",
            "demo.timer",
        )

        for service in invalid_names:
            with self.subTest(service=service):
                with self.assertRaises(ValueError):
                    validate_service_target("system", service)


class SystemctlTargetBoundaryTests(unittest.TestCase):
    def test_command_uses_option_terminator_for_one_validated_unit(self):
        self.assertEqual(
            systemctl_backend.build_systemctl_command(
                "system",
                "stop",
                "demo.service",
            ),
            ["sudo", "-n", "systemctl", "stop", "--", "demo.service"],
        )
        self.assertEqual(
            systemctl_backend.build_systemctl_command(
                "user",
                "restart",
                "demo.service",
            ),
            ["systemctl", "--user", "restart", "--", "demo.service"],
        )

    def test_invalid_scope_never_reaches_subprocess(self):
        with patch.object(systemctl_backend.subprocess, "run") as run:
            ok, message = systemctl_backend.stop_service("usr", "demo.service")

        self.assertFalse(ok)
        self.assertIn("Invalid service target", message)
        run.assert_not_called()

    def test_wildcard_never_reaches_subprocess(self):
        with patch.object(systemctl_backend.subprocess, "run") as run:
            ok, message = systemctl_backend.stop_service("system", "*.service")

        self.assertFalse(ok)
        self.assertIn("wildcard", message)
        run.assert_not_called()

    def test_service_manager_rejects_invalid_target_before_backend_selection(self):
        with patch.object(service_manager, "get_backend") as get_backend:
            ok, message = service_manager.restart_service("usr", "demo.service")

        self.assertFalse(ok)
        self.assertIn("Invalid service target", message)
        get_backend.assert_not_called()


class SavedServiceTargetTests(unittest.TestCase):
    def test_invalid_saved_targets_are_not_loaded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "services.json"
            config_file.write_text(
                json.dumps(
                    [
                        {"scope": "system", "service": "demo"},
                        {"scope": "usr", "service": "wrong.service"},
                        {"scope": "system", "service": "*.service"},
                    ]
                ),
                encoding="utf-8",
            )

            with patch.object(config_loader, "CONFIG_FILE", config_file):
                services = config_loader.load_services()

        self.assertEqual(len(services), 1)
        self.assertEqual(services[0].scope, "system")
        self.assertEqual(services[0].service, "demo.service")

    def test_legacy_suffixless_saved_target_is_not_duplicated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "services.json"
            config_file.write_text(
                json.dumps([{"scope": "system", "service": "demo"}]),
                encoding="utf-8",
            )

            with patch.object(config_loader, "CONFIG_FILE", config_file):
                self.assertFalse(
                    config_loader.add_service_to_config("system", "demo.service")
                )
                data = json.loads(config_file.read_text(encoding="utf-8"))

        self.assertEqual(data, [{"scope": "system", "service": "demo"}])

    def test_invalid_target_is_not_written_to_saved_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "services.json"
            config_file.write_text("[]", encoding="utf-8")

            with patch.object(config_loader, "CONFIG_FILE", config_file):
                self.assertFalse(
                    config_loader.add_service_to_config("usr", "demo.service")
                )
                self.assertFalse(
                    config_loader.add_service_to_config("system", "*.service")
                )
                data = json.loads(config_file.read_text(encoding="utf-8"))

        self.assertEqual(data, [])


class CliTargetValidationTests(unittest.TestCase):
    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(menu, "core_stop_service", return_value=(True, "stopped"))
    def test_invalid_scope_cannot_bypass_system_confirmation(
        self,
        stop_service,
        monotonic,
    ):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch("builtins.input", side_effect=["usr", "demo"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.stop_service()

        stop_service.assert_not_called()
        self.assertIn("Invalid service target", output.getvalue())

    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(menu, "core_stop_service", return_value=(True, "stopped"))
    def test_wildcard_target_is_blocked_before_confirmation(
        self,
        stop_service,
        monotonic,
    ):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 200.0

        with patch("builtins.input", side_effect=["system", "*.service"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.stop_service()

        stop_service.assert_not_called()
        self.assertIn("wildcard", output.getvalue())


class GuiTargetValidationTests(unittest.TestCase):
    def make_app(self, service):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.is_advanced_mode = Mock(return_value=True)
        app.get_selected_service = Mock(return_value=service)
        app.refresh_services = Mock()
        app.task_runner = ImmediateTaskRunner()
        return app

    def test_invalid_scope_is_blocked_before_confirmation_or_action(self):
        app = self.make_app(
            ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="usr",
            )
        )
        action = Mock(return_value=(True, "stopped"))

        with patch.object(application_window.messagebox, "showerror") as showerror, \
                patch.object(application_window.messagebox, "askyesno") as askyesno:
            app._run_selected_service_action("stop", action, "Stop service")

        action.assert_not_called()
        askyesno.assert_not_called()
        showerror.assert_called_once()
        app.refresh_services.assert_not_called()

    def test_confirmed_system_action_executes_exact_validated_target(self):
        app = self.make_app(
            ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="system",
            )
        )
        action = Mock(return_value=(True, "stopped"))

        with patch.object(
            application_window.messagebox,
            "askyesno",
            return_value=True,
        ) as askyesno, patch.object(
            application_window.messagebox,
            "showinfo",
        ):
            app._run_selected_service_action("stop", action, "Stop service")

        askyesno.assert_called_once()
        action.assert_called_once_with("system", "demo.service")
        app.refresh_services.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
