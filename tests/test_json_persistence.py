import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import app_settings, config_loader, favorites, json_store
from ui import application_window
from models.service_entry import ServiceEntry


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


class JsonStoreAtomicityTests(unittest.TestCase):
    def test_atomic_write_keeps_original_when_replace_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data.json"
            path.write_text('{"old": true}\n', encoding="utf-8")

            with patch.object(
                json_store.os,
                "replace",
                side_effect=OSError("replace failed"),
            ):
                with self.assertRaises(OSError):
                    json_store.atomic_write_json(path, {"new": True})

            self.assertEqual(
                path.read_text(encoding="utf-8"),
                '{"old": true}\n',
            )
            self.assertEqual(
                list(path.parent.glob(f".{path.name}.*.tmp")),
                [],
            )

    def test_lock_wait_times_out_instead_of_blocking_forever(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data.json"

            with patch.object(
                json_store.fcntl,
                "flock",
                side_effect=BlockingIOError("busy"),
            ), patch.object(
                json_store.time,
                "monotonic",
                side_effect=[10.0, 20.0],
            ), patch.object(
                json_store.time,
                "sleep",
            ) as sleep:
                with self.assertRaises(json_store.JsonStoreBusyError):
                    with json_store.exclusive_json_lock(path):
                        self.fail("busy lock unexpectedly acquired")

            sleep.assert_not_called()

    def test_written_json_and_lock_files_are_private(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data.json"

            json_store.replace_json_document(path, {"value": 1}, dict)

            self.assertEqual(
                stat.S_IMODE(path.stat().st_mode),
                0o600,
            )
            lock_path = path.with_name(f".{path.name}.lock")
            self.assertEqual(
                stat.S_IMODE(lock_path.stat().st_mode),
                0o600,
            )


class ConfigPersistenceTests(unittest.TestCase):
    def test_invalid_json_is_preserved_and_mutations_fail_closed(self):
        for content in ("{broken", "null"):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmpdir:
                    path = Path(tmpdir) / "services.json"
                    path.write_text(content, encoding="utf-8")

                    with patch.object(config_loader, "CONFIG_FILE", path):
                        self.assertEqual(config_loader.load_services(), [])
                        self.assertFalse(
                            config_loader.add_service_to_config(
                                "system",
                                "demo.service",
                            )
                        )
                        self.assertFalse(
                            config_loader.remove_service_from_config(
                                "system",
                                "demo.service",
                            )
                        )

                    self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_non_dict_service_items_and_wrong_field_types_are_ignored_safely(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "services.json"
            path.write_text(
                json.dumps(
                    [
                        None,
                        "not-an-object",
                        {
                            "scope": "system",
                            "service": "demo.service",
                            "name": 123,
                            "url": ["wrong"],
                        },
                    ]
                ),
                encoding="utf-8",
            )

            with patch.object(config_loader, "CONFIG_FILE", path):
                services = config_loader.load_services()

        self.assertEqual(len(services), 1)
        self.assertEqual(services[0].service, "demo.service")
        self.assertEqual(services[0].name, "")
        self.assertEqual(services[0].url, "")


class SettingsPersistenceTests(unittest.TestCase):
    def test_null_or_broken_settings_return_defaults_without_overwrite(self):
        for content in ("{broken", "null"):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmpdir:
                    path = Path(tmpdir) / "settings.json"
                    path.write_text(content, encoding="utf-8")

                    with patch.object(app_settings, "SETTINGS_FILE", path):
                        self.assertEqual(
                            app_settings.load_settings(),
                            app_settings.DEFAULT_SETTINGS,
                        )
                        self.assertFalse(app_settings.set_mode("advanced"))

                    self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_parseable_settings_schema_is_normalized(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "mode": 123,
                        "skip_advanced_warning": "yes",
                        "future_key": "kept",
                    }
                ),
                encoding="utf-8",
            )

            with patch.object(app_settings, "SETTINGS_FILE", path):
                settings = app_settings.load_settings()

            self.assertEqual(settings["mode"], "normal")
            self.assertFalse(settings["skip_advanced_warning"])
            self.assertEqual(settings["future_key"], "kept")


class FavoritesPersistenceTests(unittest.TestCase):
    def test_null_or_broken_favorites_return_empty_without_overwrite(self):
        for content in ("{broken", "null"):
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmpdir:
                    path = Path(tmpdir) / "favorites.json"
                    path.write_text(content, encoding="utf-8")

                    with patch.object(favorites, "FAVORITES_FILE", path):
                        self.assertEqual(favorites.load_favorites(), set())
                        with self.assertRaises(json_store.JsonStoreError):
                            favorites.toggle_saved_favorite(
                                "system",
                                "demo.service",
                            )

                    self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_malformed_favorite_items_are_ignored_safely(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"
            path.write_text(
                json.dumps(
                    [
                        None,
                        {"scope": 123, "service": []},
                        {"scope": "user", "service": "demo.service"},
                    ]
                ),
                encoding="utf-8",
            )

            with patch.object(favorites, "FAVORITES_FILE", path):
                loaded = favorites.load_favorites()

        self.assertEqual(loaded, {("user", "demo.service")})

    def test_concurrent_atomic_toggles_preserve_both_updates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"

            with patch.object(favorites, "FAVORITES_FILE", path):
                favorites.save_favorites(set())

                barrier = threading.Barrier(3)
                errors = []

                def worker(service):
                    try:
                        barrier.wait()
                        favorites.toggle_saved_favorite("user", service)
                    except Exception as error:
                        errors.append(error)

                threads = [
                    threading.Thread(
                        target=worker,
                        args=("one.service",),
                    ),
                    threading.Thread(
                        target=worker,
                        args=("two.service",),
                    ),
                ]
                for thread in threads:
                    thread.start()

                barrier.wait()

                for thread in threads:
                    thread.join(timeout=2)
                    self.assertFalse(thread.is_alive())

                self.assertEqual(errors, [])
                self.assertEqual(
                    favorites.load_favorites(),
                    {
                        ("user", "one.service"),
                        ("user", "two.service"),
                    },
                )

    def test_gui_favorite_toggle_uses_atomic_shared_operation(self):
        app = application_window.ApplicationWindow.__new__(
            application_window.ApplicationWindow
        )
        app.get_selected_service = Mock(
            return_value=ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="user",
            )
        )
        app.render_services = Mock()
        app.favorites = set()
        app.task_runner = ImmediateTaskRunner()

        with patch.object(
            application_window,
            "core_toggle_saved_favorite",
            return_value=({("user", "demo.service")}, True),
        ) as toggle:
            app.toggle_selected_favorite()

        toggle.assert_called_once_with("user", "demo.service")
        self.assertEqual(app.favorites, {("user", "demo.service")})
        app.render_services.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
