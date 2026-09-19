from dataclasses import dataclass

from core.service_manager import get_service_details
from models.service_entry import ServiceEntry


@dataclass(frozen=True)
class ServiceDetails:
    fields: tuple[tuple[str, str], ...]
    live_available: bool
    live_error: str = ""


def _display(value) -> str:
    if value is None or value == "":
        return "-"
    return str(value)


def load_service_details(service: ServiceEntry) -> ServiceDetails:
    ok, result = get_service_details(service.scope, service.service)
    properties = result if ok and isinstance(result, dict) else {}

    name = service.name or properties.get("Description", "")
    status = properties.get("ActiveState", "") or service.status
    startup = properties.get("UnitFileState", "") or service.startup

    fields = (
        ("Scope", service.scope),
        ("Service", service.service),
        ("Name", name),
        ("Status", status),
        ("Startup", startup),
        ("Uptime", service.uptime),
        ("URL", service.url),
        ("Folder", service.folder),
        ("Working directory", service.working_directory),
        ("Virtualenv", service.venv_path),
        ("Python", service.python_executable),
        ("Start command", service.start_command),
        ("Load state", properties.get("LoadState", "")),
        ("Sub state", properties.get("SubState", "")),
        ("Fragment path", properties.get("FragmentPath", "")),
        ("Main PID", properties.get("MainPID", "")),
    )

    return ServiceDetails(
        fields=tuple((label, _display(value)) for label, value in fields),
        live_available=bool(ok),
        live_error="" if ok else str(result),
    )


def format_service_details(details: ServiceDetails) -> str:
    lines = [f"{label}: {value}" for label, value in details.fields]

    if not details.live_available and details.live_error:
        lines.extend(
            [
                "",
                f"Live details unavailable: {details.live_error}",
            ]
        )

    return "\n".join(lines)
