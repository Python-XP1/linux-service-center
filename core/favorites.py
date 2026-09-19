from pathlib import Path
import warnings

from core.app_paths import get_config_file, get_legacy_project_file
from core.json_store import (
    JsonStoreError,
    JsonStoreMigrationWarning,
    load_json_document,
    migrate_legacy_json_document,
    replace_json_document,
    update_json_document,
)
from core.service_target import validate_service_target


_DEFAULT_FAVORITES_FILE = get_config_file("favorites.json")
FAVORITES_FILE = _DEFAULT_FAVORITES_FILE


def _prepare_favorites_file(*, allow_legacy_read: bool = False) -> Path:
    path = Path(FAVORITES_FILE)
    if path != _DEFAULT_FAVORITES_FILE:
        return path

    legacy_path = Path(get_legacy_project_file("favorites.json"))
    try:
        migrate_legacy_json_document(
            legacy_path,
            path,
            list,
            [],
        )
    except (JsonStoreError, OSError) as error:
        if allow_legacy_read and legacy_path.is_file():
            warnings.warn(
                (
                    f"Could not migrate favorites.json to {path}: {error}. "
                    f"Reading legacy file {legacy_path} without modifying it."
                ),
                JsonStoreMigrationWarning,
                stacklevel=2,
            )
            return legacy_path
        raise
    return path


def _favorites_from_data(data) -> set[tuple[str, str]]:
    result = set()

    for item in data:
        if not isinstance(item, dict):
            continue

        try:
            target = validate_service_target(
                item.get("scope", "system"),
                item.get("service", ""),
                append_service_suffix=True,
            )
        except (AttributeError, ValueError):
            continue

        result.add((target.scope, target.service))

    return result


def _serialize_favorites(favorites: set[tuple[str, str]]) -> list[dict]:
    data = []

    for scope, service in sorted(favorites):
        target = validate_service_target(scope, service)
        data.append(
            {
                "service": target.service,
                "scope": target.scope,
            }
        )

    return data


def load_favorites() -> set[tuple[str, str]]:
    path = _prepare_favorites_file(allow_legacy_read=True)
    state, data, _ = load_json_document(
        path,
        list,
        [],
    )

    if state == "missing":
        return set()

    if state == "invalid":
        return set()

    return _favorites_from_data(data)


def save_favorites(favorites: set[tuple[str, str]]) -> None:
    path = _prepare_favorites_file()
    data = _serialize_favorites(favorites)
    replace_json_document(
        path,
        data,
        list,
    )


def toggle_favorite(
    favorites: set[tuple[str, str]],
    scope: str,
    service: str,
) -> tuple[set[tuple[str, str]], bool]:
    target = validate_service_target(scope, service)
    updated = set(favorites)
    key = (target.scope, target.service)

    if key in updated:
        updated.remove(key)
        return updated, False

    updated.add(key)
    return updated, True


def toggle_saved_favorite(
    scope: str,
    service: str,
) -> tuple[set[tuple[str, str]], bool]:
    target = validate_service_target(scope, service)

    def updater(data):
        current = _favorites_from_data(data)
        updated, added = toggle_favorite(
            current,
            target.scope,
            target.service,
        )
        return _serialize_favorites(updated), (updated, added)

    path = _prepare_favorites_file()
    return update_json_document(
        path,
        list,
        [],
        updater,
    )


__all__ = [
    "FAVORITES_FILE",
    "JsonStoreError",
    "load_favorites",
    "save_favorites",
    "toggle_favorite",
    "toggle_saved_favorite",
]
