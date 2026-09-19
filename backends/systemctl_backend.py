import subprocess

from core.service_target import validate_scope, validate_service_target
from core.systemd_units import inferred_status_for_unloaded_unit
from models.service_discovery import ServiceEntryListing
from models.service_entry import ServiceEntry


SYSTEMCTL_WRITE_ACTIONS = frozenset(
    {"start", "stop", "restart", "enable", "disable"}
)

SYSTEMCTL_READ_TIMEOUT_SECONDS = 10
SYSTEMCTL_ACTION_TIMEOUT_SECONDS = 90
JOURNALCTL_TIMEOUT_SECONDS = 15


def build_systemctl_command(scope: str, action: str, service: str) -> list[str]:
    if action not in SYSTEMCTL_WRITE_ACTIONS:
        raise ValueError(f"Unsupported systemctl action: {action}")

    target = validate_service_target(scope, service)

    if target.scope == "user":
        return ["systemctl", "--user", action, "--", target.service]

    # Advanced Mode validates sudo credentials before mutations. -n makes the
    # actual GUI/CLI action fail immediately instead of opening an interactive
    # password prompt when the sudo timestamp is no longer usable.
    return ["sudo", "-n", "systemctl", action, "--", target.service]


def _run_capture(command: list[str], timeout: float):
    return subprocess.run(
        command,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def _execution_error(prefix: str, error: Exception) -> str:
    if isinstance(error, FileNotFoundError):
        return f"{prefix}: required command was not found."
    if isinstance(error, PermissionError):
        return f"{prefix}: permission denied."
    return f"{prefix}: {error}"


def run_systemctl(scope: str, action: str, service: str) -> tuple[bool, str]:
    try:
        cmd = build_systemctl_command(scope, action, service)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    try:
        result = _run_capture(cmd, SYSTEMCTL_ACTION_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return (
            False,
            (
                f"systemctl {action} timed out after "
                f"{SYSTEMCTL_ACTION_TIMEOUT_SECONDS} seconds. "
                "The operation outcome is unknown. Refresh the service status "
                "before deciding whether to retry."
            ),
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return False, _execution_error("systemctl action failed", error)

    output = result.stdout.strip() or result.stderr.strip()
    return result.returncode == 0, output


def start_service(scope: str, service: str) -> tuple[bool, str]:
    return run_systemctl(scope, "start", service)


def stop_service(scope: str, service: str) -> tuple[bool, str]:
    return run_systemctl(scope, "stop", service)


def restart_service(scope: str, service: str) -> tuple[bool, str]:
    return run_systemctl(scope, "restart", service)


def enable_service(scope: str, service: str) -> tuple[bool, str]:
    return run_systemctl(scope, "enable", service)


def disable_service(scope: str, service: str) -> tuple[bool, str]:
    return run_systemctl(scope, "disable", service)


def get_service_logs(scope: str, service: str, lines: int = 80) -> tuple[bool, str]:
    try:
        target = validate_service_target(scope, service)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    if target.scope == "user":
        cmd = [
            "journalctl",
            "--user",
            "-u",
            target.service,
            "-n",
            str(lines),
            "--no-pager",
        ]
    else:
        cmd = [
            "journalctl",
            "-u",
            target.service,
            "-n",
            str(lines),
            "--no-pager",
        ]

    try:
        result = _run_capture(cmd, JOURNALCTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return (
            False,
            f"journalctl timed out after {JOURNALCTL_TIMEOUT_SECONDS} seconds.",
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return False, _execution_error("journalctl failed", error)

    output = result.stdout.strip() or result.stderr.strip() or "No logs available."
    return result.returncode == 0, output


def parse_show_properties(output: str) -> dict[str, str]:
    properties: dict[str, str] = {}

    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if not separator or not key:
            continue
        properties[key.strip()] = value.strip()

    return properties


def get_unit_properties(
    unit_name: str,
    scope: str = "system",
) -> tuple[bool, dict | str]:
    try:
        target = validate_service_target(scope, unit_name)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    cmd = _scope_prefix(target.scope) + [
        "show",
        "--no-pager",
        "--property=Id",
        "--property=Description",
        "--property=LoadState",
        "--property=ActiveState",
        "--property=SubState",
        "--property=UnitFileState",
        "--property=FragmentPath",
        "--property=MainPID",
        "--",
        target.service,
    ]

    try:
        result = _run_capture(cmd, SYSTEMCTL_READ_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return (
            False,
            f"systemctl show timed out after {SYSTEMCTL_READ_TIMEOUT_SECONDS} seconds.",
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return False, _execution_error("systemctl show failed", error)

    if result.returncode != 0:
        return False, result.stderr.strip() or result.stdout.strip()

    return True, parse_show_properties(result.stdout)


def _scope_prefix(scope: str) -> list[str]:
    return ["systemctl", "--user"] if scope == "user" else ["systemctl"]


def list_services(scope: str = "system"):
    try:
        validated_scope = validate_scope(scope)
    except ValueError as error:
        return False, str(error)

    cmd = _scope_prefix(validated_scope) + [
        "list-units",
        "--type=service",
        "--all",
        "--plain",
        "--no-legend",
        "--full",
        "--no-pager",
    ]

    try:
        result = _run_capture(cmd, SYSTEMCTL_READ_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return (
            False,
            f"systemctl list-units timed out after {SYSTEMCTL_READ_TIMEOUT_SECONDS} seconds.",
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return False, _execution_error("systemctl list-units failed", error)

    if result.returncode != 0:
        return False, result.stderr.strip()

    return True, result.stdout


def list_unit_file_states(scope: str = "system"):
    try:
        validated_scope = validate_scope(scope)
    except ValueError as error:
        return False, str(error)

    cmd = _scope_prefix(validated_scope) + [
        "list-unit-files",
        "--type=service",
        "--plain",
        "--no-legend",
        "--no-pager",
    ]

    try:
        result = _run_capture(cmd, SYSTEMCTL_READ_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return (
            False,
            (
                "systemctl list-unit-files timed out after "
                f"{SYSTEMCTL_READ_TIMEOUT_SECONDS} seconds."
            ),
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        return False, _execution_error("systemctl list-unit-files failed", error)

    if result.returncode != 0:
        return False, result.stderr.strip()

    return True, parse_unit_file_states(result.stdout)


def parse_unit_file_states(output: str) -> dict[str, str]:
    states: dict[str, str] = {}

    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue

        parts = line.split()
        if len(parts) < 2:
            continue

        unit_name, state = parts[0], parts[1]
        if not unit_name.endswith(".service"):
            continue

        states[unit_name] = state

    return states


def parse_systemctl_list(output: str, scope: str = "system") -> list[ServiceEntry]:
    services = []
    validated_scope = validate_scope(scope)

    for line in output.splitlines():
        line = line.strip()

        if not line:
            continue

        if line.startswith("●"):
            line = line[1:].lstrip()

        if not line or ".service" not in line:
            continue

        parts = line.split(None, 4)

        if len(parts) < 4:
            continue

        unit = parts[0]
        load = parts[1]
        active = parts[2]
        sub = parts[3]
        description = parts[4] if len(parts) > 4 else ""

        if not unit.endswith(".service"):
            continue

        services.append(
            ServiceEntry(
                name=description or unit,
                service=unit,
                scope=validated_scope,
                status=active,
                startup="unknown",
                uptime="-",
            )
        )

    return services


def list_service_entries(
    scope: str = "system",
) -> tuple[bool, list[ServiceEntry] | str]:
    try:
        validated_scope = validate_scope(scope)
    except ValueError as error:
        return False, str(error)

    ok, output = list_services(validated_scope)

    if not ok:
        return False, output

    entries = parse_systemctl_list(output, validated_scope)
    entries_by_name = {entry.service: entry for entry in entries}

    states_ok, states_result = list_unit_file_states(validated_scope)
    if not states_ok:
        return (
            True,
            ServiceEntryListing(
                entries,
                complete=False,
                warning=(
                    "systemctl unit-file listing failed: "
                    f"{states_result}"
                ),
            ),
        )

    for service_name, state in states_result.items():
        entry = entries_by_name.get(service_name)

        if entry is not None:
            entry.startup = state
            continue

        entry = ServiceEntry(
            name=service_name,
            service=service_name,
            scope=validated_scope,
            status=inferred_status_for_unloaded_unit(service_name, state),
            startup=state,
            uptime="-",
        )
        entries.append(entry)
        entries_by_name[service_name] = entry

    return True, ServiceEntryListing(entries)
