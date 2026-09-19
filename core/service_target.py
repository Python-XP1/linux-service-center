from dataclasses import dataclass


VALID_SCOPES = frozenset({"system", "user"})
_ALLOWED_UNIT_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789:_.@-\\"
)
MAX_UNIT_NAME_LENGTH = 255


@dataclass(frozen=True)
class ServiceTarget:
    scope: str
    service: str


def validate_scope(scope: str) -> str:
    value = (scope or "").strip().lower()
    if value not in VALID_SCOPES:
        raise ValueError("Scope must be exactly 'system' or 'user'.")
    return value


def validate_service_name(
    service: str,
    *,
    append_service_suffix: bool = False,
) -> str:
    value = (service or "").strip()

    if append_service_suffix and value and not value.endswith(".service"):
        value += ".service"

    if not value:
        raise ValueError("Service name must not be empty.")

    if len(value) > MAX_UNIT_NAME_LENGTH:
        raise ValueError("Service name is too long.")

    if not value.endswith(".service"):
        raise ValueError("Service name must end with '.service'.")

    if value.startswith("-"):
        raise ValueError("Service name must not start with '-'.")

    if "/" in value:
        raise ValueError("Service name must be a unit name, not a path.")

    if any(character.isspace() for character in value):
        raise ValueError("Service name must not contain whitespace.")

    if any(character in value for character in "*?["):
        raise ValueError("Service name must not contain systemd wildcard patterns.")

    if any(character not in _ALLOWED_UNIT_CHARS for character in value):
        raise ValueError("Service name contains unsupported characters.")

    return value


def validate_service_target(
    scope: str,
    service: str,
    *,
    append_service_suffix: bool = False,
) -> ServiceTarget:
    return ServiceTarget(
        scope=validate_scope(scope),
        service=validate_service_name(
            service,
            append_service_suffix=append_service_suffix,
        ),
    )
