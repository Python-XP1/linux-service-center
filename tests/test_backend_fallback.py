import unittest
from unittest.mock import Mock, call, patch

from backends import dbus_backend, systemctl_backend
from core import backend_selector, service_manager
from models.service_discovery import ServiceEntryListing
from models.service_entry import ServiceEntry


class BackendSelectorScopeTests(unittest.TestCase):
    @patch.object(backend_selector.dbus_backend, "is_dbus_available")
    def test_dbus_availability_is_checked_for_requested_scope(self, available):
        available.side_effect = [
            (True, "system bus ok"),
            (False, "user bus missing"),
        ]

        system_backend = backend_selector.get_backend(
            "dbus",
            scope="system",
            operation="listing",
        )
        user_backend = backend_selector.get_backend(
            "dbus",
            scope="user",
            operation="listing",
        )

        self.assertIs(system_backend, dbus_backend)
        self.assertIs(user_backend, systemctl_backend)
        self.assertEqual(
            available.call_args_list,
            [call("system"), call("user")],
        )

    @patch.object(backend_selector.dbus_backend, "is_dbus_available")
    def test_actions_and_logs_do_not_probe_or_use_dbus(self, available):
        for operation in ("action", "logs"):
            with self.subTest(operation=operation):
                backend = backend_selector.get_backend(
                    "dbus",
                    scope="user",
                    operation=operation,
                )
                self.assertIs(backend, systemctl_backend)

        available.assert_not_called()

    @patch.object(
        backend_selector.dbus_backend,
        "is_dbus_available",
        return_value=(True, "ok"),
    )
    def test_backend_name_uses_same_scope_aware_selection(self, available):
        self.assertEqual(
            backend_selector.get_backend_name(
                "dbus",
                scope="user",
                operation="listing",
            ),
            "dbus",
        )
        available.assert_called_once_with("user")


class ReadOnlyFallbackTests(unittest.TestCase):
    def test_user_entry_listing_falls_back_after_dbus_runtime_failure(self):
        fallback_entries = [
            ServiceEntry(
                name="Demo",
                service="demo.service",
                scope="user",
                status="active",
                startup="enabled",
            )
        ]

        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ) as get_backend, patch.object(
            dbus_backend,
            "list_service_entries",
            return_value=(False, "session bus disappeared"),
        ) as dbus_list, patch.object(
            systemctl_backend,
            "list_service_entries",
            return_value=(True, fallback_entries),
        ) as systemctl_list:
            ok, entries = service_manager.list_service_entries("user")

        self.assertTrue(ok)
        self.assertEqual(entries, fallback_entries)
        get_backend.assert_called_once_with(
            scope="user",
            operation="listing",
        )
        dbus_list.assert_called_once_with("user")
        systemctl_list.assert_called_once_with("user")

    def test_dbus_partial_listing_falls_back_to_complete_systemctl_listing(self):
        dbus_entries = ServiceEntryListing(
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
            warning="DBus unit-file listing failed",
        )
        fallback_entries = ServiceEntryListing(
            [
                ServiceEntry(
                    name="Demo",
                    service="demo.service",
                    scope="system",
                    status="active",
                    startup="enabled",
                ),
                ServiceEntry(
                    name="Offline",
                    service="offline.service",
                    scope="system",
                    status="inactive",
                    startup="static",
                ),
            ]
        )

        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "list_service_entries",
            return_value=(True, dbus_entries),
        ) as dbus_list, patch.object(
            systemctl_backend,
            "list_service_entries",
            return_value=(True, fallback_entries),
        ) as systemctl_list:
            ok, entries = service_manager.list_service_entries("system")

        self.assertTrue(ok)
        self.assertTrue(entries.complete)
        self.assertEqual(entries, fallback_entries)
        dbus_list.assert_called_once_with("system")
        systemctl_list.assert_called_once_with("system")

    def test_partial_result_is_preserved_when_fallback_also_fails(self):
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
            warning="DBus unit-file listing failed",
        )

        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "list_service_entries",
            return_value=(True, partial),
        ), patch.object(
            systemctl_backend,
            "list_service_entries",
            return_value=(False, "systemctl unavailable"),
        ):
            ok, entries = service_manager.list_service_entries("system")

        self.assertTrue(ok)
        self.assertFalse(entries.complete)
        self.assertEqual([entry.service for entry in entries], ["demo.service"])
        self.assertIn("DBus unit-file listing failed", entries.warning)
        self.assertIn("systemctl fallback failed", entries.warning)

    def test_both_listing_failures_are_preserved(self):
        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "list_service_entries",
            return_value=(False, "dbus failure"),
        ), patch.object(
            systemctl_backend,
            "list_service_entries",
            return_value=(False, "systemctl failure"),
        ):
            ok, error = service_manager.list_service_entries("system")

        self.assertFalse(ok)
        self.assertIn("DBus failed: dbus failure", error)
        self.assertIn("systemctl fallback failed: systemctl failure", error)

    def test_raw_service_listing_uses_same_read_only_fallback(self):
        with patch.object(
            service_manager,
            "get_backend",
            return_value=dbus_backend,
        ), patch.object(
            dbus_backend,
            "list_services",
            return_value=(False, "dbus list failed"),
        ), patch.object(
            systemctl_backend,
            "list_services",
            return_value=(True, "systemctl output"),
        ):
            ok, result = service_manager.list_services("system")

        self.assertTrue(ok)
        self.assertEqual(result, "systemctl output")


class MutationTransportTests(unittest.TestCase):
    def test_failed_mutation_is_not_retried_through_systemctl_fallback(self):
        selected_backend = Mock()
        selected_backend.stop_service.return_value = (
            False,
            "outcome unknown",
        )

        with patch.object(
            service_manager,
            "get_backend",
            return_value=selected_backend,
        ) as get_backend, patch.object(
            systemctl_backend,
            "stop_service",
        ) as fallback:
            result = service_manager.stop_service(
                "system",
                "demo.service",
            )

        self.assertEqual(result, (False, "outcome unknown"))
        get_backend.assert_called_once_with(
            scope="system",
            operation="action",
        )
        selected_backend.stop_service.assert_called_once_with(
            "system",
            "demo.service",
        )
        fallback.assert_not_called()


class DbusPartialListingTests(unittest.TestCase):
    def test_unit_file_listing_failure_marks_dbus_listing_partial(self):
        runtime_units = [
            {
                "name": "demo.service",
                "description": "Demo",
                "load_state": "loaded",
                "active_state": "active",
                "sub_state": "running",
                "unit_path": "/org/freedesktop/systemd1/unit/demo_2eservice",
            }
        ]

        with patch.object(
            dbus_backend,
            "list_units",
            return_value=(True, runtime_units),
        ), patch.object(
            dbus_backend,
            "list_unit_file_states",
            return_value=(False, "ListUnitFiles unavailable"),
        ):
            ok, entries = dbus_backend.list_service_entries("system")

        self.assertTrue(ok)
        self.assertFalse(entries.complete)
        self.assertEqual([entry.service for entry in entries], ["demo.service"])
        self.assertIn("ListUnitFiles unavailable", entries.warning)


if __name__ == "__main__":
    unittest.main()
