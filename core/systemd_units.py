"""Shared systemd unit-file semantics used by discovery backends."""


def is_template_service(unit_name: str) -> bool:
    """Return True for a systemd service template such as worker@.service."""
    return unit_name.endswith("@.service")


def inferred_status_for_unloaded_unit(
    unit_name: str,
    unit_file_state: str,
) -> str:
    """Infer runtime status only when the unit-file identity permits it.

    A regular installed unit absent from list-units --all is not loaded and can
    be presented as inactive. Alias names may refer to an active target whose
    runtime entry uses a different canonical name, while template units are not
    runtime instances at all. Those cases must remain unknown.
    """
    if unit_file_state == "alias" or is_template_service(unit_name):
        return "unknown"

    return "inactive"
