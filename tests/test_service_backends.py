import unittest
from unittest.mock import Mock, patch

from backends import dbus_backend, systemctl_backend


class SystemctlBackendDiscoveryTests(unittest.TestCase):
    def test_list_services_requests_plain_full_machine_stable_shape(self):
        completed = Mock(returncode=0, stdout="", stderr="")

        with patch.object(
            systemctl_backend.subprocess,
            "run",
            return_value=completed,
        ) as run:
            ok, output = systemctl_backend.list_services("system")

        self.assertTrue(ok)
        self.assertEqual(output, "")
        run.assert_called_once_with(
            [
                "systemctl",
                "list-units",
                "--type=service",
                "--all",
                "--plain",
                "--no-legend",
                "--full",
                "--no-pager",
            ],
            text=True,
            capture_output=True,
            timeout=systemctl_backend.SYSTEMCTL_READ_TIMEOUT_SECONDS,
        )

    def test_failed_service_with_bullet_is_not_lost(self):
        output = "● broken.service loaded failed failed Broken worker\n"

        entries = systemctl_backend.parse_systemctl_list(output, "system")

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].service, "broken.service")
        self.assertEqual(entries[0].status, "failed")
        self.assertEqual(entries[0].startup, "unknown")
        self.assertEqual(entries[0].name, "Broken worker")

    def test_parse_unit_file_states_uses_state_not_preset(self):
        output = (
            "demo.service enabled enabled\n"
            "static-demo.service static -\n"
            "masked-demo.service masked enabled\n"
            "example.timer enabled enabled\n"
        )

        states = systemctl_backend.parse_unit_file_states(output)

        self.assertEqual(
            states,
            {
                "demo.service": "enabled",
                "static-demo.service": "static",
                "masked-demo.service": "masked",
            },
        )

    def test_service_entries_merge_runtime_and_unit_file_state_and_add_unloaded(self):
        runtime_output = (
            "demo.service loaded active running Demo worker\n"
            "broken.service loaded failed failed Broken worker\n"
        )
        unit_file_states = {
            "demo.service": "enabled",
            "broken.service": "disabled",
            "offline.service": "static",
        }

        with patch.object(
            systemctl_backend,
            "list_services",
            return_value=(True, runtime_output),
        ), patch.object(
            systemctl_backend,
            "list_unit_file_states",
            return_value=(True, unit_file_states),
        ):
            ok, entries = systemctl_backend.list_service_entries("system")

        self.assertTrue(ok)
        by_name = {entry.service: entry for entry in entries}

        self.assertEqual(by_name["demo.service"].status, "active")
        self.assertEqual(by_name["demo.service"].startup, "enabled")
        self.assertEqual(by_name["broken.service"].status, "failed")
        self.assertEqual(by_name["broken.service"].startup, "disabled")
        self.assertEqual(by_name["offline.service"].status, "inactive")
        self.assertEqual(by_name["offline.service"].startup, "static")

    def test_alias_and_template_unit_files_do_not_invent_inactive_runtime_state(self):
        runtime_output = "demo.service loaded active running Demo worker\n"
        unit_file_states = {
            "demo.service": "enabled",
            "alias.service": "alias",
            "worker@.service": "disabled",
            "offline.service": "static",
        }

        with patch.object(
            systemctl_backend,
            "list_services",
            return_value=(True, runtime_output),
        ), patch.object(
            systemctl_backend,
            "list_unit_file_states",
            return_value=(True, unit_file_states),
        ):
            ok, entries = systemctl_backend.list_service_entries("system")

        self.assertTrue(ok)
        by_name = {entry.service: entry for entry in entries}

        self.assertEqual(by_name["demo.service"].status, "active")
        self.assertEqual(by_name["alias.service"].status, "unknown")
        self.assertEqual(by_name["alias.service"].startup, "alias")
        self.assertEqual(by_name["worker@.service"].status, "unknown")
        self.assertEqual(by_name["worker@.service"].startup, "disabled")
        self.assertEqual(by_name["offline.service"].status, "inactive")

    def test_unit_file_query_failure_keeps_runtime_entry_with_unknown_startup(self):
        runtime_output = "demo.service loaded active running Demo worker\n"

        with patch.object(
            systemctl_backend,
            "list_services",
            return_value=(True, runtime_output),
        ), patch.object(
            systemctl_backend,
            "list_unit_file_states",
            return_value=(False, "unit files unavailable"),
        ):
            ok, entries = systemctl_backend.list_service_entries("system")

        self.assertTrue(ok)
        self.assertFalse(entries.complete)
        self.assertIn("unit files unavailable", entries.warning)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].service, "demo.service")
        self.assertEqual(entries[0].status, "active")
        self.assertEqual(entries[0].startup, "unknown")


