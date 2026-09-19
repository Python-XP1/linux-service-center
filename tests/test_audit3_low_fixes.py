import contextlib
import io
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cli import app as cli_app
from cli import menu as cli_menu
from core import app_paths, config_loader, service_catalog
from core.url_safety import validated_service_url
from diagnostics import process_inspector as inspector
from models.service_entry import ServiceEntry
from ui import main_window


class ApplicationTaskPathTests(unittest.TestCase):
    def test_missing_runner_never_executes_task_synchronously(self):
        from ui import application_window

        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        work = Mock()

        self.assertFalse(app._submit_ui_task(work))
        work.assert_not_called()


class ConfigMutationContractTests(unittest.TestCase):
    def test_duplicate_and_storage_error_are_distinct_results(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "services.json"
            path.write_text(
                '[{"scope": "system", "service": "demo.service"}]',
                encoding="utf-8",
            )

            with patch.object(config_loader, "CONFIG_FILE", path):
                duplicate = config_loader.add_service_to_config(
                    "system",
                    "demo.service",
                )

            self.assertTrue(duplicate.success)
            self.assertFalse(duplicate.changed)
            self.assertEqual(duplicate.reason, "already-exists")
            self.assertFalse(bool(duplicate))

            path.write_text("{broken", encoding="utf-8")
            with patch.object(config_loader, "CONFIG_FILE", path):
                failure = config_loader.add_service_to_config(
                    "system",
                    "other.service",
                )

            self.assertFalse(failure.success)
            self.assertFalse(failure.changed)
            self.assertEqual(failure.reason, "storage-error")
            self.assertTrue(failure.error)


class SharedAnalyzerDelegationTests(unittest.TestCase):
    def test_legacy_inspector_entry_delegates_to_shared_analyzer(self):
        expected = [{"process": {"pid": 1}}]

        with patch(
            "diagnostics.process_analysis.analyze_query",
            return_value=expected,
        ) as shared:
            result = inspector.analyze_query("demo")

        self.assertIs(result, expected)
        shared.assert_called_once_with("demo")


class CliExitTests(unittest.TestCase):
    def test_cli_eof_exits_cleanly(self):
        instance = Mock()
        instance.run.side_effect = EOFError

        with patch.object(cli_app, "CliMenu", return_value=instance), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli_app.main(), 0)

    def test_cli_keyboard_interrupt_exits_cleanly(self):
        instance = Mock()
        instance.run.side_effect = KeyboardInterrupt

        with patch.object(cli_app, "CliMenu", return_value=instance), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli_app.main(), 0)


class ReadOnlyScopeTests(unittest.TestCase):
    def test_invalid_find_service_scope_does_not_fall_back_to_system(self):
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="system",
        )

        self.assertIsNone(
            service_catalog.find_service(
                [service],
                "definitely-invalid",
                "demo",
            )
        )


class ServiceUrlTests(unittest.TestCase):
    def test_only_http_and_https_urls_are_supported(self):
        self.assertEqual(
            validated_service_url("https://example.com/path"),
            "https://example.com/path",
        )
        self.assertEqual(
            validated_service_url("http://localhost:8080"),
            "http://localhost:8080",
        )

        for value in (
            "file:///tmp/demo",
            "javascript:alert(1)",
            "ftp://example.com/file",
            "example.com/no-scheme",
            "https://",
            "http://example.com:bad",
        ):
            with self.subTest(value=value):
                self.assertEqual(validated_service_url(value), "")

    def test_cli_rejects_non_web_service_url(self):
        app = cli_menu.CliMenu()
        service = ServiceEntry(
            name="Demo",
            service="demo.service",
            scope="user",
            url="file:///tmp/demo",
        )

        with patch.object(
            app,
            "_ask_catalog_service",
            return_value=service,
        ), patch.object(
            cli_menu.webbrowser,
            "open",
        ) as open_url, contextlib.redirect_stdout(io.StringIO()) as output:
            app.open_service_url()

        open_url.assert_not_called()
        self.assertIn("Only HTTP and HTTPS", output.getvalue())

    def test_gui_rejects_non_web_service_url(self):
        window = main_window.MainWindow.__new__(main_window.MainWindow)
        window.get_selected_service = Mock(
            return_value=ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="system",
                url="file:///tmp/demo",
            )
        )

        with patch.object(
            main_window.webbrowser,
            "open",
        ) as open_url, patch.object(
            main_window.messagebox,
            "showwarning",
        ) as warning:
            window.open_selected_url()

        open_url.assert_not_called()
        warning.assert_called_once()
        self.assertIn("HTTP and HTTPS", warning.call_args.args[1])


class XdgHomeFallbackTests(unittest.TestCase):
    def test_relative_home_falls_back_to_absolute_account_home(self):
        with patch.dict(
            os.environ,
            {
                "HOME": "relative/home",
                "XDG_CONFIG_HOME": "relative/config",
            },
            clear=False,
        ), patch.object(
            app_paths.os,
            "getuid",
            return_value=1000,
        ), patch.object(
            app_paths.pwd,
            "getpwuid",
            return_value=SimpleNamespace(pw_dir="/home/demo"),
        ):
            path = app_paths.get_config_dir()

        self.assertTrue(path.is_absolute())
        self.assertEqual(
            path,
            Path("/home/demo/.config/linux-service-center"),
        )


class MainWindowCloseTests(unittest.TestCase):
    def test_main_close_closes_diagnostics_before_destroying_root(self):
        window = main_window.MainWindow.__new__(main_window.MainWindow)
        window.diagnostics_window = Mock()
        window.task_runner = Mock()
        window.root = Mock()

        window.close()

        window.diagnostics_window.close.assert_called_once_with()
        window.task_runner.close.assert_called_once_with()
        window.root.destroy.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
