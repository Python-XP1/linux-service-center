from pathlib import Path
import os
import shlex
import subprocess
import sys

# Support the documented standalone script entry point from any current
# working directory without relying on PYTHONPATH.
if __package__ in {None, ""}:
    _PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
    if _PROJECT_ROOT not in sys.path:
        sys.path.insert(0, _PROJECT_ROOT)

from core.service_target import validate_service_target


INSPECTOR_SCRIPT = "process_inspector.py"
PROC_ROOT = Path("/proc")
RESPAWN_POLICIES = {
    "always",
    "on-failure",
    "on-abnormal",
    "on-abort",
    "on-watchdog",
    "on-success",
}
GENERIC_SLICES = {
    "-.slice",
    "system.slice",
    "user.slice",
    "machine.slice",
    "app.slice",
    "session.slice",
    "background.slice",
}


class ProcessSnapshot(dict):
    """Process data plus non-serialized identity metadata from /proc."""

    def __init__(
        self,
        values: dict,
        *,
        argv: list[str] | None = None,
        start_time_ticks: int | None = None,
        snapshot_stable: bool = False,
    ):
        super().__init__(values)
        self.argv = tuple(argv or ())
        self.start_time_ticks = start_time_ticks
        self.snapshot_stable = snapshot_stable


def read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (PermissionError, FileNotFoundError, OSError):
        return ""


def read_link(path: Path) -> str:
    try:
        return os.readlink(path)
    except (PermissionError, FileNotFoundError, OSError):
        return ""


def parse_status(status: str) -> tuple[str, int]:
    name = ""
    ppid = 0
    for line in status.splitlines():
        if line.startswith("Name:"):
            name = line.partition(":")[2].strip()
        elif line.startswith("PPid:"):
            try:
                ppid = int(line.partition(":")[2].strip())
            except ValueError:
                ppid = 0
    return name, ppid


def parse_uid(status: str) -> int | None:
    for line in status.splitlines():
        if not line.startswith("Uid:"):
            continue
        fields = line.partition(":")[2].split()
        if not fields:
            return None
        try:
            return int(fields[0])
        except ValueError:
            return None
    return None


def parse_proc_stat_start_time(stat_text: str) -> int | None:
    """Return Linux /proc/<pid>/stat field 22 without misparsing comm spaces."""
    if not stat_text:
        return None

    try:
        _, remainder = stat_text.rsplit(")", 1)
    except ValueError:
        return None

    fields = remainder.strip().split()
    if len(fields) <= 19:
        return None

    try:
        return int(fields[19])
    except ValueError:
        return None


def read_process_start_time(pid: int) -> int | None:
    stat_path = PROC_ROOT / str(pid) / "stat"
    try:
        stat_text = stat_path.read_text(encoding="utf-8", errors="replace")
    except (PermissionError, FileNotFoundError, OSError):
        return None
    return parse_proc_stat_start_time(stat_text)


def parse_proc_cmdline(raw_cmdline: str) -> list[str]:
    if not raw_cmdline:
        return []

    argv = raw_cmdline.split("\x00")
    if argv and argv[-1] == "":
        argv.pop()
    return argv


def process_argv(process: dict) -> list[str]:
    argv = getattr(process, "argv", None)
    if argv is not None:
        return list(argv)
    return split_cmdline(process.get("cmdline", ""))


def get_process_info(pid: int) -> dict:
    proc_dir = PROC_ROOT / str(pid)
    start_before = read_process_start_time(pid)

    status = read_text_file(proc_dir / "status")
    if not status:
        return {}

    raw_cmdline = read_text_file(proc_dir / "cmdline")
    argv = parse_proc_cmdline(raw_cmdline)
    name, ppid = parse_status(status)

    values = {
        "pid": pid,
        "ppid": ppid,
        "uid": parse_uid(status),
        "name": name,
        "cmdline": shlex.join(argv) if argv else "",
        "exe": read_link(proc_dir / "exe"),
        "cwd": read_link(proc_dir / "cwd"),
        "cgroup": read_text_file(proc_dir / "cgroup").strip(),
    }

    start_after = read_process_start_time(pid)
    if start_before is not None and start_after != start_before:
        return {}

    stable = start_before is not None and start_after == start_before
    start_time = start_after if start_after is not None else start_before

    return ProcessSnapshot(
        values,
        argv=argv,
        start_time_ticks=start_time,
        snapshot_stable=stable,
    )


def is_inspector_process(process: dict) -> bool:
    return process.get("pid") == os.getpid() or INSPECTOR_SCRIPT in process.get(
        "cmdline", ""
    )


def list_processes() -> list[dict]:
    try:
        entries = list(PROC_ROOT.iterdir())
    except (PermissionError, FileNotFoundError, OSError):
        return []

    processes = []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        process = get_process_info(int(entry.name))
        if process and not is_inspector_process(process):
            processes.append(process)
    return processes


