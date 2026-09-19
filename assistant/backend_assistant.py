from backends import dbus_backend
from core.backend_selector import get_backend


def get_backend_info() -> dict:
    backend = get_backend(
        scope="system",
        operation="listing",
    )
    backend_name = "dbus" if backend is dbus_backend else "systemctl"

    if backend_name == "dbus":
        notes = (
            "Using DBus for system-scope read-only discovery when available; "
            "mutating actions use systemctl."
        )
    else:
        notes = "Using systemctl subprocess backend."

    return {
        "active_backend": backend_name,
        "module": backend.__name__,
        "supports_user_services": True,
        "supports_system_services": True,
        "supports_live_updates": False,
        "supports_events": False,
        "supports_dbus": backend_name == "dbus",
        "notes": notes,
    }


def print_backend_info() -> None:
    info = get_backend_info()

    print("Backend information")
    print("-------------------")

    for key, value in info.items():
        print(f"{key}: {value}")
