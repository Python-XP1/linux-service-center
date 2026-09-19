import unittest
from unittest.mock import Mock, patch

from core.service_catalog import ServiceCatalog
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


class ApplicationWindowSharedCoreTests(unittest.TestCase):
    @patch.object(application_window, "core_load_favorites")
    def test_gui_load_favorites_delegates_to_shared_core(self, load_favorites):
        load_favorites.return_value = {("user", "demo.service")}
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        self.assertEqual(app.load_favorites(), {("user", "demo.service")})
        load_favorites.assert_called_once_with()

    @patch.object(application_window, "core_save_favorites")
    def test_gui_save_favorites_delegates_to_shared_core(self, save_favorites):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        value = {("system", "demo.service")}
        app.save_favorites(value)
        save_favorites.assert_called_once_with(value)

    @patch.object(application_window, "load_service_catalog")
    def test_gui_refresh_uses_shared_service_catalog(self, load_catalog):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="system",
            status="active",
        )
        load_catalog.return_value = ServiceCatalog(
            services=[service],
            system_available=True,
            user_available=True,
        )
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.services = []
        app.task_runner = ImmediateTaskRunner()
        app.render_services = Mock()
        app.refresh_status_var = Mock()
        app.update_system_metrics = Mock()
        app.refresh_backend_status = Mock()

        app.refresh_services()

        self.assertEqual(app.services, [service])
        app.render_services.assert_called_once_with()
        app.refresh_status_var.set.assert_called_once()
        app.update_system_metrics.assert_called_once_with()
        app.refresh_backend_status.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