def find_processes_by_query(query: str) -> list[dict]:
    normalized_query = query.lower().strip()
    if not normalized_query:
        return []

    processes = list_processes()
    query_pid = int(normalized_query) if normalized_query.isdigit() else None

    if query_pid is not None:
        return [
            process
            for process in processes
            if process.get("pid") == query_pid
        ]

    matches = []
    for process in processes:
        searchable = " ".join(
            str(process.get(key, ""))
            for key in ("name", "cmdline", "exe", "cwd", "cgroup")
        ).lower()
        if normalized_query in searchable:
            matches.append(process)
    return matches


def get_parent_chain(pid: int) -> list[dict]:
    chain = []
    current_pid = pid
    seen = set()

    for _ in range(20):
        if current_pid <= 0 or current_pid in seen:
            break
        seen.add(current_pid)
        process = get_process_info(current_pid)
        if not process:
            break
        chain.append(process)
        parent_pid = process.get("ppid", 0)
        if parent_pid in (0, 1):
            break
        current_pid = parent_pid
    return chain


def parse_cgroup_entries(cgroup: str) -> list[dict]:
    """Parse cgroup v1/v2 lines while preserving controller identity."""
    entries = []

    for raw_line in cgroup.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        parts = line.split(":", 2)
        if len(parts) == 3:
            hierarchy, controllers_text, path_text = parts
            controllers = tuple(
                controller
                for controller in controllers_text.split(",")
                if controller
            )
        else:
            hierarchy = ""
            controllers = ()
            path_text = line

        segments = [segment for segment in path_text.split("/") if segment]
        if segments:
            entries.append(
                {
                    "hierarchy": hierarchy,
                    "controllers": controllers,
                    "segments": segments,
                }
            )

    return entries


def parse_cgroup_paths(cgroup: str) -> list[list[str]]:
    """Return cgroup paths as exact path segments."""
    return [
        entry["segments"]
        for entry in parse_cgroup_entries(cgroup)
    ]


def extract_cgroup_item(cgroup: str, suffix: str) -> str:
    for segments in parse_cgroup_paths(cgroup):
        for segment in reversed(segments):
            if segment.endswith(suffix):
                return segment
    return ""


def _uid_from_user_manager_segment(segment: str) -> int | None:
    if not (segment.startswith("user@") and segment.endswith(".service")):
        return None
    value = segment[len("user@"):-len(".service")]
    return int(value) if value.isdigit() else None


def _uid_from_user_slice_segment(segment: str) -> int | None:
    if not (segment.startswith("user-") and segment.endswith(".slice")):
        return None
    value = segment[len("user-"):-len(".slice")]
    return int(value) if value.isdigit() else None


def extract_user_uid(cgroup: str) -> int | None:
    paths = parse_cgroup_paths(cgroup)

    # The user@UID.service boundary is authoritative for the user manager.
    for segments in paths:
        for segment in segments:
            uid = _uid_from_user_manager_segment(segment)
            if uid is not None:
                return uid

    for segments in paths:
        for segment in segments:
            uid = _uid_from_user_slice_segment(segment)
            if uid is not None:
                return uid

    return None


def extract_user_service_unit(cgroup: str) -> str:
    for segments in parse_cgroup_paths(cgroup):
        boundary_index = None
        for index, segment in enumerate(segments):
            if _uid_from_user_manager_segment(segment) is not None:
                boundary_index = index
                break

        candidates = (
            segments[boundary_index + 1:]
            if boundary_index is not None
            else segments
        )
        for segment in reversed(candidates):
            if segment.endswith(".service") and not segment.startswith("user@"):
                return segment

    return ""


def _nearest_segment(segments: list[str], suffix: str) -> str:
    for segment in reversed(segments):
        if segment.endswith(suffix):
            return segment
    return ""


def _first_unit_boundary(
    segments: list[str],
) -> tuple[int | None, str]:
    for index, segment in enumerate(segments):
        if segment.endswith(".service") or segment.endswith(".scope"):
            return index, segment
    return None, ""


def _contains_nested_manager_structure(segments: list[str]) -> bool:
    return any(
        segment.endswith((".service", ".scope", ".slice"))
        for segment in segments
    )


def _delegated_manager(
    *,
    slice_name: str,
    uid: int | None,
    boundary: str,
) -> dict:
    return {
        "type": "delegated-cgroup",
        "unit": "",
        "slice": slice_name,
        "uid": uid,
        "boundary": boundary,
        "description": (
            "Process is below a systemd service/scope boundary with a nested "
            "manager-like cgroup tree; host-unit ownership is not inferred."
        ),
    }


