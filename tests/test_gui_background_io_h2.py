import subprocess
import threading
import time
import unittest
from unittest.mock import Mock, patch

from backends import systemctl_backend
from diagnostics import system_info
from models.service_entry import ServiceEntry
from ui import application_window, background_tasks, diagnostics_window, main_window


class FakeRoot:
    def __init__(self):
        self.callbacks = []
        self.cancelled = []

    def after(self, delay_ms, callback):
        token = f"after-{len(self.callbacks) + 1}"
        self.callbacks.append((token, delay_ms, callback))
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)


class UiTaskRunnerTests(unittest.TestCase):
    def wait_for_queue(self, runner, timeout=1.0):
        deadline = time.time() + timeout
        while runner._results.empty() and time.time() < deadline:
            time.sleep(0.005)
        self.assertFalse(runner._results.empty(), "background worker did not finish")

    def test_worker_runs_off_main_thread_and_callback_runs_on_polling_thread(self):
        root = FakeRoot()
        runner = background_tasks.UiTaskRunner(root, poll_interval_ms=1000)
        main_thread = threading.get_ident()
        worker_started = threading.Event()
        callback_threads = []
        worker_threads = []

        def work():
            worker_threads.append(threading.get_ident())
            worker_started.set()
            return "done"

        self.assertTrue(
            runner.submit(
                work,
                on_success=lambda _value: callback_threads.append(
                    threading.get_ident()
                ),
                key="demo",
            )
        )
        self.assertTrue(worker_started.wait(1.0))
        self.wait_for_queue(runner)

        runner._poll()

        self.assertNotEqual(worker_threads[0], main_thread)
        self.assertEqual(callback_threads, [main_thread])
        self.assertFalse(runner.is_active("demo"))
        runner.close()

    def test_unique_key_prevents_duplicate_background_operation(self):
        root = FakeRoot()
        runner = background_tasks.UiTaskRunner(root, poll_interval_ms=1000)
        release = threading.Event()
        started = threading.Event()

        def work():
            started.set()
            release.wait(1.0)
            return True

        self.assertTrue(runner.submit(work, key="refresh"))
        self.assertTrue(started.wait(1.0))
        self.assertFalse(runner.submit(lambda: True, key="refresh"))

        release.set()
        self.wait_for_queue(runner)
        runner._poll()
        self.assertFalse(runner.is_active("refresh"))
        runner.close()

    def test_timed_out_worker_keeps_key_but_other_capacity_remains_available(self):
        root = FakeRoot()
        runner = background_tasks.UiTaskRunner(
            root,
            poll_interval_ms=1000,
            max_workers=2,
        )
        release = threading.Event()
        started = threading.Event()

        def blocked_refresh():
            started.set()
            release.wait(1.0)
            return "late"

        with patch.object(
            background_tasks.time,
            "monotonic",
            side_effect=[10.0, 20.0],
        ):
            self.assertTrue(
                runner.submit(
                    blocked_refresh,
                    key="service-refresh",
                    timeout_seconds=5,
                )
            )
            self.assertTrue(started.wait(1.0))
            runner._poll()

        self.assertTrue(runner.is_active("service-refresh"))
        self.assertFalse(
            runner.submit(lambda: "duplicate", key="service-refresh")
        )
        self.assertTrue(runner.submit(lambda: "other", key="service-details"))

        release.set()
        deadline = time.time() + 1.0
        while (
            runner.is_active("service-refresh")
            and time.time() < deadline
        ):
            runner._poll()
            time.sleep(0.005)

        self.assertFalse(runner.is_active("service-refresh"))
        runner.close()

    def test_read_only_timeout_discards_late_result(self):
        root = FakeRoot()
        runner = background_tasks.UiTaskRunner(root, poll_interval_ms=1000)
        release = threading.Event()
        success = Mock()
        timeout_callback = Mock()

        with patch.object(
            background_tasks.time,
            "monotonic",
            side_effect=[10.0, 20.0],
        ):
            self.assertTrue(
                runner.submit(
                    lambda: (release.wait(1.0), "late")[1],
                    on_success=success,
                    on_timeout=timeout_callback,
                    key="read",
                    timeout_seconds=5,
                )
            )
            runner._poll()

        timeout_callback.assert_called_once_with()
        success.assert_not_called()
        self.assertTrue(runner.is_active("read"))
        self.assertFalse(runner.submit(lambda: "duplicate", key="read"))

        release.set()
        self.wait_for_queue(runner)
        runner._poll()
        success.assert_not_called()
        self.assertFalse(runner.is_active("read"))
        runner.close()


