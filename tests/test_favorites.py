import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import favorites


class FavoritesTests(unittest.TestCase):
    def test_load_save_and_toggle_round_trip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"
            with patch.object(favorites, "FAVORITES_FILE", path):
                self.assertEqual(favorites.load_favorites(), set())
                self.assertFalse(path.exists())

                current, added = favorites.toggle_favorite(
                    set(), "user", "demo.service"
                )
                self.assertTrue(added)
                favorites.save_favorites(current)
                self.assertEqual(
                    favorites.load_favorites(),
                    {("user", "demo.service")},
                )

                current, added = favorites.toggle_favorite(
                    current, "user", "demo.service"
                )
                self.assertFalse(added)
                favorites.save_favorites(current)
                self.assertEqual(favorites.load_favorites(), set())

    def test_invalid_json_fails_closed_to_empty_set(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"
            path.write_text("{broken", encoding="utf-8")
            with patch.object(favorites, "FAVORITES_FILE", path):
                self.assertEqual(favorites.load_favorites(), set())

    def test_save_format_matches_existing_gui_file_shape(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "favorites.json"
            with patch.object(favorites, "FAVORITES_FILE", path):
                favorites.save_favorites(
                    {("system", "z.service"), ("user", "a.service")}
                )
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    data,
                    [
                        {"service": "z.service", "scope": "system"},
                        {"service": "a.service", "scope": "user"},
                    ],
                )


if __name__ == "__main__":
    unittest.main()