def _classify_cgroup_path(segments: list[str]) -> dict | None:
    """Classify one cgroup path without crossing systemd manager boundaries."""
    user_boundary_index = None
    user_boundary_uid = None

    for index, segment in enumerate(segments):
        uid = _uid_from_user_manager_segment(segment)
        if uid is not None:
            user_boundary_index = index
            user_boundary_uid = uid
            break

    outer_boundary_index, outer_boundary = _first_unit_boundary(segments)
    if (
        user_boundary_index is not None
        and outer_boundary_index is not None
        and outer_boundary_index < user_boundary_index
    ):
        return _delegated_manager(
            slice_name=_nearest_segment(
                segments[:outer_boundary_index],
                ".slice",
            ),
            uid=None,
            boundary=outer_boundary,
        )

    if user_boundary_index is not None:
        inner = segments[user_boundary_index + 1:]
        boundary_index, boundary = _first_unit_boundary(inner)
        inner_slice = _nearest_segment(
            inner[:boundary_index] if boundary_index is not None else inner,
            ".slice",
        )

        if boundary_index is not None and boundary.endswith(".service"):
            nested = inner[boundary_index + 1:]
            if _contains_nested_manager_structure(nested):
                return _delegated_manager(
                    slice_name=inner_slice,
                    uid=user_boundary_uid,
                    boundary=boundary,
                )
            return {
                "type": "systemd-user",
                "unit": boundary,
                "slice": inner_slice,
                "uid": user_boundary_uid,
                "description": "Managed by systemd as a user service.",
            }

        if boundary_index is not None and boundary.endswith(".scope"):
            return {
                "type": "user-session",
                "unit": "",
                "slice": inner_slice,
                "uid": user_boundary_uid,
                "description": "Running inside a user session or application scope.",
            }

        if inner:
            return {
                "type": "user-session",
                "unit": "",
                "slice": inner_slice,
                "uid": user_boundary_uid,
                "description": "Running inside a user session or application scope.",
            }

        # The user@UID.service unit itself belongs to the system manager.
        return {
            "type": "systemd-system",
            "unit": segments[user_boundary_index],
            "slice": _nearest_segment(
                segments[:user_boundary_index],
                ".slice",
            ),
            "uid": user_boundary_uid,
            "description": "Managed by systemd as a system service.",
        }

    user_slice_uid = None
    user_slice_index = None
    has_user_root = False
    for index, segment in enumerate(segments):
        if segment == "user.slice":
            has_user_root = True
        uid = _uid_from_user_slice_segment(segment)
        if uid is not None:
            user_slice_uid = uid
            user_slice_index = index

    # Compatibility with layouts that expose user-owned cgroups below
    # user.slice without the explicit user@UID.service manager boundary.
    if has_user_root and user_slice_uid is not None:
        inner = (
            segments[user_slice_index + 1:]
            if user_slice_index is not None
            else segments
        )
        boundary_index, boundary = _first_unit_boundary(inner)
        inner_slice = _nearest_segment(
            inner[:boundary_index] if boundary_index is not None else inner,
            ".slice",
        )

        if boundary_index is not None and boundary.endswith(".service"):
            nested = inner[boundary_index + 1:]
            if _contains_nested_manager_structure(nested):
                return _delegated_manager(
                    slice_name=inner_slice,
                    uid=user_slice_uid,
                    boundary=boundary,
                )
            return {
                "type": "systemd-user",
                "unit": boundary,
                "slice": inner_slice,
                "uid": user_slice_uid,
                "description": "Managed by systemd as a user service.",
            }

        return {
            "type": "user-session",
            "unit": "",
            "slice": inner_slice,
            "uid": user_slice_uid,
            "description": "Running inside a user session or application scope.",
        }

    boundary_index, boundary = _first_unit_boundary(segments)
    if boundary_index is None:
        return None

    slice_name = _nearest_segment(
        segments[:boundary_index],
        ".slice",
    )

    if boundary.endswith(".scope"):
        return _delegated_manager(
            slice_name=slice_name,
            uid=None,
            boundary=boundary,
        )

    nested = segments[boundary_index + 1:]
    if _contains_nested_manager_structure(nested):
        return _delegated_manager(
            slice_name=slice_name,
            uid=None,
            boundary=boundary,
        )

    return {
        "type": "systemd-system",
        "unit": boundary,
        "slice": slice_name,
        "uid": None,
        "description": "Managed by systemd as a system service.",
    }