class GuiBackgroundIoTests(unittest.TestCase):
    def make_app(self):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.task_runner = Mock()
        app.task_runner.submit.return_value = True
        return app

    def test_refresh_schedules_catalog_load_instead_of_running_it_inline(self):
        app = self.make_app()

        with patch.object(application_window, "load_service_catalog") as load_catalog:
            self.assertTrue(app.refresh_services())

        load_catalog.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertIs(submit.args[0], load_catalog)
        self.assertEqual(submit.kwargs["key"], "service-refresh")
        self.assertEqual(
            submit.kwargs["timeout_seconds"],
            application_window.UI_CATALOG_TIMEOUT_SECONDS,
        )

    def test_service_mutation_is_submitted_without_inline_execution(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(return_value=True)
        app.get_selected_service = Mock(
            return_value=ServiceEntry(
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
        ):
            app._run_selected_service_action("stop", action, "Stop service")

        action.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertEqual(submit.kwargs["key"], "service-mutation")
        self.assertNotIn("timeout_seconds", submit.kwargs)

    def test_sudo_validation_is_submitted_in_background(self):
        app = self.make_app()
        app.advanced_mode = False
        app.safe_mode = Mock()
        app.update_action_button_state = Mock()
        app.ask_sudo_password = Mock(return_value="secret")

        with patch.object(
            application_window,
            "get_skip_advanced_warning",
            return_value=True,
        ), patch.object(
            application_window,
            "core_verify_sudo_password",
            return_value=True,
        ) as verify:
            app.switch_to_advanced_mode()

        verify.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertEqual(submit.kwargs["key"], "sudo-auth")
        self.assertEqual(
            submit.kwargs["timeout_seconds"],
            application_window.UI_AUTH_TIMEOUT_SECONDS,
        )

    def test_favorite_persistence_is_submitted_instead_of_running_inline(self):
        app = self.make_app()
        app.get_selected_service = Mock(
            return_value=ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="user",
            )
        )
        app.favorites = set()
        app.render_services = Mock()

        with patch.object(
            application_window,
            "core_toggle_saved_favorite",
            return_value=({("user", "demo.service")}, True),
        ) as toggle:
            self.assertTrue(app.toggle_selected_favorite())

        toggle.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertEqual(submit.kwargs["key"], "favorites-write")

        submit.kwargs["on_success"](({("user", "demo.service")}, True))
        self.assertEqual(app.favorites, {("user", "demo.service")})
        app.render_services.assert_called_once_with()

    def test_add_saved_service_write_is_submitted_in_background(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(return_value=True)
        completed = Mock()

        with patch.object(
            application_window,
            "add_service_to_config",
            return_value=True,
        ) as add:
            self.assertTrue(
                app._add_saved_service_target(
                    "user",
                    "demo",
                    on_complete=completed,
                )
            )

        add.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertEqual(submit.kwargs["key"], "saved-service-write")
        submit.kwargs["on_success"](True)
        completed.assert_called_once_with(True)

    def test_remove_saved_service_write_is_submitted_in_background(self):
        app = self.make_app()
        app._require_advanced_for_mutation = Mock(side_effect=[True, True])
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
            return_value=True,
        ) as remove:
            self.assertTrue(app.remove_selected_service())

        remove.assert_not_called()
        submit = app.task_runner.submit.call_args
        self.assertEqual(submit.kwargs["key"], "saved-service-write")

    def test_system_overview_is_submitted_instead_of_running_inline(self):
        window = diagnostics_window.DiagnosticsWindow.__new__(
            diagnostics_window.DiagnosticsWindow
        )
        window.system_task_runner = Mock()
        window.system_task_runner.submit.return_value = True
        window.system_text = Mock()
        window._set_text = Mock()

        with patch.object(
            diagnostics_window,
            "get_system_diagnostics",
            return_value="diagnostics",
        ) as diagnostics:
            self.assertTrue(window.refresh_system_overview())

        diagnostics.assert_not_called()
        submit = window.system_task_runner.submit.call_args
        self.assertIs(submit.args[0], diagnostics)
        self.assertEqual(submit.kwargs["key"], "system-overview")
        self.assertEqual(
            submit.kwargs["timeout_seconds"],
            diagnostics_window.SYSTEM_OVERVIEW_TIMEOUT_SECONDS,
        )

    def test_auto_refresh_reschedules_even_if_refresh_raises(self):
        window = main_window.MainWindow.__new__(main_window.MainWindow)
        window.auto_refresh_enabled = Mock()
        window.auto_refresh_enabled.get.return_value = True
        window.refresh_services = Mock(side_effect=RuntimeError("boom"))
        window.root = Mock()
        window.auto_refresh_interval_ms = 10000

        with self.assertRaisesRegex(RuntimeError, "boom"):
            window.schedule_auto_refresh()

        window.root.after.assert_called_once_with(
            10000,
            window.schedule_auto_refresh,
        )


class BackendTimeoutTests(unittest.TestCase):
    def test_system_mutation_uses_noninteractive_sudo(self):
        self.assertEqual(
            systemctl_backend.build_systemctl_command(
                "system",
                "stop",
                "demo.service",
            ),
            ["sudo", "-n", "systemctl", "stop", "--", "demo.service"],
        )

    def test_mutation_timeout_reports_unknown_outcome_without_retry(self):
        with patch.object(
            systemctl_backend,
            "_run_capture",
            side_effect=subprocess.TimeoutExpired(
                cmd=["sudo", "-n", "systemctl"],
                timeout=systemctl_backend.SYSTEMCTL_ACTION_TIMEOUT_SECONDS,
            ),
        ) as run:
            ok, message = systemctl_backend.stop_service(
                "system",
                "demo.service",
            )

        self.assertFalse(ok)
        self.assertIn("outcome is unknown", message)
        self.assertIn("Refresh", message)
        run.assert_called_once()

    def test_read_timeout_is_bounded_and_reported(self):
        with patch.object(
            systemctl_backend,
            "_run_capture",
            side_effect=subprocess.TimeoutExpired(
                cmd=["systemctl"],
                timeout=systemctl_backend.SYSTEMCTL_READ_TIMEOUT_SECONDS,
            ),
        ):
            ok, message = systemctl_backend.list_services("system")

        self.assertFalse(ok)
        self.assertIn("timed out", message)

    def test_system_info_command_timeout_returns_diagnostic_value(self):
        with patch.object(
            system_info.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(
                cmd=["nproc"],
                timeout=system_info.COMMAND_TIMEOUT_SECONDS,
            ),
        ) as run:
            value = system_info.run_command(["nproc"])

        self.assertEqual(value, "Command timed out.")
        run.assert_called_once_with(
            ["nproc"],
            text=True,
            capture_output=True,
            timeout=system_info.COMMAND_TIMEOUT_SECONDS,
        )


if __name__ == "__main__":
    unittest.main()
