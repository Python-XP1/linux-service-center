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


_DEFAULT_SETTINGS_FILE = get_config_file("settings.json")
SETTINGS_FILE = _DEFAULT_SETTINGS_FILE
DEFAULT_SETTINGS = {
    "mode": "normal",
    "skip_advanced_warning": False,
}


def _prepare_settings_file(*, allow_legacy_read: bool = False) -> Path:
    path = Path(SETTINGS_FILE)
    if path != _DEFAULT_SETTINGS_FILE:
        return path

    legacy_path = Path(get_legacy_project_file("settings.json"))
    try:
        migrate_legacy_json_document(
            legacy_path,
            path,
            dict,
            DEFAULT_SETTINGS,
        )
    except (JsonStoreError, OSError) as error:
        if allow_legacy_read and legacy_path.is_file():
            warnings.warn(
                (
                    f"Could not migrate settings.json to {path}: {error}. "
                    f"Reading legacy file {legacy_path} without modifying it."
                ),
                JsonStoreMigrationWarning,
                stacklevel=2,
            )
            return legacy_path
        raise
    return path


def _normalized_settings(settings):
    normalized = dict(settings)
    changed = False

    mode = normalized.get("mode")
    if not isinstance(mode, str) or mode not in {"normal", "advanced"}:
        normalized["mode"] = DEFAULT_SETTINGS["mode"]
        changed = True

    skip_warning = normalized.get("skip_advanced_warning")
    if not isinstance(skip_warning, bool):
        normalized["skip_advanced_warning"] = DEFAULT_SETTINGS[
            "skip_advanced_warning"
        ]
        changed = True

    return normalized, changed


def load_settings():
    path = _prepare_settings_file(allow_legacy_read=True)
    state, settings, _ = load_json_document(
        path,
        dict,
        DEFAULT_SETTINGS,
    )

    if state == "missing":
        return DEFAULT_SETTINGS.copy()

    if state == "invalid":
        return DEFAULT_SETTINGS.copy()

    normalized, changed = _normalized_settings(settings)

    legacy_path = Path(get_legacy_project_file("settings.json"))
    if changed and path != legacy_path:
        def repair(current_settings):
            repaired, _ = _normalized_settings(current_settings)
            return repaired, repaired

        try:
            normalized = update_json_document(
                path,
                dict,
                DEFAULT_SETTINGS,
                repair,
            )
        except (JsonStoreError, OSError):
            pass

    return normalized


def save_settings(settings):
    path = _prepare_settings_file()
    if not isinstance(settings, dict):
        raise JsonStoreError("Settings must be a JSON object.")

    normalized, _ = _normalized_settings(settings)
    replace_json_document(
        path,
        normalized,
        dict,
    )


def get_mode():
    return load_settings().get("mode", DEFAULT_SETTINGS["mode"])


def set_mode(mode):
    new_mode = mode if mode in {"normal", "advanced"} else "normal"

    def updater(settings):
        normalized, _ = _normalized_settings(settings)
        normalized["mode"] = new_mode
        return normalized, True

    try:
        path = _prepare_settings_file()
        return update_json_document(
            path,
            dict,
            DEFAULT_SETTINGS,
            updater,
        )
    except (JsonStoreError, OSError):
        return False


def get_skip_advanced_warning():
    return bool(
        load_settings().get(
            "skip_advanced_warning",
            DEFAULT_SETTINGS["skip_advanced_warning"],
        )
    )


def set_skip_advanced_warning(value):
    new_value = bool(value)

    def updater(settings):
        normalized, _ = _normalized_settings(settings)
        normalized["skip_advanced_warning"] = new_value
        return normalized, True

    try:
        path = _prepare_settings_file()
        return update_json_document(
            path,
            dict,
            DEFAULT_SETTINGS,
            updater,
        )
    except (JsonStoreError, OSError):
        return False
