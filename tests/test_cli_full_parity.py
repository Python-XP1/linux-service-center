import contextlib
import io
import unittest
from unittest.mock import patch

from cli import menu
from core.config_loader import ConfigMutationResult
from core.service_catalog import ServiceCatalog
from models.service_entry import ServiceEntry


class CliFullParityTests(unittest.TestCase):
    def make_service(self):
        return ServiceEntry(
            name="Demo Service",
            service="demo.service",
            scope="user",
            status="active",
            startup="loaded",
            uptime="1h",
            url="http://localhost:8080",
            folder="/srv/demo",
            working_directory="/srv/demo",
            venv_path="/srv/demo/.venv",
            python_executable="/srv/demo/.venv/bin/python",
            start_command="python app.py",
        )

    def advanced_app(self):
        app = menu.CliMenu()
        app.advanced_mode = True
        app.advanced_expires_at = 999999999.0
        return app

    @patch.object(menu, "add_service_to_config")
    @patch.object(menu, "remove_service_from_config")
    def test_saved_service_changes_are_blocked_in_normal_mode(self, remove, add):
        app = menu.CliMenu()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            app.add_saved_service()
            app.remove_saved_service()
        add.assert_not_called()
        remove.assert_not_called()
        self.assertEqual(output.getvalue().count("Advanced Mode required"), 2)

    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(
        menu,
        "add_service_to_config",
        return_value=ConfigMutationResult(True, True, "added"),
    )
    def test_add_saved_service_uses_shared_config_loader(self, add, monotonic):
        app = self.advanced_app()
        with patch("builtins.input", side_effect=["user", "demo"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.add_saved_service()
        add.assert_called_once_with("user", "demo.service")
        self.assertIn("Saved service added", output.getvalue())

    @patch.object(menu.time, "monotonic", return_value=100.0)
    @patch.object(
        menu,
        "remove_service_from_config",
        return_value=ConfigMutationResult(True, True, "removed"),
    )
    def test_remove_saved_service_confirms_and_does_not_touch_real_unit(self, remove, monotonic):
        app = self.advanced_app()
        with patch("builtins.input", side_effect=["user", "demo", "y"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.remove_saved_service()
        remove.assert_called_once_with("user", "demo.service")
        self.assertIn("real systemd service was not changed", output.getvalue())

    @patch.object(menu, "load_favorites", return_value=set())
    @patch.object(menu, "load_service_catalog")
    def test_search_filter_uses_shared_catalog_filter(self, load_catalog, load_favorites):
        service = self.make_service()
        load_catalog.return_value = ServiceCatalog([service], True, user_available=True)
        app = menu.CliMenu()
        with patch("builtins.input", side_effect=["demo", "user", "active"]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.search_services()
        text = output.getvalue()
        self.assertIn("Matching services: 1", text)
        self.assertIn("demo.service", text)

    @patch.object(
        menu,
        "format_service_details",
        return_value=(
            "Service: demo.service\n"
            "Status: active\n"
            "URL: http://localhost:8080\n"
            "Folder: /srv/demo\n"
            "Working directory: /srv/demo\n"
            "Start command: python app.py"
        ),
    )
    @patch.object(menu, "load_service_details")
    def test_service_details_use_shared_detail_model(
        self,
        load_details,
        format_details,
    ):
        service = self.make_service()
        details = object()
        load_details.return_value = details
        app = menu.CliMenu()

        with patch.object(app, "_ask_catalog_service", return_value=service), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.show_service_details()

        load_details.assert_called_once_with(service)
        format_details.assert_called_once_with(details)
        text = output.getvalue()
        for expected in (
            "Service: demo.service",
            "Status: active",
            "URL: http://localhost:8080",
            "Folder: /srv/demo",
            "Working directory: /srv/demo",
            "Start command: python app.py",
        ):
            self.assertIn(expected, text)

    @patch.object(
        menu,
        "toggle_saved_favorite",
        return_value=({("user", "demo.service")}, True),
    )
    def test_toggle_favorite_uses_atomic_shared_store(self, toggle_saved):
        service = self.make_service()
        app = menu.CliMenu()
        with patch.object(app, "_ask_catalog_service", return_value=service), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.toggle_favorite_service()
        toggle_saved.assert_called_once_with("user", "demo.service")
        self.assertIn("Added to favorites", output.getvalue())

    @patch.object(
        menu,
        "get_system_metrics",
        return_value={
            "temperature": "42 °C",
            "disk_free": "20 GB",
            "memory_available": "2 Gi",
            "cpu_load": "10%",
        },
    )
    def test_system_metrics_use_shared_diagnostics(self, metrics):
        app = menu.CliMenu()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            app.show_system_metrics()
        self.assertIn("42 °C", output.getvalue())
        self.assertIn("20 GB", output.getvalue())
        metrics.assert_called_once_with()

    @patch.object(menu.webbrowser, "open", return_value=True)
    def test_open_url_uses_service_url(self, open_url):
        service = self.make_service()
        app = menu.CliMenu()
        with patch.object(app, "_ask_catalog_service", return_value=service), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            app.open_service_url()
        open_url.assert_called_once_with("http://localhost:8080")
        self.assertIn("Opened", output.getvalue())

    @patch.object(menu, "load_favorites", return_value=set())
    @patch.object(menu, "load_service_catalog")
    @patch.object(menu.time, "sleep", side_effect=KeyboardInterrupt)
    def test_auto_refresh_is_read_only_and_stops_on_ctrl_c(
        self, sleep, load_catalog, load_favorites
    ):
        load_catalog.return_value = ServiceCatalog(
            [self.make_service()], True, user_available=True
        )
        app = menu.CliMenu()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            app.watch_services()
        self.assertIn("Auto-refresh stopped", output.getvalue())
        sleep.assert_called_once_with(10)


if __name__ == "__main__":
    unittest.main()
