import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ui import application_window, main_window


class StartupPersistenceTests(unittest.TestCase):
    def test_application_init_does_not_read_persistence_synchronously(self):
        with (
            patch.object(application_window.MainWindow, "__init__", return_value=None),
            patch.object(application_window, "get_skip_advanced_warning") as get_skip,
            patch.object(
                application_window.ApplicationWindow,
                "_load_initial_persistence_async",
            ) as load_initial,
            patch.object(
                application_window.ApplicationWindow,
                "refresh_backend_status",
            ),
            patch.object(
                application_window.ApplicationWindow,
                "_install_header_logo",
            ),
            patch.object(
                application_window.ApplicationWindow,
                "_reflow_action_bar",
            ),
            patch.object(
                application_window.ApplicationWindow,
                "_install_application_menu",
            ),
        ):
            application_window.ApplicationWindow()

        get_skip.assert_not_called()
        load_initial.assert_called_once_with()

    def test_initial_persistence_work_is_submitted_before_execution(self):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.task_runner = Mock()
        app.render_services = Mock()
        submitted = {}

        def fake_submit(func, **kwargs):
            submitted["func"] = func
            submitted.update(kwargs)
            return True

        app.task_runner.submit.side_effect = fake_submit

        with (
            patch.object(
                application_window,
                "get_skip_advanced_warning",
                return_value=True,
            ) as get_skip,
            patch.object(
                application_window,
                "core_load_favorites",
                return_value={("user", "demo.service")},
            ) as load_favorites,
        ):
            self.assertTrue(app._load_initial_persistence_async())
            get_skip.assert_not_called()
            load_favorites.assert_not_called()

            result = submitted["func"]()

        self.assertEqual(result, (True, {("user", "demo.service")}))
        submitted["on_success"](result)
        self.assertTrue(app._skip_advanced_warning)
        self.assertEqual(app.favorites, {("user", "demo.service")})
        app.render_services.assert_called_once_with()


class AddDialogLifecycleTests(unittest.TestCase):
    def test_closed_dialog_success_refreshes_without_touching_dead_widget(self):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.refresh_services = Mock()
        dialog = Mock()
        dialog.winfo_exists.return_value = False
        result = SimpleNamespace(
            success=True,
            changed=True,
            reason="added",
            error="",
        )

        with patch.object(application_window.messagebox, "showinfo") as showinfo:
            app._finish_add_service(dialog, result)

        dialog.destroy.assert_not_called()
        app.refresh_services.assert_called_once_with()
        showinfo.assert_called_once_with(
            "Service added",
            "Service saved successfully.",
        )


class AutoRefreshStartupTests(unittest.TestCase):
    def test_initial_schedule_can_skip_duplicate_immediate_refresh(self):
        window = main_window.MainWindow.__new__(main_window.MainWindow)
        window.auto_refresh_enabled = Mock()
        window.auto_refresh_enabled.get.return_value = True
        window.refresh_services = Mock()
        window.root = Mock()
        window.auto_refresh_interval_ms = 10000

        window.schedule_auto_refresh(refresh_now=False)

        window.refresh_services.assert_not_called()
        window.root.after.assert_called_once_with(
            10000,
            window.schedule_auto_refresh,
        )


if __name__ == "__main__":
    unittest.main()
