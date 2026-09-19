"""Structured service-discovery results shared by service backends."""

from __future__ import annotations

from collections.abc import Iterable

from models.service_entry import ServiceEntry


class ServiceEntryListing(list[ServiceEntry]):
    """List-compatible discovery result with explicit completeness metadata."""

    def __init__(
        self,
        entries: Iterable[ServiceEntry] = (),
        *,
        complete: bool = True,
        warning: str = "",
    ):
        super().__init__(entries)
        self.complete = bool(complete)
        self.warning = str(warning or "")

    def with_warning(self, warning: str) -> "ServiceEntryListing":
        return ServiceEntryListing(
            self,
            complete=False,
            warning=warning,
        )
