"""Application-owned filesystem locations.

Runtime configuration is user-specific and independent of the process current
working directory. XDG_CONFIG_HOME is honored only when it is absolute, as
required by the XDG Base Directory specification.
"""

from __future__ import annotations

import os
import pwd
from pathlib import Path


APP_DIR_NAME = "linux-service-center"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _home_directory() -> Path:
    home = os.environ.get("HOME", "").strip()
    if home:
        path = Path(home).expanduser()
        if path.is_absolute():
            return path

    try:
        account_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        account_home = Path.home()

    if not account_home.is_absolute():
        account_home = Path.cwd() / account_home

    return account_home


def get_config_home() -> Path:
    override = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if override:
        path = Path(override)
        if path.is_absolute():
            return path

    return _home_directory() / ".config"


def get_config_dir() -> Path:
    return get_config_home() / APP_DIR_NAME


def get_config_file(filename: str) -> Path:
    name = Path(filename)
    if name.name != filename or filename in {"", ".", ".."}:
        raise ValueError("Configuration filename must be one plain filename.")
    return get_config_dir() / filename


def get_legacy_project_file(filename: str) -> Path:
    name = Path(filename)
    if name.name != filename or filename in {"", ".", ".."}:
        raise ValueError("Legacy filename must be one plain filename.")
    return PROJECT_ROOT / filename
