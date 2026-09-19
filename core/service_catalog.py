from dataclasses import dataclass, replace

from core.config_loader import load_services
from core.service_manager import list_service_entries
from core.service_target import validate_scope
from models.service_entry import ServiceEntry


@dataclass
class ServiceCatalog:
    services: list[ServiceEntry]
    system_available: bool
    system_error: str = ""
    user_available: bool = True
    user_error: str = ""
    system_complete: bool = True
    user_complete: bool = True


def is_valid_service(service: ServiceEntry) -> bool:
    return bool(
        service.service
        and service.service != "●"
        and service.service != "not-found"
    )


def merge_saved_and_runtime(
    saved: ServiceEntry,
    runtime: ServiceEntry,
) -> ServiceEntry:
    """Keep saved metadata while taking volatile state from live discovery."""
    return replace(
        saved,
        name=saved.name or runtime.name,
        status=runtime.status,
        startup=runtime.startup,
        uptime=runtime.uptime,
    )


def load_service_catalog() -> ServiceCatalog:
    """Load saved, system and user services and merge duplicates by scope/unit."""
    services_by_key: dict[tuple[str, str], ServiceEntry] = {}
    saved_keys: set[tuple[str, str]] = set()

    for service in load_services():
        if not is_valid_service(service):
            continue

        key = (service.scope, service.service)
        services_by_key[key] = service
        saved_keys.add(key)

    def add_runtime(service: ServiceEntry) -> None:
        if not is_valid_service(service):
            return

        key = (service.scope, service.service)
        existing = services_by_key.get(key)

        if existing is not None and key in saved_keys:
            services_by_key[key] = merge_saved_and_runtime(existing, service)
            return

        services_by_key.setdefault(key, service)

    system_available, system_result = list_service_entries("system")
    system_error = ""
    system_complete = False
    if system_available:
        system_complete = getattr(system_result, "complete", True)
        system_error = getattr(system_result, "warning", "")
        for service in system_result:
            add_runtime(service)
    else:
        system_error = str(system_result)

    user_available, user_result = list_service_entries("user")
    user_error = ""
    user_complete = False
    if user_available:
        user_complete = getattr(user_result, "complete", True)
        user_error = getattr(user_result, "warning", "")
        for service in user_result:
            add_runtime(service)
    else:
        user_error = str(user_result)

    return ServiceCatalog(
        services=list(services_by_key.values()),
        system_available=system_available,
        system_error=system_error,
        user_available=user_available,
        user_error=user_error,
        system_complete=system_complete,
        user_complete=user_complete,
    )


def filter_services(
    services: list[ServiceEntry],
    query: str = "",
    scope: str = "all",
    status: str = "all",
    favorites: set[tuple[str, str]] | None = None,
) -> list[ServiceEntry]:
    query = (query or "").lower().strip()
    scope = (scope or "all").lower().strip()
    status = (status or "all").lower().strip()
    favorites = favorites or set()

    filtered = []
    for service in services:
        searchable = " ".join(
            [
                service.scope,
                service.service,
                service.status,
                service.startup,
                service.name,
            ]
        ).lower()

        if query and query not in searchable:
            continue
        if scope in {"system", "user"} and service.scope != scope:
            continue
        if status in {"active", "inactive"} and service.status != status:
            continue
        filtered.append(service)

    filtered.sort(
        key=lambda service: (
            (service.scope, service.service) not in favorites,
            service.service.lower(),
        )
    )
    return filtered


def find_service(
    services: list[ServiceEntry],
    scope: str,
    service_name: str,
) -> ServiceEntry | None:
    try:
        normalized_scope = validate_scope(scope)
    except ValueError:
        return None
    normalized_name = service_name.strip()
    if normalized_name and not normalized_name.endswith(".service"):
        normalized_name += ".service"

    for service in services:
        if service.scope == normalized_scope and service.service == normalized_name:
            return service
    return None
