import contextlib
import io
import subprocess
import unittest
from unittest.mock import Mock, patch

from assistant import backend_assistant
from backends import dbus_backend, systemctl_backend
from cli import menu
from core import service_details, service_manager
from core.service_details import ServiceDetails
from models.service_entry import ServiceEntry
from ui import application_window, main_window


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


class SharedDetailBackendTests(unittest.TestCase):
    @patch.object(systemctl_backend.subprocess, "run")
    def test_systemctl_details_use_common_property_contract(self, run):
        run.return_value = subprocess.CompletedProcess(
            [],
            0,
            (
                "Id=demo.service\n"
                "Description=Demo Service\n"
                "LoadState=loaded\n"
                "ActiveState=active\n"
                "SubState=running\n"
                "UnitFileState=enabled\n"
                "FragmentPath=/etc/systemd/user/demo.service\n"
                "MainPID=123\n"
            ),
            "",
        )

        ok, properties = systemctl_backend.get_unit_properties(
            "demo.service",
            "user",
        )

        self.assertTrue(ok)
        self.assertEqual(properties["ActiveState"], "active")
        self.assertEqual(properties["UnitFileState"], "enabled")
        self.assertEqual(properties["MainPID"], "123")
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["systemctl", "--user", "show"])
        self.assertEqual(command[-2:], ["--", "demo.service"])

    def test_dbus_detail_failure_falls_back_to_systemctl(self):
        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "get_unit_properties",
            return_value=(False, "user bus unavailable"),
        ) as dbus_details, patch.object(
            systemctl_backend,
            "get_unit_properties",
            return_value=(True, {"ActiveState": "active"}),
        ) as systemctl_details:
            ok, result = service_manager.get_service_details(
                "user",
                "demo.service",
            )

        self.assertTrue(ok)
        self.assertEqual(result, {"ActiveState": "active"})
        dbus_details.assert_called_once_with("demo.service", "user")
        systemctl_details.assert_called_once_with("demo.service", "user")

    def test_dbus_property_failure_triggers_systemctl_fallback(self):
        manager = Mock()
        manager.GetUnit.return_value = "/org/freedesktop/systemd1/unit/demo_2eservice"

        class BrokenUnit:
            @property
            def Id(self):
                raise RuntimeError("remote property failed")

        bus = Mock()
        bus.get.return_value = BrokenUnit()

        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "get_manager",
            return_value=manager,
        ), patch.object(
            dbus_backend,
            "get_bus",
            return_value=bus,
        ), patch.object(
            systemctl_backend,
            "get_unit_properties",
            return_value=(True, {"ActiveState": "active"}),
        ) as systemctl_details:
            ok, result = service_manager.get_service_details(
                "system",
                "demo.service",
            )

        self.assertTrue(ok)
        self.assertEqual(result, {"ActiveState": "active"})
        systemctl_details.assert_called_once_with("demo.service", "system")

    def test_systemctl_detail_failure_is_not_retried(self):
        with patch.object(
            service_manager,
            "get_backend",
            return_value=systemctl_backend,
        ), patch.object(
            systemctl_backend,
            "get_unit_properties",
            return_value=(False, "not found"),
        ) as details, patch.object(
            dbus_backend,
            "get_unit_properties",
        ) as dbus_details:
            result = service_manager.get_service_details(
                "system",
                "demo.service",
            )

        self.assertEqual(result, (False, "not found"))
        details.assert_called_once_with("demo.service", "system")
        dbus_details.assert_not_called()


class SharedDetailModelTests(unittest.TestCase):
    def make_service(self):
        return ServiceEntry(
            name="Saved Demo",
            service="demo.service",
            scope="user",
            status="inactive",
            startup="disabled",
            uptime="1h",
            url="http://localhost:8080",
            folder="/srv/demo",
            working_directory="/srv/demo",
            venv_path="/srv/demo/.venv",
            python_executable="/srv/demo/.venv/bin/python",
            start_command="python app.py",
        )

    @patch.object(service_details, "get_service_details")
    def test_saved_metadata_and_live_properties_are_merged_once(self, get_details):
        get_details.return_value = (
            True,
            {
                "Description": "Live description",
                "LoadState": "loaded",
                "ActiveState": "active",
                "SubState": "running",
                "UnitFileState": "enabled",
                "FragmentPath": "/home/pi/.config/systemd/user/demo.service",
                "MainPID": "123",
            },
        )

        details = service_details.load_service_details(self.make_service())
        text = service_details.format_service_details(details)

        self.assertTrue(details.live_available)
        self.assertIn("Name: Saved Demo", text)
        self.assertIn("Status: active", text)
        self.assertIn("Startup: enabled", text)
        self.assertIn("URL: http://localhost:8080", text)
        self.assertIn("Load state: loaded", text)
        self.assertIn("Main PID: 123", text)
        get_details.assert_called_once_with("user", "demo.service")

    @patch.object(service_details, "get_service_details")
    def test_live_detail_failure_preserves_saved_metadata_and_error(self, get_details):
        get_details.return_value = (False, "bus unavailable")

        details = service_details.load_service_details(self.make_service())
        text = service_details.format_service_details(details)

        self.assertFalse(details.live_available)
        self.assertIn("Status: inactive", text)
        self.assertIn("Startup: disabled", text)
        self.assertIn("Live details unavailable: bus unavailable", text)


