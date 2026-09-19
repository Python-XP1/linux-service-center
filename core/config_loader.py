from dataclasses import dataclass
from pathlib import Path
import warnings

from core.app_paths import get_config_file, get_legacy_project_file
from core.json_store import (
    JsonStoreError,
    JsonStoreMigrationWarning,
    load_json_document,
    migrate_legacy_json_document,
    update_json_document,
)
from core.service_target import validate_service_target
from models.service_entry import ServiceEntry


_DEFAULT_CONFIG_FILE = get_config_file("services.json")
CONFIG_FILE = _DEFAULT_CONFIG_FILE



@dataclass(frozen=True)
class ConfigMutationResult:
    success: bool
    changed: bool
    reason: str
    error: str = ""

    def __bool__(self) -> bool:
        return self.success and self.changed


def _prepare_config_file(*, allow_legacy_read: bool = False) -> Path:
    path = Path(CONFIG_FILE)
    if path != _DEFAULT_CONFIG_FILE:
        return path

    legacy_path = Path(get_legacy_project_file("services.json"))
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
                    f"Could not migrate services.json to {path}: {error}. "
                    f"Reading legacy file {legacy_path} without modifying it."
                ),
                JsonStoreMigrationWarning,
                stacklevel=2,
            )
            return legacy_path
        raise
    return path


def _target_from_saved_item(item):
    try:
        return validate_service_target(
            item.get("scope", "system"),
            item.get("service", ""),
            append_service_suffix=True,
        )
    except (AttributeError, ValueError):
        return None


def _string_field(item, key):
    value = item.get(key, "")
    return value if isinstance(value, str) else ""


def load_services() -> list[ServiceEntry]:
    path = _prepare_config_file(allow_legacy_read=True)
    state, data, _ = load_json_document(path, list, [])

    if state == "invalid":
        return []

    services = []

    for item in data:
        if not isinstance(item, dict):
            continue

        target = _target_from_saved_item(item)
        if target is None:
            continue

        services.append(
            ServiceEntry(
                name=_string_field(item, "name"),
                service=target.service,
                scope=target.scope,
                folder=_string_field(item, "folder"),
                url=_string_field(item, "url"),
                working_directory=_string_field(item, "working_directory"),
                venv_path=_string_field(item, "venv_path"),
                python_executable=_string_field(item, "python_executable"),
                start_command=_string_field(item, "start_command"),
            )
        )

    return services


def add_service_to_config(scope: str, service: str) -> ConfigMutationResult:
    try:
        target = validate_service_target(
            scope,
            service,
            append_service_suffix=True,
        )
    except ValueError as error:
        return ConfigMutationResult(
            success=False,
            changed=False,
            reason="invalid-target",
            error=str(error),
        )

    def updater(data):
        for item in data:
            if not isinstance(item, dict):
                continue

            saved_target = _target_from_saved_item(item)
            if saved_target == target:
                return data, "already-exists"

        data.append(
            {
                "scope": target.scope,
                "service": target.service,
            }
        )
        return data, "added"

    try:
        path = _prepare_config_file()
        outcome = update_json_document(
            path,
            list,
            [],
            updater,
        )
    except (JsonStoreError, OSError) as error:
        return ConfigMutationResult(
            success=False,
            changed=False,
            reason="storage-error",
            error=str(error),
        )

    return ConfigMutationResult(
        success=True,
        changed=outcome == "added",
        reason=outcome,
    )
def remove_service_from_config(scope: str, service: str) -> ConfigMutationResult:
    try:
        target = validate_service_target(
            scope,
            service,
            append_service_suffix=True,
        )
    except ValueError as error:
        return ConfigMutationResult(
            success=False,
            changed=False,
            reason="invalid-target",
            error=str(error),
        )

    def updater(data):
        filtered = []

        for item in data:
            if isinstance(item, dict) and _target_from_saved_item(item) == target:
                continue
            filtered.append(item)

        if len(filtered) == len(data):
            return data, "not-found"

        return filtered, "removed"

    try:
        path = _prepare_config_file()
        if not path.exists():
            return ConfigMutationResult(
                success=True,
                changed=False,
                reason="not-found",
            )

        outcome = update_json_document(
            path,
            list,
            [],
            updater,
        )
    except (JsonStoreError, OSError) as error:
        return ConfigMutationResult(
            success=False,
            changed=False,
            reason="storage-error",
            error=str(error),
        )

    return ConfigMutationResult(
        success=True,
        changed=outcome == "removed",
        reason=outcome,
    )