class DbusBackendDiscoveryTests(unittest.TestCase):
    def test_list_unit_file_states_uses_dbus_bulk_listing(self):
        manager = Mock()
        manager.ListUnitFiles.return_value = [
            ("/usr/lib/systemd/system/demo.service", "enabled"),
            ("/etc/systemd/system/static-demo.service", "static"),
            ("/usr/lib/systemd/system/example.timer", "enabled"),
        ]

        with patch.object(dbus_backend, "get_manager", return_value=manager):
            ok, states = dbus_backend.list_unit_file_states("system")

        self.assertTrue(ok)
        self.assertEqual(
            states,
            {
                "demo.service": "enabled",
                "static-demo.service": "static",
            },
        )
        manager.ListUnitFiles.assert_called_once_with()

    def test_alias_and_template_unit_files_do_not_invent_inactive_runtime_state(self):
        runtime_units = [
            {
                "name": "demo.service",
                "description": "Demo worker",
                "load_state": "loaded",
                "active_state": "active",
                "sub_state": "running",
                "unit_path": "/org/freedesktop/systemd1/unit/demo_2eservice",
            }
        ]
        states = {
            "demo.service": "enabled",
            "alias.service": "alias",
            "worker@.service": "disabled",
            "offline.service": "static",
        }

        with patch.object(
            dbus_backend,
            "list_units",
            return_value=(True, runtime_units),
        ), patch.object(
            dbus_backend,
            "list_unit_file_states",
            return_value=(True, states),
        ):
            ok, entries = dbus_backend.list_service_entries("system")

        self.assertTrue(ok)
        by_name = {entry.service: entry for entry in entries}

        self.assertEqual(by_name["demo.service"].status, "active")
        self.assertEqual(by_name["alias.service"].status, "unknown")
        self.assertEqual(by_name["alias.service"].startup, "alias")
        self.assertEqual(by_name["worker@.service"].status, "unknown")
        self.assertEqual(by_name["worker@.service"].startup, "disabled")
        self.assertEqual(by_name["offline.service"].status, "inactive")

    def test_unit_file_query_failure_keeps_dbus_runtime_entries_as_partial(self):
        runtime_units = [
            {
                "name": "demo.service",
                "description": "Demo worker",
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
        self.assertIn("ListUnitFiles unavailable", entries.warning)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].service, "demo.service")
        self.assertEqual(entries[0].status, "active")
        self.assertEqual(entries[0].startup, "unknown")

    def test_unit_property_error_is_returned_instead_of_escaping(self):
        manager = Mock()
        manager.GetUnit.return_value = "/org/freedesktop/systemd1/unit/demo_2eservice"

        class BrokenUnit:
            @property
            def Id(self):
                raise RuntimeError("bus vanished")

        bus = Mock()
        bus.get.return_value = BrokenUnit()

        with patch.object(dbus_backend, "get_manager", return_value=manager), \
                patch.object(dbus_backend, "get_bus", return_value=bus):
            ok, message = dbus_backend.get_unit_properties(
                "demo.service",
                "system",
            )

        self.assertFalse(ok)
        self.assertIn("DBus property Id failed", message)
        self.assertIn("bus vanished", message)
        manager.GetUnit.assert_called_once_with("demo.service")
        bus.get.assert_called_once_with(
            dbus_backend.SYSTEMD_BUS_NAME,
            "/org/freedesktop/systemd1/unit/demo_2eservice",
        )

    def test_service_entries_use_unit_file_state_and_include_unloaded(self):
        runtime_units = [
            {
                "name": "demo.service",
                "description": "Demo worker",
                "load_state": "loaded",
                "active_state": "active",
                "sub_state": "running",
                "unit_path": "/org/freedesktop/systemd1/unit/demo_2eservice",
            },
            {
                "name": "broken.service",
                "description": "Broken worker",
                "load_state": "loaded",
                "active_state": "failed",
                "sub_state": "failed",
                "unit_path": "/org/freedesktop/systemd1/unit/broken_2eservice",
            },
        ]
        states = {
            "demo.service": "enabled",
            "broken.service": "disabled",
            "offline.service": "masked",
        }

        with patch.object(
            dbus_backend,
            "list_units",
            return_value=(True, runtime_units),
        ), patch.object(
            dbus_backend,
            "list_unit_file_states",
            return_value=(True, states),
        ):
            ok, entries = dbus_backend.list_service_entries("system")

        self.assertTrue(ok)
        by_name = {entry.service: entry for entry in entries}

        self.assertEqual(by_name["demo.service"].status, "active")
        self.assertEqual(by_name["demo.service"].startup, "enabled")
        self.assertEqual(by_name["broken.service"].status, "failed")
        self.assertEqual(by_name["broken.service"].startup, "disabled")
        self.assertEqual(by_name["offline.service"].status, "inactive")
        self.assertEqual(by_name["offline.service"].startup, "masked")


if __name__ == "__main__":
    unittest.main()