class ApplicationWindowSharedPathTests(unittest.TestCase):
    def make_app(self):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.task_runner = ImmediateTaskRunner()
        return app

    @patch.object(application_window, "filter_services")
    def test_gui_render_delegates_filtering_to_shared_catalog(self, filter_services):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="user",
            status="active",
            startup="enabled",
        )
        filter_services.return_value = [service]

        app = self.make_app()
        app.tree = Mock()
        app.tree.get_children.return_value = ("old-row",)
        app.search_var = Mock()
        app.search_var.get.return_value = "demo"
        app.filter_var = Mock()
        app.filter_var.get.return_value = "user"
        app.services = [service]
        app.favorites = {("user", "demo.service")}
        app.is_favorite = Mock(return_value=True)
        app.get_tag = Mock(return_value="active")

        app.render_services()

        filter_services.assert_called_once_with(
            [service],
            query="demo",
            scope="user",
            status="all",
            favorites={("user", "demo.service")},
        )
        self.assertEqual(app.visible_services, [service])
        app.tree.delete.assert_called_once_with("old-row")
        app.tree.insert.assert_called_once()

    def test_gui_details_use_shared_model_and_formatter(self):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="system",
        )
        details = ServiceDetails(
            fields=(("Service", "demo.service"),),
            live_available=True,
        )

        app = self.make_app()
        app.get_selected_service = Mock(return_value=service)
        app._show_read_only_text_window = Mock()

        with patch.object(
            application_window,
            "load_service_details",
            return_value=details,
        ) as load_details, patch.object(
            application_window,
            "format_service_details",
            return_value="Service: demo.service",
        ) as format_details:
            app.show_service_details()

        load_details.assert_called_once_with(service)
        format_details.assert_called_once_with(details)
        app._show_read_only_text_window.assert_called_once_with(
            "Service Details - demo.service",
            "Service: demo.service",
        )

    def test_gui_logs_use_shared_service_manager(self):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="user",
        )
        app = self.make_app()
        app.get_selected_service = Mock(return_value=service)
        app._show_read_only_text_window = Mock()

        with patch.object(
            application_window,
            "core_get_service_logs",
            return_value=(True, "log line"),
        ) as logs:
            app.show_logs_selected()

        logs.assert_called_once_with("user", "demo.service", lines=80)
        app._show_read_only_text_window.assert_called_once_with(
            "Logs - demo.service",
            "log line",
        )


class CliSharedPathTests(unittest.TestCase):
    def test_cli_details_use_same_shared_model_and_formatter(self):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="user",
        )
        details = ServiceDetails(
            fields=(("Service", "demo.service"),),
            live_available=True,
        )
        app = menu.CliMenu()

        with patch.object(
            app,
            "_ask_catalog_service",
            return_value=service,
        ), patch.object(
            menu,
            "load_service_details",
            return_value=details,
        ) as load_details, patch.object(
            menu,
            "format_service_details",
            return_value="Service: demo.service",
        ) as format_details, contextlib.redirect_stdout(io.StringIO()) as output:
            app.show_service_details()

        load_details.assert_called_once_with(service)
        format_details.assert_called_once_with(details)
        self.assertIn("Service: demo.service", output.getvalue())


class MainWindowBoundaryTests(unittest.TestCase):
    def test_view_base_exposes_only_placeholder_service_hooks(self):
        expected_hooks = {
            "verify_sudo_password",
            "load_favorites",
            "save_favorites",
            "toggle_selected_favorite",
            "add_service_dialog",
            "remove_selected_service",
            "refresh_services",
            "render_services",
            "start_selected",
            "stop_selected",
            "restart_selected",
            "enable_selected",
            "disable_selected",
            "show_logs_selected",
            "show_service_details",
            "update_system_metrics",
        }

        self.assertTrue(expected_hooks.issubset(main_window.MainWindow.__dict__))
        self.assertNotIn("confirm_system_action", main_window.MainWindow.__dict__)

        window = main_window.MainWindow.__new__(main_window.MainWindow)
        for name in expected_hooks:
            method = getattr(window, name)
            if name == "save_favorites":
                args = (set(),)
            elif name == "verify_sudo_password":
                args = ("secret",)
            else:
                args = ()

            with self.subTest(name=name):
                with self.assertRaises(NotImplementedError):
                    method(*args)


class BackendInfoTests(unittest.TestCase):
    @patch.object(backend_assistant, "get_backend", return_value=dbus_backend)
    def test_backend_header_info_uses_one_selector_decision(self, get_backend):
        info = backend_assistant.get_backend_info()

        self.assertEqual(info["active_backend"], "dbus")
        self.assertTrue(info["supports_dbus"])
        get_backend.assert_called_once_with(
            scope="system",
            operation="listing",
        )


if __name__ == "__main__":
    unittest.main()