def detect_manager(process: dict) -> dict:
    cgroup = process.get("cgroup", "")
    cmdline = process.get("cmdline", "")
    ppid = process.get("ppid", 0)

    entries = parse_cgroup_entries(cgroup)
    systemd_v1_entries = [
        entry
        for entry in entries
        if "name=systemd" in entry["controllers"]
    ]
    if systemd_v1_entries:
        candidates = systemd_v1_entries
    else:
        unified_v2_entries = [
            entry
            for entry in entries
            if entry["hierarchy"] == "0" and not entry["controllers"]
        ]
        candidates = unified_v2_entries or entries

    for entry in candidates:
        manager = _classify_cgroup_path(entry["segments"])
        if manager is not None:
            return manager

    if "app.py" in cmdline:
        manager_type = "application-managed"
        description = "Likely managed by an application or custom launcher."
    elif ppid > 1:
        manager_type = "child-process"
        description = "Child process of another process."
    else:
        manager_type = "unknown"
        description = "No clear process manager detected."

    return {
        "type": manager_type,
        "unit": "",
        "slice": "",
        "uid": None,
        "description": description,
    }


def detect_process_owner(manager: dict) -> str:
    labels = {
        "systemd-system": "systemd system service",
        "systemd-user": "systemd user service",
        "user-session": "systemd user session",
        "application-managed": "application-managed process",
        "child-process": "child process",
        "delegated-cgroup": "delegated cgroup subtree",
    }
    return labels.get(manager.get("type", ""), "unknown")


