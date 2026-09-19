import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backends import dbus_backend, systemctl_backend
from core.service_target import validate_scope


ACTIVE_BACKEND = "dbus"
READ_ONLY_DBUS_OPERATIONS = frozenset({"listing", "details"})


def get_backend(
    preferred=None,
    *,
    scope: str = "system",
    operation: str = "listing",
):
    """Select a backend per scope and operation.

    D-Bus is only considered for read-only operations. Mutating actions and
    logs deliberately use the systemctl/journalctl backend directly so they are
    never retried automatically through a second transport.
    """
    validated_scope = validate_scope(scope)
    selected = preferred or ACTIVE_BACKEND

    if selected != "dbus":
        return systemctl_backend

    if operation not in READ_ONLY_DBUS_OPERATIONS:
        return systemctl_backend

    ok, _ = dbus_backend.is_dbus_available(validated_scope)
    if ok:
        return dbus_backend

    return systemctl_backend


def get_backend_name(
    preferred=None,
    *,
    scope: str = "system",
    operation: str = "listing",
):
    backend = get_backend(
        preferred,
        scope=scope,
        operation=operation,
    )
    return "dbus" if backend is dbus_backend else "systemctl"


if __name__ == "__main__":
    for scope in ("system", "user"):
        backend = get_backend("dbus", scope=scope, operation="listing")
        print(f"{scope} backend:", backend.__name__)
        print(
            f"{scope} selected:",
            get_backend_name("dbus", scope=scope, operation="listing"),
        )
