import unittest
from unittest.mock import patch

from diagnostics import process_inspector as inspector


class ProcessInspectorH4RegressionTests(unittest.TestCase):
    def test_user_group_key_includes_uid_for_same_named_units(self):
        process = {"pid": 10}

        first = inspector.build_group_key(
            process,
            {
                "type": "systemd-user",
                "unit": "demo.service",
                "slice": "app.slice",
                "uid": 1000,
            },
        )
        second = inspector.build_group_key(
            process,
            {
                "type": "systemd-user",
                "unit": "demo.service",
                "slice": "app.slice",
                "uid": 1001,
            },
        )

        self.assertEqual(first, "systemd-user:uid=1000:demo.service")
        self.assertEqual(second, "systemd-user:uid=1001:demo.service")
        self.assertNotEqual(first, second)

    def test_foreign_user_manager_generates_no_user_systemctl_recovery_commands(self):
        manager = {
            "type": "systemd-user",
            "unit": "demo.service",
            "slice": "demo-workers.slice",
            "uid": 1001,
            "health": "unknown",
        }
        process = {"pid": 123, "ppid": 1}

        with patch.object(inspector.os, "getuid", return_value=1000):
            suggested = inspector.build_suggested_commands(process, manager)
            respawn = inspector.build_respawn_test_commands(process, manager)
            slice_commands = inspector.build_slice_recovery_commands(manager)

        self.assertEqual(suggested, ["ps -fp 123", "pstree -sp 123"])
        self.assertEqual(respawn, [])
        self.assertEqual(slice_commands, [])
        self.assertFalse(any("systemctl --user" in command for command in suggested))

    def test_unknown_systemd_verification_caps_confidence_and_warns(self):
        confidence = inspector.build_confidence_score(
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
                "restart_policy": "unknown",
                "health": "unknown",
            },
            [{"pid": 123}],
        )

        self.assertLessEqual(confidence["score"], 60)
        self.assertIn(
            "Systemd unit verification is inconclusive.",
            confidence["warnings"],
        )

    def test_confirmed_not_found_can_still_be_called_orphaned(self):
        advice = inspector.build_recovery_advice(
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "demo-workers.slice",
                "health": "orphaned",
                "restart_policy": "unknown",
            }
        )

        self.assertIn("not-found", advice["summary"])
        joined = " ".join(advice["recommended_order"]).lower()
        self.assertNotIn("stop the surrounding slice", joined)
        self.assertIn("do not stop a slice", joined)


if __name__ == "__main__":
    unittest.main()
