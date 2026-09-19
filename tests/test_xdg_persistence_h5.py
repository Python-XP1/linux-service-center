import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import app_paths, app_settings, config_loader, favorites, json_store


class XdgPathTests(unittest.TestCase):
    def test_absolute_xdg_config_home_is_used(self):
        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            os.environ,
            {"XDG_CONFIG_HOME": tmpdir},
            clear=False,
        ):
            expected = Path(tmpdir) / "linux-service-center" / "services.json"
            self.assertEqual(
                app_paths.get_config_file("services.json"),
                expected,
            )

    def test_relative_xdg_config_home_is_ignored(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(
            os.environ,
            {
                "HOME": home,
                "XDG_CONFIG_HOME": "relative/config",
            },
            clear=False,
        ):
            self.assertEqual(
                app_paths.get_config_dir(),
                Path(home) / ".config" / "linux-service-center",
            )

    def test_config_path_is_independent_of_current_working_directory(self):
        with tempfile.TemporaryDirectory() as xdg, tempfile.TemporaryDirectory() as cwd:
            with patch.dict(
                os.environ,
                {"XDG_CONFIG_HOME": xdg},
                clear=False,
            ):
                before = app_paths.get_config_file("favorites.json")
                previous_cwd = Path.cwd()
                try:
                    os.chdir(cwd)
                    after = app_paths.get_config_file("favorites.json")
                finally:
                    os.chdir(previous_cwd)

        self.assertEqual(before, after)
        self.assertTrue(before.is_absolute())


class LegacyMigrationTests(unittest.TestCase):
    def test_services_migrate_from_project_legacy_file_once(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-services.json"
            target = root / "xdg" / "services.json"
            legacy.write_text(
                json.dumps(
                    [
                        {
                            "name": "Demo",
                            "scope": "system",
                            "service": "demo.service",
                        }
                    ]
                ),
                encoding="utf-8",
            )

            with patch.object(config_loader, "CONFIG_FILE", target), patch.object(
                config_loader,
                "_DEFAULT_CONFIG_FILE",
                target,
            ), patch.object(
                config_loader,
                "get_legacy_project_file",
                return_value=legacy,
            ):
                services = config_loader.load_services()

            self.assertEqual([item.service for item in services], ["demo.service"])
            self.assertTrue(target.exists())
            self.assertTrue(legacy.exists())
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8"))[0]["name"],
                "Demo",
            )

    def test_migration_never_overwrites_existing_xdg_target(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy.json"
            target = root / "config" / "data.json"
            legacy.write_text('{"source": "legacy"}', encoding="utf-8")
            target.parent.mkdir()
            target.write_text('{"source": "xdg"}', encoding="utf-8")

            migrated = json_store.migrate_legacy_json_document(
                legacy,
                target,
                dict,
                {},
            )

            self.assertFalse(migrated)
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")),
                {"source": "xdg"},
            )


class PersistenceHardeningTests(unittest.TestCase):
    def test_missing_settings_read_does_not_create_default_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"

            with patch.object(app_settings, "SETTINGS_FILE", path):
                settings = app_settings.load_settings()

            self.assertEqual(settings, app_settings.DEFAULT_SETTINGS)
            self.assertFalse(path.exists())

    def test_missing_favorites_read_does_not_create_default_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"

            with patch.object(favorites, "FAVORITES_FILE", path):
                loaded = favorites.load_favorites()

            self.assertEqual(loaded, set())
            self.assertFalse(path.exists())

    def test_invalid_utf8_is_reported_as_invalid_document(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data.json"
            path.write_bytes(b"\xff\xfe\x00")

            state, data, error = json_store.load_json_document(
                path,
                dict,
                {},
            )

            self.assertEqual(state, "invalid")
            self.assertEqual(data, {})
            self.assertTrue(error)

    def test_unhashable_settings_mode_is_normalized_safely(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "mode": [],
                        "skip_advanced_warning": False,
                    }
                ),
                encoding="utf-8",
            )

            with patch.object(app_settings, "SETTINGS_FILE", path):
                settings = app_settings.load_settings()

            self.assertEqual(settings["mode"], "normal")

    @unittest.skipUnless(
        hasattr(os, "O_NOFOLLOW"),
        "O_NOFOLLOW is required for the symlink-lock regression test.",
    )
    def test_lock_symlink_is_rejected_without_chmodding_target(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            data_path = root / "data.json"
            foreign = root / "foreign.txt"
            foreign.write_text("keep", encoding="utf-8")
            os.chmod(foreign, 0o644)

            lock_path = root / ".data.json.lock"
            lock_path.symlink_to(foreign)

            with self.assertRaises(OSError):
                json_store.replace_json_document(
                    data_path,
                    {"value": 1},
                    dict,
                )

            self.assertEqual(
                stat.S_IMODE(foreign.stat().st_mode),
                0o644,
            )
            self.assertEqual(foreign.read_text(encoding="utf-8"), "keep")
            self.assertFalse(data_path.exists())


if __name__ == "__main__":
    unittest.main()
