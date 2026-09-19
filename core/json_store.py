import copy
import fcntl
import json
import os
import tempfile
import time
import warnings
from contextlib import contextmanager
from pathlib import Path


LOCK_TIMEOUT_SECONDS = 5.0
LOCK_POLL_SECONDS = 0.05


class JsonStoreError(RuntimeError):
    pass


class JsonStoreBusyError(JsonStoreError):
    pass


class JsonStoreDurabilityError(JsonStoreError):
    """The target was replaced, but directory durability could not be confirmed."""

    def __init__(self, path, error: Exception):
        self.path = Path(path)
        self.original_error = error
        super().__init__(
            f"JSON file {self.path} was replaced, but directory fsync failed: {error}"
        )


class JsonStoreDurabilityWarning(RuntimeWarning):
    pass


class JsonStoreMigrationWarning(RuntimeWarning):
    pass


def load_json_document(path, expected_type, default):
    path = Path(path)

    if not path.exists():
        return "missing", copy.deepcopy(default), ""

    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        return "invalid", copy.deepcopy(default), str(error)

    if not isinstance(data, expected_type):
        type_name = getattr(expected_type, "__name__", str(expected_type))
        return (
            "invalid",
            copy.deepcopy(default),
            f"Expected JSON root type {type_name}, got {type(data).__name__}.",
        )

    return "ok", data, ""


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)


@contextmanager
def exclusive_json_lock(path):
    path = Path(path)
    _ensure_parent(path)

    lock_path = path.with_name(f".{path.name}.lock")
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND
    flags |= getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)

    fd = os.open(lock_path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "a+", encoding="utf-8") as lock_file:
            fd = -1
            deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    fcntl.flock(
                        lock_file.fileno(),
                        fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )
                    break
                except BlockingIOError as error:
                    if time.monotonic() >= deadline:
                        raise JsonStoreBusyError(
                            f"Timed out waiting for JSON lock {lock_path}."
                        ) from error
                    time.sleep(LOCK_POLL_SECONDS)

            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    finally:
        if fd >= 0:
            os.close(fd)


def atomic_write_json(path, data) -> None:
    path = Path(path)
    _ensure_parent(path)
    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            os.fchmod(temp_file.fileno(), 0o600)
            json.dump(data, temp_file, indent=4)
            temp_file.write("\n")
            temp_file.flush()
            os.fsync(temp_file.fileno())

        os.replace(temp_path, path)
        temp_path = None

        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        try:
            directory_fd = os.open(path.parent, directory_flags)
        except OSError as error:
            raise JsonStoreDurabilityError(path, error) from error

        try:
            os.fsync(directory_fd)
        except OSError as error:
            raise JsonStoreDurabilityError(path, error) from error
        finally:
            os.close(directory_fd)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass


def migrate_legacy_json_document(
    legacy_path,
    target_path,
    expected_type,
    default,
) -> bool:
    """Copy one valid legacy JSON document into a missing XDG target.

    Migration is serialized on the target lock and never overwrites an existing
    target. The legacy file is intentionally left untouched so rollback remains
    possible.
    """
    legacy_path = Path(legacy_path)
    target_path = Path(target_path)

    if target_path.exists() or not legacy_path.is_file():
        return False

    with exclusive_json_lock(target_path):
        if target_path.exists():
            return False

        state, data, _ = load_json_document(
            legacy_path,
            expected_type,
            default,
        )
        if state != "ok":
            return False

        try:
            atomic_write_json(target_path, data)
        except JsonStoreDurabilityError as error:
            if not _confirm_visible_document(
                target_path,
                expected_type,
                data,
                error,
            ):
                raise
        return True


def replace_json_document(path, data, expected_type) -> None:
    if not isinstance(data, expected_type):
        type_name = getattr(expected_type, "__name__", str(expected_type))
        raise JsonStoreError(f"Expected data of type {type_name}.")

    with exclusive_json_lock(path):
        try:
            atomic_write_json(path, data)
        except JsonStoreDurabilityError as error:
            if not _confirm_visible_document(
                path,
                expected_type,
                data,
                error,
            ):
                raise


def _confirm_visible_document(
    path,
    expected_type,
    expected_data,
    durability_error: JsonStoreDurabilityError,
) -> bool:
    state, current_data, _ = load_json_document(
        path,
        expected_type,
        None,
    )
    if state != "ok" or current_data != expected_data:
        return False

    warnings.warn(
        (
            f"{durability_error} The new document is visible in the running "
            "filesystem, but crash durability is uncertain."
        ),
        JsonStoreDurabilityWarning,
        stacklevel=3,
    )
    return True


def update_json_document(path, expected_type, default, updater):
    with exclusive_json_lock(path):
        state, data, error = load_json_document(
            path,
            expected_type,
            default,
        )

        if state == "invalid":
            raise JsonStoreError(
                f"Refusing to overwrite invalid JSON document {Path(path)}: {error}"
            )

        new_data, result = updater(data)

        if not isinstance(new_data, expected_type):
            type_name = getattr(expected_type, "__name__", str(expected_type))
            raise JsonStoreError(
                f"Updater returned {type(new_data).__name__}; expected {type_name}."
            )

        try:
            atomic_write_json(path, new_data)
        except JsonStoreDurabilityError as error:
            if not _confirm_visible_document(
                path,
                expected_type,
                new_data,
                error,
            ):
                raise
        return result
