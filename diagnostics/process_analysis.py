"""Cached, cancellable Process Inspector analysis orchestration."""

from collections.abc import Callable

from diagnostics import process_inspector as inspector


CancelCheck = Callable[[], bool]


def _cancelled(should_cancel: CancelCheck | None) -> bool:
    return bool(should_cancel and should_cancel())


def manager_cache_key(manager: dict) -> tuple[str, int | None, str] | None:
    manager_type = manager.get("type", "")
    unit = manager.get("unit", "")

    if manager_type not in {"systemd-system", "systemd-user"} or not unit:
        return None

    uid = manager.get("uid") if manager_type == "systemd-user" else None
    return manager_type, uid, unit


def _parse_systemctl_properties(output: str) -> dict[str, str]:
    properties = {}

    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if not separator or not key:
            continue
        properties[key.strip()] = value.strip()

    return properties


def inspect_manager_unit(
    manager: dict,
    should_cancel: CancelCheck | None = None,
) -> dict:
    """Resolve health, restart policy and MainPID in one bounded systemctl call."""
    resolved = manager.copy()
    manager_type = resolved.get("type", "")
    unit = resolved.get("unit", "")

    resolved.setdefault("main_pid", 0)
    resolved["restart_policy"] = "unknown"

    if manager_type not in {"systemd-system", "systemd-user"} or not unit:
        resolved.update(unit_exists=None, health="unknown", warning="")
        return resolved

    validated_unit = inspector.validated_manager_service_unit(resolved)
    if not validated_unit:
        resolved.update(
            unit_exists=None,
            health="unknown",
            warning="Unsafe or unsupported systemd service target from cgroup.",
        )
        return resolved
    unit = validated_unit

    if not inspector.can_query_systemd_manager(resolved):
        uid = resolved.get("uid")
        resolved.update(
            unit_exists=None,
            health="unknown",
            warning=(
                f"User unit belongs to UID {uid}; the current process cannot safely "
                "query that user's systemd manager."
            ),
        )
        return resolved

    if _cancelled(should_cancel):
        return resolved

    command = inspector.systemctl_base(manager_type) + [
        "show",
        "--property=LoadState",
        "--property=ActiveState",
        "--property=SubState",
        "--property=Restart",
        "--property=MainPID",
        "--no-pager",
        "--",
        unit,
    ]
    result = inspector.run_command(command)

    if _cancelled(should_cancel):
        return resolved

    if result is None:
        resolved.update(
            unit_exists=None,
            health="unknown",
            warning="Systemd unit verification could not be completed.",
        )
        return resolved

    if result.returncode != 0:
        resolved.update(
            unit_exists=None,
            health="unknown",
            warning="systemctl show failed; unit health is unknown.",
        )
        return resolved

    properties = inspector.parse_systemctl_properties(result.stdout)
    load_state = properties.get("LoadState", "")
    active_state = properties.get("ActiveState", "")
    sub_state = properties.get("SubState", "")

    try:
        main_pid = int(properties.get("MainPID", "0"))
    except ValueError:
        main_pid = 0
    resolved["main_pid"] = main_pid if main_pid > 0 else 0

    resolved.update(
        load_state=load_state,
        active_state=active_state,
        sub_state=sub_state,
    )
    resolved.update(
        inspector.classify_systemd_unit_health(
            load_state,
            active_state,
            sub_state,
        )
    )

    policy = properties.get("Restart", "")
    if load_state == "loaded" and policy in inspector.RESPAWN_POLICIES | {"no"}:
        resolved["restart_policy"] = policy

    return resolved


def analyze_query(
    query: str,
    should_cancel: CancelCheck | None = None,
) -> list[dict]:
    """Analyze matching processes with per-unit caching and cooperative cancellation."""
    results = []
    manager_cache: dict[tuple[str, int | None, str], dict] = {}

    for process in inspector.find_processes_by_query(query):
        if _cancelled(should_cancel):
            break

        detected_manager = inspector.detect_manager(process)
        key = manager_cache_key(detected_manager)

        if key is not None and key in manager_cache:
            manager = manager_cache[key].copy()
        else:
            manager = inspect_manager_unit(
                detected_manager,
                should_cancel=should_cancel,
            )
            if _cancelled(should_cancel):
                break
            if key is not None:
                manager_cache[key] = manager.copy()

        if _cancelled(should_cancel):
            break

        parent_chain = inspector.get_parent_chain(process.get("ppid", 0))

        if _cancelled(should_cancel):
            break

        results.append(
            {
                "process": process,
                "owner_hint": inspector.detect_process_owner(manager),
                "manager": manager,
                "group_key": inspector.build_group_key(process, manager),
                "confidence": inspector.build_confidence_score(
                    manager,
                    parent_chain,
                    process,
                ),
                "suggested_commands": inspector.build_suggested_commands(
                    process,
                    manager,
                ),
                "respawn_test_commands": inspector.build_respawn_test_commands(
                    process,
                    manager,
                ),
                "slice_recovery_commands": inspector.build_slice_recovery_commands(
                    manager
                ),
                "recovery_advice": inspector.build_recovery_advice(manager),
                "parent_chain": parent_chain,
            }
        )

    return results
