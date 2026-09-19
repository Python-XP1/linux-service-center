import unittest
from unittest.mock import patch

from core import service_catalog
from models.service_discovery import ServiceEntryListing
from models.service_entry import ServiceEntry


class ServiceCatalogTests(unittest.TestCase):
    @patch.object(service_catalog, "list_service_entries")
    @patch.object(service_catalog, "load_services")
    def test_catalog_merges_saved_metadata_with_live_runtime_state(
        self, load_saved, list_entries
    ):
        saved = ServiceEntry(
            name="Saved Demo",
            service="demo.service",
            scope="system",
            status="unknown",
            startup="unknown",
            uptime="-",
            url="http://localhost:8080",
            folder="/srv/demo",
            working_directory="/srv/demo/app",
            venv_path="/srv/demo/.venv",
            python_executable="/srv/demo/.venv/bin/python",
            start_command="python app.py",
        )
        system_duplicate = ServiceEntry(
            name="Runtime Demo",
            service="demo.service",
            scope="system",
            status="active",
            startup="enabled",
            uptime="2h",
        )
        user = ServiceEntry(
            name="User Demo",
            service="user-demo.service",
            scope="user",
            status="active",
            startup="enabled",
        )
        invalid = ServiceEntry(name="Invalid", service="not-found", scope="system")
        load_saved.return_value = [saved]
        list_entries.side_effect = [
            (True, [system_duplicate, invalid]),
            (True, [user]),
        ]

        catalog = service_catalog.load_service_catalog()

        self.assertTrue(catalog.system_available)
        self.assertTrue(catalog.user_available)
        self.assertEqual(len(catalog.services), 2)

        merged = catalog.services[0]
        self.assertIsNot(merged, saved)
        self.assertEqual(merged.name, "Saved Demo")
        self.assertEqual(merged.service, "demo.service")
        self.assertEqual(merged.scope, "system")
        self.assertEqual(merged.status, "active")
        self.assertEqual(merged.startup, "enabled")
        self.assertEqual(merged.uptime, "2h")
        self.assertEqual(merged.url, "http://localhost:8080")
        self.assertEqual(merged.folder, "/srv/demo")
        self.assertEqual(merged.working_directory, "/srv/demo/app")
        self.assertEqual(merged.venv_path, "/srv/demo/.venv")
        self.assertEqual(
            merged.python_executable,
            "/srv/demo/.venv/bin/python",
        )
        self.assertEqual(merged.start_command, "python app.py")
        self.assertIn(user, catalog.services)
        self.assertEqual(list_entries.call_args_list[0].args, ("system",))
        self.assertEqual(list_entries.call_args_list[1].args, ("user",))

    def test_merge_uses_runtime_name_when_saved_name_is_blank(self):
        saved = ServiceEntry(
            name="",
            service="demo.service",
            scope="system",
            url="http://localhost:8080",
        )
        runtime = ServiceEntry(
            name="Runtime Demo",
            service="demo.service",
            scope="system",
            status="inactive",
            startup="disabled",
            uptime="-",
        )

        merged = service_catalog.merge_saved_and_runtime(saved, runtime)

        self.assertEqual(merged.name, "Runtime Demo")
        self.assertEqual(merged.status, "inactive")
        self.assertEqual(merged.startup, "disabled")
        self.assertEqual(merged.url, "http://localhost:8080")

    @patch.object(service_catalog, "list_service_entries")
    @patch.object(service_catalog, "load_services")
    def test_saved_service_live_state_drives_active_filter(
        self, load_saved, list_entries
    ):
        load_saved.return_value = [
            ServiceEntry(
                name="Saved Demo",
                service="demo.service",
                scope="system",
                status="unknown",
                startup="unknown",
            )
        ]
        list_entries.side_effect = [
            (
                True,
                [
                    ServiceEntry(
                        name="Runtime Demo",
                        service="demo.service",
                        scope="system",
                        status="active",
                        startup="enabled",
                    )
                ],
            ),
            (True, []),
        ]

        catalog = service_catalog.load_service_catalog()
        active = service_catalog.filter_services(
            catalog.services,
            status="active",
        )

        self.assertEqual([service.service for service in active], ["demo.service"])

    @patch.object(service_catalog, "list_service_entries")
    @patch.object(service_catalog, "load_services")
    def test_saved_service_remains_when_no_live_entry_exists(
        self, load_saved, list_entries
    ):
        saved = ServiceEntry(
            name="Offline Demo",
            service="offline.service",
            scope="system",
            url="http://localhost:9000",
        )
        load_saved.return_value = [saved]
        list_entries.side_effect = [(True, []), (True, [])]

        catalog = service_catalog.load_service_catalog()

        self.assertEqual(catalog.services, [saved])
        self.assertEqual(catalog.services[0].status, "unknown")
        self.assertEqual(catalog.services[0].startup, "unknown")
        self.assertEqual(catalog.services[0].url, "http://localhost:9000")

    @patch.object(service_catalog, "list_service_entries")
    @patch.object(service_catalog, "load_services", return_value=[])
    def test_catalog_preserves_availability_errors(self, load_saved, list_entries):
        list_entries.side_effect = [(False, "system down"), (False, "user down")]

        catalog = service_catalog.load_service_catalog()

        self.assertFalse(catalog.system_available)
        self.assertFalse(catalog.user_available)
        self.assertEqual(catalog.system_error, "system down")
        self.assertEqual(catalog.user_error, "user down")
        self.assertEqual(catalog.services, [])

    @patch.object(service_catalog, "list_service_entries")
    @patch.object(service_catalog, "load_services", return_value=[])
    def test_catalog_keeps_partial_entries_and_exposes_warning(
        self,
        load_saved,
        list_entries,
    ):
        partial = ServiceEntryListing(
            [
                ServiceEntry(
                    name="Demo",
                    service="demo.service",
                    scope="system",
                    status="active",
                    startup="unknown",
                )
            ],
            complete=False,
            warning="unit-file listing unavailable",
        )
        list_entries.side_effect = [
            (True, partial),
            (True, ServiceEntryListing([])),
        ]

        catalog = service_catalog.load_service_catalog()

        self.assertTrue(catalog.system_available)
        self.assertFalse(catalog.system_complete)
        self.assertEqual(catalog.system_error, "unit-file listing unavailable")
        self.assertEqual(
            [service.service for service in catalog.services],
            ["demo.service"],
        )
        self.assertTrue(catalog.user_available)
        self.assertTrue(catalog.user_complete)

    def test_filter_services_matches_gui_semantics_and_sorts_favorites_first(self):
        services = [
            ServiceEntry(
                name="Alpha Worker",
                service="alpha.service",
                scope="system",
                status="inactive",
                startup="loaded",
            ),
            ServiceEntry(
                name="Beta Worker",
                service="beta.service",
                scope="user",
                status="active",
                startup="loaded",
            ),
        ]
        favorites = {("user", "beta.service")}

        result = service_catalog.filter_services(
            services,
            query="worker",
            scope="all",
            status="all",
            favorites=favorites,
        )
        self.assertEqual([item.service for item in result], ["beta.service", "alpha.service"])
        self.assertEqual(
            service_catalog.filter_services(services, scope="user"),
            [services[1]],
        )
        self.assertEqual(
            service_catalog.filter_services(services, status="inactive"),
            [services[0]],
        )

    def test_find_service_normalizes_scope_and_suffix(self):
        service = ServiceEntry(name="Demo", service="demo.service", scope="user")
        self.assertIs(service_catalog.find_service([service], "user", "demo"), service)
        self.assertIsNone(service_catalog.find_service([service], "system", "demo"))


if __name__ == "__main__":
    unittest.main()
