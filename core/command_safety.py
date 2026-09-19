"""Shared command classification for diagnostic suggestions, not shell execution."""

import shlex


READ_ONLY_SYSTEMCTL_ACTIONS = {
    "cat",
    "get-default",
    "help",
    "is-active",
    "is-enabled",
    "is-failed",
    "list-dependencies",
    "list-jobs",
    "list-sockets",
    "list-timers",
    "list-unit-files",
    "list-units",
    "show",
    "show-environment",
    "status",
}
DESTRUCTIVE_PROCESS_COMMANDS = {"kill", "killall", "pkill"}
SYSTEMCTL_OPTIONS_WITH_VALUE = {
    "--host",
    "-H",
    "--lines",
    "-n",
    "--machine",
    "-M",
    "--output",
    "-o",
    "--property",
    "-p",
    "--root",
    "--state",
    "--type",
    "-t",
}
SYSTEMCTL_FLAG_OPTIONS = {
    "--all",
    "--failed",
    "--full",
    "--no-legend",
    "--no-pager",
    "--plain",
    "--quiet",
    "-q",
    "--system",
    "--user",
    "--value",
}

TRUSTED_EXECUTABLE_PATHS = {
    "sudo": {"/usr/bin/sudo", "/bin/sudo"},
    "systemctl": {"/usr/bin/systemctl", "/bin/systemctl"},
    "journalctl": {"/usr/bin/journalctl", "/bin/journalctl"},
    "ps": {"/usr/bin/ps", "/bin/ps"},
    "pstree": {"/usr/bin/pstree", "/bin/pstree"},
    "systemd-cgls": {"/usr/bin/systemd-cgls", "/bin/systemd-cgls"},
    "sleep": {"/usr/bin/sleep", "/bin/sleep"},
    "python": {"/usr/bin/python", "/bin/python"},
    "python3": {"/usr/bin/python3", "/bin/python3"},
    "kill": {"/usr/bin/kill", "/bin/kill"},
    "killall": {"/usr/bin/killall", "/bin/killall"},
    "pkill": {"/usr/bin/pkill", "/bin/pkill"},
}


def split_command(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def command_name(token: str) -> str:
    """Return an executable basename without resolving or touching the filesystem."""
    return token.rsplit("/", 1)[-1]


def trusted_command_name(token: str) -> str:
    """Return a known executable name only for trusted command spellings.

    Bare command names are accepted because generated suggestions intentionally
    rely on the user's PATH. Absolute paths are accepted only for common system
    locations. Arbitrary relative or absolute paths fail closed.
    """
    if "/" not in token:
        return token if token in TRUSTED_EXECUTABLE_PATHS else ""

    for name, paths in TRUSTED_EXECUTABLE_PATHS.items():
        if token in paths:
            return name

    return ""


def _consume_systemctl_option(parts: list[str], index: int) -> int | None:
    token = parts[index]

    if token in SYSTEMCTL_FLAG_OPTIONS:
        return index + 1

    if token in SYSTEMCTL_OPTIONS_WITH_VALUE:
        if index + 1 >= len(parts):
            return None
        return index + 2

    if token.startswith("--") and "=" in token:
        option, value = token.split("=", 1)
        if option in SYSTEMCTL_OPTIONS_WITH_VALUE and value:
            return index + 1
        return None

    return None


def _systemctl_action_index(parts: list[str]) -> int | None:
    index = 1

    while index < len(parts):
        token = parts[index]

        if token == "--":
            index += 1
            return index if index < len(parts) else None

        if token.startswith("-"):
            next_index = _consume_systemctl_option(parts, index)
            if next_index is None:
                return None
            index = next_index
            continue

        return index

    return None


def systemctl_action(parts: list[str]) -> str:
    """Return the action only when all leading systemctl options are known."""
    index = _systemctl_action_index(parts)
    if index is None:
        return ""
    return parts[index]


def _systemctl_read_only_form(parts: list[str]) -> bool:
    action_index = _systemctl_action_index(parts)
    if action_index is None:
        return False

    action = parts[action_index]
    if action not in READ_ONLY_SYSTEMCTL_ACTIONS:
        return False

    index = action_index + 1
    options_enabled = True

    while index < len(parts):
        token = parts[index]

        if options_enabled and token == "--":
            options_enabled = False
            index += 1
            continue

        if options_enabled and token.startswith("-"):
            next_index = _consume_systemctl_option(parts, index)
            if next_index is None:
                return False
            index = next_index
            continue

        index += 1

    return True


def command_requires_advanced(command: str) -> bool:
    """Return True when copying the command should require Advanced Mode.

    This is a conservative UX classifier, not an authorization boundary.
    Unknown executables, arbitrary executable paths, unknown options, Python
    execution and shell syntax all require Advanced Mode.
    """
    if any(character in command for character in ";&|<>\x60$\n\r"):
        return True

    try:
        parts = shlex.split(command.strip())
    except ValueError:
        return True

    if not parts:
        return False

    executable = trusted_command_name(parts[0])
    if not executable:
        return True

    if executable == "sudo":
        parts = parts[1:]
        if not parts:
            return True

        # Generated commands use plain sudo <command>. Any sudo option remains
        # Advanced rather than trying to emulate sudo's full parser.
        if parts[0].startswith("-"):
            return True

        executable = trusted_command_name(parts[0])
        if not executable:
            return True

    if executable in DESTRUCTIVE_PROCESS_COMMANDS:
        return True

    if executable == "systemctl":
        return not _systemctl_read_only_form(parts)

    args = parts[1:]

    if executable in {"ps", "pstree"}:
        option = "-fp" if executable == "ps" else "-sp"
        return not (
            len(args) == 2
            and args[0] == option
            and args[1].isascii()
            and args[1].isdigit()
            and int(args[1]) > 0
        )

    if executable == "systemd-cgls":
        return args not in ([], ["--user"])

    if executable == "sleep":
        return args != ["2"]

    if executable in {"python", "python3"}:
        # Relative inspector execution still depends on trusted CWD/source.
        return True

    if executable == "journalctl":
        if args[:1] == ["--user"]:
            args = args[1:]

        if (
            len(args) < 2
            or args[0] != "-u"
            or not args[1]
            or args[1].startswith("-")
        ):
            return True

        args = args[2:]

        if args[:1] == ["-n"]:
            if (
                len(args) < 2
                or not args[1].isascii()
                or not args[1].isdigit()
            ):
                return True
            args = args[2:]

        return args not in ([], ["--no-pager"])

    return True
