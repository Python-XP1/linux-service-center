import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import app_settings, config_loader, favorites, json_store


class MigrationFailureReadFallbackTests(unittest.TestCase):
    def _blocked_target(self, root: Path, filename: str) -> Path:
        blocked_parent = root / "blocked"
        blocked_parent.write_text("not a directory", encoding="utf-8")
        return blocked_parent / filename

    def test_services_read_falls_back_to_legacy_when_migration_write_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-services.json"
            target = self._blocked_target(root, "services.json")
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
            original = legacy.read_text(encoding="utf-8")

            with patch.object(config_loader, "CONFIG_FILE", target), \
                    patch.object(config_loader, "_DEFAULT_CONFIG_FILE", target), \
                    patch.object(
                        config_loader,
                        "get_legacy_project_file",
                        return_value=legacy,
                    ), self.assertWarns(json_store.JsonStoreMigrationWarning):
                services = config_loader.load_services()

            self.assertEqual([service.service for service in services], ["demo.service"])
            self.assertEqual(legacy.read_text(encoding="utf-8"), original)

    def test_settings_read_falls_back_to_legacy_when_migration_write_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-settings.json"
            target = self._blocked_target(root, "settings.json")
            legacy.write_text(
                json.dumps(
                    {
                        "mode": "normal",
                        "skip_advanced_warning": True,
                    }
                ),
                encoding="utf-8",
            )
            original = legacy.read_text(encoding="utf-8")

            with patch.object(app_settings, "SETTINGS_FILE", target), \
                    patch.object(app_settings, "_DEFAULT_SETTINGS_FILE", target), \
                    patch.object(
                        app_settings,
                        "get_legacy_project_file",
                        return_value=legacy,
                    ), self.assertWarns(json_store.JsonStoreMigrationWarning):
                settings = app_settings.load_settings()

            self.assertTrue(settings["skip_advanced_warning"])
            self.assertEqual(legacy.read_text(encoding="utf-8"), original)

    def test_favorites_read_falls_back_to_legacy_when_migration_write_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-favorites.json"
            target = self._blocked_target(root, "favorites.json")
            legacy.write_text(
                json.dumps(
                    [
                        {
                            "scope": "user",
                            "service": "demo.service",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            original = legacy.read_text(encoding="utf-8")

            with patch.object(favorites, "FAVORITES_FILE", target), \
                    patch.object(favorites, "_DEFAULT_FAVORITES_FILE", target), \
                    patch.object(
                        favorites,
                        "get_legacy_project_file",
                        return_value=legacy,
                    ), self.assertWarns(json_store.JsonStoreMigrationWarning):
                loaded = favorites.load_favorites()

            self.assertEqual(loaded, {("user", "demo.service")})
            self.assertEqual(legacy.read_text(encoding="utf-8"), original)

    def test_settings_write_reports_false_instead_of_leaking_migration_exception(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / "legacy-settings.json"
            target = self._blocked_target(root, "settings.json")
            legacy.write_text(
                json.dumps(app_settings.DEFAULT_SETTINGS),
                encoding="utf-8",
            )

            with patch.object(app_settings, "SETTINGS_FILE", target), \
                    patch.object(app_settings, "_DEFAULT_SETTINGS_FILE", target), \
                    patch.object(
                        app_settings,
                        "get_legacy_project_file",
                        return_value=legacy,
                    ):
                self.assertFalse(
                    app_settings.set_skip_advanced_warning(True)
                )


class DurabilityOutcomeTests(unittest.TestCase):
    def test_atomic_write_distinguishes_post_replace_durability_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "data.json"

            with patch.object(
                json_store.os,
                "fsync",
                side_effect=[None, OSError("directory fsync failed")],
            ):
                with self.assertRaises(json_store.JsonStoreDurabilityError):
                    json_store.atomic_write_json(path, {"value": 2})

            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                {"value": 2},
            )

    def test_favorite_toggle_reloads_visible_commit_after_directory_fsync_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"

            with patch.object(favorites, "FAVORITES_FILE", path):
                favorites.save_favorites(set())

                with patch.object(
                    json_store.os,
                    "fsync",
                    side_effect=[None, OSError("directory fsync failed")],
                ), self.assertWarns(json_store.JsonStoreDurabilityWarning):
                    updated, added = favorites.toggle_saved_favorite(
                        "user",
                        "demo.service",
                    )

                self.assertTrue(added)
                self.assertEqual(updated, {("user", "demo.service")})
                self.assertEqual(
                    favorites.load_favorites(),
                    {("user", "demo.service")},
                )

    def test_replace_document_reconciles_visible_commit_with_warning(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.json"

            with patch.object(
                json_store.os,
                "fsync",
                side_effect=[None, OSError("directory fsync failed")],
            ), self.assertWarns(json_store.JsonStoreDurabilityWarning):
                json_store.replace_json_document(
                    path,
                    {"value": 3},
                    dict,
                )

            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                {"value": 3},
            )


if __name__ == "__main__":
    unittest.main()