def run_command(command: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(command, text=True, capture_output=True, timeout=10)
    except (PermissionError, FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def systemctl_base(manager_type: str) -> list[str]:
    if manager_type == "systemd-user":
        return ["systemctl", "--user"]
    return ["systemctl"]


def validated_manager_service_unit(manager: dict) -> str:
    manager_type = manager.get("type", "")
    scope = "user" if manager_type == "systemd-user" else "system"
    try:
        target = validate_service_target(
            scope,
            manager.get("unit", ""),
        )
    except ValueError:
        return ""
    return target.service


def parse_systemctl_properties(output: str) -> dict[str, str]:
    properties = {}
    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if separator and key:
            properties[key.strip()] = value.strip()
    return properties


def classify_systemd_unit_health(
    load_state: str,
    active_state: str,
    sub_state: str,
) -> dict:
    load_state = (load_state or "").strip()
    active_state = (active_state or "").strip()
    sub_state = (sub_state or "").strip()

    if not load_state:
        return {
            "unit_exists": None,
            "health": "unknown",
            "warning": "Systemd returned no LoadState; unit health is unknown.",
        }

    if load_state == "not-found":
        return {
            "unit_exists": False,
            "health": "orphaned",
            "warning": (
                "Systemd explicitly reported LoadState=not-found for the unit "
                "referenced by this process cgroup."
            ),
        }

    if load_state != "loaded":
        return {
            "unit_exists": True,
            "health": "unknown",
            "warning": (
                f"Systemd reported LoadState={load_state}; runtime health is unknown."
            ),
        }

    if active_state == "active":
        return {
            "unit_exists": True,
            "health": "healthy",
            "warning": "",
        }

    if active_state == "failed":
        detail = f"/{sub_state}" if sub_state else ""
        return {
            "unit_exists": True,
            "health": "failed",
            "warning": (
                f"Unit is loaded but ActiveState=failed{detail}; it is not healthy."
            ),
        }

    if active_state == "inactive":
        detail = f"/{sub_state}" if sub_state else ""
        return {
            "unit_exists": True,
            "health": "inactive",
            "warning": (
                f"Unit is loaded but ActiveState=inactive{detail}; it is not active."
            ),
        }

    if not active_state:
        return {
            "unit_exists": True,
            "health": "unknown",
            "warning": (
                "Unit is loaded but systemd returned no ActiveState; runtime health "
                "is unknown."
            ),
        }

    detail = f"/{sub_state}" if sub_state else ""
    return {
        "unit_exists": True,
        "health": "unknown",
        "warning": (
            f"Unit is loaded with ActiveState={active_state}{detail}; runtime health "
            "is not classified as healthy."
        ),
    }


def can_query_systemd_manager(manager: dict) -> bool:
    manager_type = manager.get("type", "")
    if manager_type == "systemd-system":
        return True
    if manager_type != "systemd-user":
        return False

    uid = manager.get("uid")
    return uid is None or uid == os.getuid()


def verify_systemd_unit(manager: dict) -> dict:
    manager = manager.copy()
    manager_type = manager.get("type", "")
    unit = manager.get("unit", "")

    if manager_type not in {"systemd-system", "systemd-user"} or not unit:
        manager.update(unit_exists=None, health="unknown", warning="")
        return manager

    validated_unit = validated_manager_service_unit(manager)
    if not validated_unit:
        manager.update(
            unit_exists=None,
            health="unknown",
            warning="Unsafe or unsupported systemd service target from cgroup.",
        )
        return manager
    unit = validated_unit

    if not can_query_systemd_manager(manager):
        uid = manager.get("uid")
        manager.update(
            unit_exists=None,
            health="unknown",
            warning=(
                f"User unit belongs to UID {uid}; the current process cannot safely "
                "query that user's systemd manager."
            ),
        )
        return manager

    command = systemctl_base(manager_type) + [
        "show",
        "--property=LoadState",
        "--property=ActiveState",
        "--property=SubState",
        "--no-pager",
        "--",
        unit,
    ]
    result = run_command(command)

    if result is None:
        manager.update(
            unit_exists=None,
            health="unknown",
            warning="Systemd unit verification could not be completed.",
        )
        return manager

    if result.returncode != 0:
        manager.update(
            unit_exists=None,
            health="unknown",
            warning="systemctl show failed; unit health is unknown.",
        )
        return manager

    properties = parse_systemctl_properties(result.stdout)
    load_state = properties.get("LoadState", "")
    active_state = properties.get("ActiveState", "")
    sub_state = properties.get("SubState", "")

    manager.update(
        load_state=load_state,
        active_state=active_state,
        sub_state=sub_state,
    )
    manager.update(
        classify_systemd_unit_health(
            load_state,
            active_state,
            sub_state,
        )
    )
    return manager


def detect_restart_policy(manager: dict) -> str:
    manager_type = manager.get("type", "")
    unit = manager.get("unit", "")
    if manager_type not in {"systemd-system", "systemd-user"} or not unit:
        return "unknown"
    unit = validated_manager_service_unit(manager)
    if not unit:
        return "unknown"
    if not can_query_systemd_manager(manager):
        return "unknown"
    if manager.get("health") in {"unknown", "orphaned"}:
        return "unknown"

    command = systemctl_base(manager_type) + [
        "show",
        "--property=Restart",
        "--value",
        "--",
        unit,
    ]
    result = run_command(command)
    if result is None or result.returncode != 0:
        return "unknown"
    policy = result.stdout.strip()
    return policy if policy in RESPAWN_POLICIES | {"no"} else "unknown"


def split_cmdline(cmdline: str) -> list[str]:
    if not cmdline:
        return []
    try:
        return shlex.split(cmdline)
    except ValueError:
        return cmdline.split()


def choose_respawn_search_term(process: dict) -> str:
    """Choose an environment-neutral term that identifies the launched program."""
    parts = process_argv(process)
    cwd = process.get("cwd", "")

    if parts:
        executable_name = Path(parts[0]).name.lower()
        arguments = parts[1:]

        if executable_name.startswith("python"):
            for argument in arguments:
                if argument.startswith("-"):
                    continue
                candidate = Path(argument)
                if not candidate.is_absolute() and cwd:
                    candidate = Path(cwd) / candidate
                return str(candidate)

        for argument in arguments:
            if argument.startswith("/"):
                return argument

    return process.get("exe", "") or (parts[0] if parts else str(process.get("pid", 0)))


def build_respawn_test_commands(process: dict, manager: dict | None = None) -> list[str]:
    if manager and manager.get("type") in {"systemd-system", "systemd-user"}:
        unit = manager.get("unit", "")
        if not unit or not can_query_systemd_manager(manager):
            return []
        base = systemctl_base(manager["type"])
        return [
            shlex.join(base + [
                "show", "--property=Restart,MainPID,Type,ExitType,RestartUSec,NRestarts,"
                "SuccessExitStatus,RestartPreventExitStatus,RestartForceExitStatus,"
                "StartLimitIntervalUSec,StartLimitBurst", "--", unit,
            ]),
            shlex.join(base + ["status", "--no-pager", "--", unit]),
        ]

    pid = process.get("pid", 0)
    search_term = choose_respawn_search_term(process)
    inspector_command = shlex.join(
        ["python", "diagnostics/process_inspector.py", search_term]
    )

    # Do not generate a raw "kill PID" recipe for unmanaged processes. Even a
    # snapshot that was stable during collection can become stale before the
    # user copies a command, and Linux may already have reused the PID.
    return [
        shlex.join(["ps", "-fp", str(pid)]),
        inspector_command,
    ]


def is_safe_slice_target(slice_name: str) -> bool:
    if not slice_name or slice_name in GENERIC_SLICES:
        return False
    if slice_name.startswith("user-") and slice_name.endswith(".slice"):
        return False
    return True


def build_slice_recovery_commands(manager: dict) -> list[str]:
    slice_name = manager.get("slice", "")
    manager_type = manager.get("type", "")
    if not is_safe_slice_target(slice_name):
        return []
    if not can_query_systemd_manager(manager):
        return []

    if manager_type == "systemd-user":
        return [
            shlex.join(["systemctl", "--user", "status", "--", slice_name])
        ]
    if manager_type == "systemd-system":
        return [
            shlex.join(["systemctl", "status", "--", slice_name])
        ]
    return []


def build_suggested_commands(process: dict, manager: dict) -> list[str]:
    manager_type = manager.get("type", "")
    unit = manager.get("unit", "")
    pid = process.get("pid", 0)
    ppid = process.get("ppid", 0)

    process_commands = [f"ps -fp {pid}", f"pstree -sp {pid}"]
    if manager_type in {"application-managed", "child-process"} and ppid > 1:
        process_commands.insert(1, f"ps -fp {ppid}")

    if manager_type in {"systemd-system", "systemd-user"} and unit:
        if not can_query_systemd_manager(manager):
            return process_commands

        system_prefix = (
            ["systemctl", "--user"]
            if manager_type == "systemd-user"
            else ["sudo", "systemctl"]
        )
        read_system_prefix = (
            ["systemctl", "--user"]
            if manager_type == "systemd-user"
            else ["systemctl"]
        )
        journal_prefix = (
            ["journalctl", "--user"]
            if manager_type == "systemd-user"
            else ["sudo", "journalctl"]
        )
        health = manager.get("health", "unknown")

        if health == "healthy":
            return [
                shlex.join(system_prefix + ["status", "--", unit]),
                shlex.join(system_prefix + ["stop", "--", unit]),
                shlex.join(system_prefix + ["disable", "--", unit]),
                shlex.join(
                    journal_prefix
                    + ["-u", unit, "-n", "80", "--no-pager"]
                ),
            ]

        cgls = (
            ["systemd-cgls", "--user"]
            if manager_type == "systemd-user"
            else ["systemd-cgls"]
        )
        return [
            shlex.join(system_prefix + ["status", "--", unit]),
            shlex.join(
                journal_prefix
                + ["-u", unit, "-n", "80", "--no-pager"]
            ),
            shlex.join(read_system_prefix + ["list-units", "--all"]),
            shlex.join(read_system_prefix + ["list-unit-files"]),
            shlex.join(cgls),
        ]

    return process_commands


def build_recovery_advice(manager: dict) -> dict:
    manager_type = manager.get("type", "")
    unit = manager.get("unit", "")
    slice_name = manager.get("slice", "")
    health = manager.get("health", "unknown")
    restart_policy = manager.get("restart_policy", "unknown")

    if health == "orphaned":
        details = [
            f"Unit from cgroup: {unit}",
            "systemd explicitly reported LoadState=not-found for this unit.",
            "The process may be attached to a stale cgroup or a removed transient unit.",
        ]
        order = ["List loaded units and unit files.", "Inspect the cgroup tree."]
        if is_safe_slice_target(slice_name):
            details.append(f"Surrounding slice: {slice_name}")
            order.append("Inspect the surrounding slice and confirm its full process scope.")
        order.append(
            "Do not stop a slice or restart a manager until the affected process scope is understood."
        )
        return {
            "summary": (
                "Process belongs to a service cgroup whose unit was explicitly "
                "reported as not-found."
            ),
            "details": details,
            "recommended_order": order,
        }

    if (
        manager_type in {"systemd-user", "systemd-system"}
        and health == "unknown"
    ):
        details = [f"Unit from cgroup: {unit}"]
        if manager.get("warning"):
            details.append(manager["warning"])
        details.append(
            "No orphaned-unit conclusion is made while verification is inconclusive."
        )
        return {
            "summary": "Systemd unit verification is inconclusive.",
            "details": details,
            "recommended_order": [
                "Use only read-only status, journal and cgroup inspection first.",
                "Do not use destructive recovery steps until the unit identity and manager are verified.",
            ],
        }

    if manager_type in {"systemd-user", "systemd-system"}:
        expectations = {
            "no": "Restart=no: no automatic restart from this policy.",
            "always": "Restart=always: restart expected after SIGTERM or SIGKILL.",
            "on-success": "Restart=on-success: restart expected after SIGTERM, not SIGKILL.",
            "on-failure": "Restart=on-failure: restart expected after SIGKILL, not SIGTERM.",
            "on-abnormal": "Restart=on-abnormal: restart expected after SIGKILL, not SIGTERM.",
            "on-abort": "Restart=on-abort: restart expected after SIGKILL, not SIGTERM.",
            "on-watchdog": "Restart=on-watchdog: only a watchdog timeout triggers restart.",
        }
        return {
            "summary": expectations.get(
                restart_policy, "Restart behavior unknown: effective policy unavailable."
            ),
            "details": [
                f"Unit: {unit}",
                "This estimate assumes the main process exits from the signal, standard "
                "exit-status settings and Type other than oneshot. Process identity must be "
                "re-verified immediately before any manually chosen signal.",
                "A child process exiting alone may not trigger a service restart; "
                "compare the PID with MainPID and check ExitType.",
                "SuccessExitStatus, RestartPreventExitStatus and RestartForceExitStatus "
                "can change the outcome. RestartUSec and start limits can delay or block it.",
                "A program may handle SIGTERM itself. Other supervisors or activation "
                "sources may also start it again. systemctl stop suppresses policy restarts.",
            ],
            "recommended_order": [
                "Run the read-only respawn checks to inspect the effective settings.",
                "Compare MainPID and NRestarts before and after an independently planned "
                "manual test; allow for RestartUSec. These checks do not terminate anything.",
            ],
        }

    if manager_type == "application-managed":
        return {
            "summary": "Process may be managed by an application or launcher script.",
            "details": [
                "Look at the parent process and command line.",
                "The application may restart child processes itself.",
            ],
            "recommended_order": [
                "Inspect the parent process.",
                "Stop the parent process or launcher.",
                "Run the respawn test again.",
            ],
        }

    return {
        "summary": "No specific recovery advice available.",
        "details": ["Use process information and parent chain for manual analysis."],
        "recommended_order": ["Inspect the process.", "Inspect the parent chain."],
    }


def build_group_key(process: dict, manager: dict) -> str:
    manager_type = manager.get("type", "")
    uid = manager.get("uid")

    if manager_type in {"systemd-user", "user-session"} and uid is not None:
        prefix = f"{manager_type}:uid={uid}"
    else:
        prefix = manager_type

    if manager.get("unit"):
        return f"{prefix}:{manager.get('unit', '')}"
    if manager.get("slice"):
        return f"{prefix}:{manager.get('slice', '')}"
    return f"pid:{process.get('pid', 0)}"


def build_confidence_score(
    manager: dict,
    parent_chain: list[dict],
    process: dict | None = None,
) -> dict:
    score = 0
    signals = []
    warnings = []

    # These weights are heuristic evidence, not independent probabilities.
    # Unit and slice evidence both originate from cgroup data, so their combined
    # contribution is deliberately lower than in the original implementation.
    checks = [
        (bool(manager.get("unit")), 25, "Systemd unit was detected from cgroup."),
        (
            manager.get("type") != "unknown",
            20,
            f"Manager type detected: {manager.get('type', '')}.",
        ),
        (bool(manager.get("slice")), 5, "Systemd slice was detected from cgroup."),
        (
            manager.get("restart_policy") != "unknown",
            20,
            f"Restart policy detected: {manager.get('restart_policy', '')}.",
        ),
        (bool(parent_chain), 15, "Parent chain was resolved."),
        (manager.get("health") == "healthy", 15, "Systemd unit appears healthy."),
    ]
    for condition, points, signal in checks:
        if condition:
            score += points
            signals.append(signal)

    if manager.get("health") == "orphaned":
        warnings.append("Unit from cgroup is not loaded.")
        warnings.append("systemd explicitly reported LoadState=not-found.")
    if (
        manager.get("type") in {"systemd-system", "systemd-user"}
        and manager.get("health") == "unknown"
    ):
        warnings.append("Systemd unit verification is inconclusive.")
        score = min(score, 60)
    if manager.get("type") == "unknown":
        warnings.append("No clear process manager detected.")
    if not parent_chain:
        warnings.append("Parent chain could not be resolved.")

    if isinstance(process, ProcessSnapshot) and not process.snapshot_stable:
        warnings.append("Process start time could not be verified across the snapshot.")
        score = min(score, 50)

    return {
        "score": min(score, 100),
        "signals": signals,
        "warnings": warnings,
        "kind": "heuristic",
        "is_probability": False,
        "note": "Heuristic evidence score; not a calibrated probability.",
    }


def analyze_query(query: str) -> list[dict]:
    """Compatibility entry point delegating to the shared production analyzer."""
    from diagnostics.process_analysis import analyze_query as shared_analyze_query

    return shared_analyze_query(query)


def group_results(results: list[dict]) -> list[dict]:
    groups = []
    by_key = {}

    for result in results:
        key = result.get("group_key", "")
        if key not in by_key:
            group = {
                "group_key": key,
                "primary": result,
                "primary_reason": "first-match",
                "process_count": 0,
                "pids": [],
                "processes": [],
                "_results": [],
            }
            by_key[key] = group
            groups.append(group)

        group = by_key[key]
        process = result.get("process", {})
        group["process_count"] += 1
        group["pids"].append(process.get("pid", 0))
        group["processes"].append(process)
        group["_results"].append(result)

        main_pid = result.get("manager", {}).get("main_pid")
        if main_pid and process.get("pid") == main_pid:
            group["primary"] = result
            group["primary_reason"] = "systemd-main-pid"

    for group in groups:
        if group["primary_reason"] == "first-match":
            group_pids = set(group["pids"])
            root_candidates = [
                result
                for result in group["_results"]
                if result.get("process", {}).get("ppid", 0) > 0
                and result.get("process", {}).get("ppid", 0) not in group_pids
            ]
            if len(root_candidates) == 1:
                group["primary"] = root_candidates[0]
                group["primary_reason"] = "group-root"

        del group["_results"]

    return groups


def print_list(title: str, values: list[str], prefix: str = "    - ") -> None:
    print(title)
    if values:
        for value in values:
            print(f"{prefix}{value}")
    else:
        print(f"{prefix}None")


def print_process_result(result: dict) -> None:
    process = result.get("process", {})
    manager = result.get("manager", {})
    confidence = result.get("confidence", {})
    advice = result.get("recovery_advice", {})

    print("Process:")
    for label, key in (
        ("PID", "pid"),
        ("PPID", "ppid"),
        ("UID", "uid"),
        ("Name", "name"),
        ("Command", "cmdline"),
        ("Exe", "exe"),
        ("CWD", "cwd"),
        ("Cgroup", "cgroup"),
    ):
        print(f"  {label}: {process.get(key, '')}")
    print(f"  Owner hint: {result.get('owner_hint', '')}")

    print("Detected manager:")
    print(f"  Type: {manager.get('type', '')}")
    print(f"  Unit: {manager.get('unit', '')}")
    if manager.get("slice"):
        print(f"  Slice: {manager.get('slice', '')}")
    print(f"  Description: {manager.get('description', '')}")
    print(f"  Health: {manager.get('health', 'unknown').title()}")
    print(f"  Restart policy: {manager.get('restart_policy', 'unknown')}")
    if manager.get("main_pid"):
        print(f"  MainPID: {manager.get('main_pid')}")
    if manager.get("restart_policy") in RESPAWN_POLICIES:
        print(
            "  Respawn risk: This process may restart automatically due to its "
            "systemd Restart= policy."
        )
    if manager.get("warning"):
        print(f"  Warning: {manager.get('warning')}")

    print("Heuristic assessment:")
    print(f"  Score: {confidence.get('score', 0)}/100 (not a probability)")
    print_list("  Signals:", confidence.get("signals", []))
    print_list("  Warnings:", confidence.get("warnings", []))

    print_list("Suggested commands:", result.get("suggested_commands", []), "  ")

    print("Respawn test:")
    commands = result.get("respawn_test_commands", [])
    if commands:
        for index, command in enumerate(commands, 1):
            print(f"  {index}. {command}")
    else:
        print("  None")

    slice_commands = result.get("slice_recovery_commands", [])
    if slice_commands:
        print("Slice inspection:")
        for index, command in enumerate(slice_commands, 1):
            print(f"  {index}. {command}")

    if advice:
        print("Recovery advisor:")
        print(f"  Summary: {advice.get('summary', '')}")
        print_list("  Details:", advice.get("details", []))
        print("  Recommended order:")
        recommendations = advice.get("recommended_order", [])
        if recommendations:
            for index, item in enumerate(recommendations, 1):
                print(f"    {index}. {item}")
        else:
            print("    None")

    print("Parent chain:")
    parents = result.get("parent_chain", [])
    if parents:
        for parent in parents:
            print(
                f"  {parent.get('pid', 0)} -> "
                f"{parent.get('name', '')} -> "
                f"{parent.get('cmdline', '')}"
            )
    else:
        print("  None")


def print_group_result(group: dict) -> None:
    print("=" * 72)
    print("Process group:")
    print(f"  Key: {group.get('group_key', '')}")
    print(f"  Process count: {group.get('process_count', 0)}")
    print("  PIDs: " + ", ".join(str(pid) for pid in group.get("pids", [])))
    if group.get("primary_reason"):
        print(f"  Primary selection: {group.get('primary_reason')}")
    print()

    primary = group.get("primary", {})
    print_process_result(primary)

    primary_pid = primary.get("process", {}).get("pid")
    related = [
        process
        for process in group.get("processes", [])
        if process.get("pid") != primary_pid
    ]
    if related:
        print("Related processes:")
        for process in related:
            print(
                f"  {process.get('pid', 0)} -> "
                f"{process.get('name', '')} -> "
                f"{process.get('cmdline', '')}"
            )


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python diagnostics/process_inspector.py <query>")
        return

    query = " ".join(sys.argv[1:]).strip()

    # Runtime import avoids an import cycle while ensuring the standalone
    # entry point uses the same cached analysis path as the GUI and CLI.
    from diagnostics.process_analysis import analyze_query as cached_analyze_query

    results = cached_analyze_query(query)
    if not results:
        print("No matching processes found.")
        return

    for group in group_results(results):
        print_group_result(group)


if __name__ == "__main__":
    main()
