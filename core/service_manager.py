from backends import dbus_backend, systemctl_backend
from core.backend_selector import get_backend
from core.service_target import validate_scope, validate_service_target
from models.service_discovery import ServiceEntryListing
from models.service_entry import ServiceEntry


def _run_service_action(action: str, scope: str, service: str):
    try:
        target = validate_service_target(scope, service)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    backend = get_backend(
        scope=target.scope,
        operation="action",
    )
    return getattr(backend, action)(target.scope, target.service)


def start_service(scope: str, service: str):
    return _run_service_action("start_service", scope, service)


def stop_service(scope: str, service: str):
    return _run_service_action("stop_service", scope, service)


def restart_service(scope: str, service: str):
    return _run_service_action("restart_service", scope, service)


def enable_service(scope: str, service: str):
    return _run_service_action("enable_service", scope, service)


def disable_service(scope: str, service: str):
    return _run_service_action("disable_service", scope, service)


def get_service_logs(scope: str, service: str, lines: int = 80):
    try:
        target = validate_service_target(scope, service)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    backend = get_backend(
        scope=target.scope,
        operation="logs",
    )
    return backend.get_service_logs(target.scope, target.service, lines)


def get_service_details(scope: str, service: str):
    try:
        target = validate_service_target(scope, service)
    except ValueError as error:
        return False, f"Invalid service target: {error}"

    backend = get_backend(
        scope=target.scope,
        operation="details",
    )
    ok, result = backend.get_unit_properties(
        target.service,
        target.scope,
    )

    if ok or backend is not dbus_backend:
        return ok, result

    fallback_ok, fallback_result = systemctl_backend.get_unit_properties(
        target.service,
        target.scope,
    )
    if fallback_ok:
        return True, fallback_result

    return (
        False,
        f"DBus failed: {result}; systemctl fallback failed: {fallback_result}",
    )


def normalize_scope(scope: str) -> str:
    return validate_scope(scope)


def _is_partial_listing(result) -> bool:
    return isinstance(result, ServiceEntryListing) and not result.complete


def _join_warnings(*messages: str) -> str:
    return "; ".join(
        message.strip()
        for message in messages
        if message and message.strip()
    )


def _partial_listing(
    entries,
    *warnings: str,
) -> ServiceEntryListing:
    return ServiceEntryListing(
        entries,
        complete=False,
        warning=_join_warnings(*warnings),
    )


def _run_read_only_with_fallback(method_name: str, scope: str):
    backend = get_backend(
        scope=scope,
        operation="listing",
    )
    method = getattr(backend, method_name)
    ok, result = method(scope)
    partial = ok and _is_partial_listing(result)

    if (ok and not partial) or backend is not dbus_backend:
        return ok, result

    fallback_method = getattr(systemctl_backend, method_name)
    fallback_ok, fallback_result = fallback_method(scope)
    fallback_partial = fallback_ok and _is_partial_listing(fallback_result)

    if fallback_ok and not fallback_partial:
        return True, fallback_result

    if fallback_ok and fallback_partial:
        if partial:
            selected = (
                fallback_result
                if len(fallback_result) >= len(result)
                else result
            )
            return (
                True,
                _partial_listing(
                    selected,
                    getattr(result, "warning", ""),
                    getattr(fallback_result, "warning", ""),
                ),
            )

        return (
            True,
            _partial_listing(
                fallback_result,
                f"DBus failed: {result}",
                getattr(fallback_result, "warning", ""),
            ),
        )

    if partial:
        return (
            True,
            _partial_listing(
                result,
                getattr(result, "warning", ""),
                f"systemctl fallback failed: {fallback_result}",
            ),
        )

    return (
        False,
        f"DBus failed: {result}; systemctl fallback failed: {fallback_result}",
    )


def list_service_entries(scope: str = "system"):
    try:
        validated_scope = validate_scope(scope)
    except ValueError as error:
        return False, str(error)

    return _run_read_only_with_fallback(
        "list_service_entries",
        validated_scope,
    )


def create_service_entry(
    name: str, service: str, scope: str = "system", **kwargs
) -> ServiceEntry:
    target = validate_service_target(
        scope,
        service,
        append_service_suffix=True,
    )
    return ServiceEntry(
        name=name.strip(),
        service=target.service,
        scope=target.scope,
        **kwargs
    )


def list_services(scope: str = "system"):
    try:
        validated_scope = validate_scope(scope)
    except ValueError as error:
        return False, str(error)

    return _run_read_only_with_fallback(
        "list_services",
        validated_scope,
    )
