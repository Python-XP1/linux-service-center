import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from diagnostics import process_analysis
from diagnostics import process_inspector as inspector


class ProcessInspectorAudit3Tests(unittest.TestCase):
    def test_delegated_scope_does_not_invent_nested_host_service(self):
        process = {
            "pid": 321,
            "ppid": 1,
            "uid": 0,
            "cgroup": (
                "0::/machine.slice/machine-demo.scope/"
                "system.slice/ssh.service"
            ),
            "cmdline": "sshd",
        }

        manager = inspector.detect_manager(process)

        self.assertEqual(manager["type"], "delegated-cgroup")
        self.assertEqual(manager["unit"], "")
        self.assertEqual(manager["boundary"], "machine-demo.scope")

        with patch.object(inspector, "run_command") as run_command:
            resolved = process_analysis.inspect_manager_unit(manager)

        run_command.assert_not_called()
        commands = inspector.build_suggested_commands(process, resolved)
        self.assertFalse(any("ssh.service" in command for command in commands))
        self.assertFalse(any("systemctl" in command for command in commands))

    def test_cgroup_v1_prefers_name_systemd_hierarchy(self):
        process = {
            "pid": 123,
            "ppid": 1,
            "uid": 0,
            "cgroup": (
                "5:memory:/system.slice/wrong.service\n"
                "1:name=systemd:/system.slice/real.service\n"
            ),
            "cmdline": "worker",
        }

        manager = inspector.detect_manager(process)

        self.assertEqual(manager["type"], "systemd-system")
        self.assertEqual(manager["unit"], "real.service")

    def test_loaded_failed_unit_is_not_reported_healthy(self):
        manager = {
            "type": "systemd-system",
            "unit": "demo.service",
            "slice": "system.slice",
        }
        completed = subprocess.CompletedProcess(
            [],
            0,
            (
                "LoadState=loaded\n"
                "ActiveState=failed\n"
                "SubState=failed\n"
                "Restart=on-failure\n"
                "MainPID=0\n"
            ),
        )

        with patch.object(
            inspector,
            "run_command",
            return_value=completed,
        ):
            result = process_analysis.inspect_manager_unit(manager)

        self.assertTrue(result["unit_exists"])
        self.assertEqual(result["health"], "failed")
        self.assertEqual(result["active_state"], "failed")
        self.assertNotEqual(result["health"], "healthy")
        self.assertIn("not healthy", result["warning"])

    def test_loaded_inactive_unit_is_not_reported_healthy(self):
        completed = subprocess.CompletedProcess(
            [],
            0,
            (
                "LoadState=loaded\n"
                "ActiveState=inactive\n"
                "SubState=dead\n"
            ),
        )

        with patch.object(
            inspector,
            "run_command",
            return_value=completed,
        ):
            result = inspector.verify_systemd_unit(
                {
                    "type": "systemd-system",
                    "unit": "demo.service",
                    "slice": "system.slice",
                }
            )

        self.assertTrue(result["unit_exists"])
        self.assertEqual(result["health"], "inactive")
        self.assertEqual(result["sub_state"], "dead")
        self.assertNotEqual(result["health"], "healthy")

    def test_option_like_cgroup_unit_never_reaches_systemctl(self):
        manager = {
            "type": "systemd-system",
            "unit": "--host=example.service",
            "slice": "system.slice",
        }

        with patch.object(inspector, "run_command") as run_command:
            resolved = process_analysis.inspect_manager_unit(manager)

        run_command.assert_not_called()
        self.assertEqual(resolved["health"], "unknown")
        self.assertIsNone(resolved["unit_exists"])
        self.assertIn("Unsafe or unsupported", resolved["warning"])

        with patch.object(inspector, "run_command") as legacy_run:
            legacy = inspector.verify_systemd_unit(manager)

        legacy_run.assert_not_called()
        self.assertEqual(legacy["health"], "unknown")
        self.assertIn("Unsafe or unsupported", legacy["warning"])


    def test_outer_scope_before_user_manager_stays_delegated(self):
        process = {
            "pid": 654,
            "ppid": 1,
            "uid": 1000,
            "cgroup": (
                "0::/machine.slice/machine-demo.scope/user.slice/"
                "user-1000.slice/user@1000.service/app.slice/demo.service"
            ),
            "cmdline": "demo",
        }

        manager = inspector.detect_manager(process)

        self.assertEqual(manager["type"], "delegated-cgroup")
        self.assertEqual(manager["unit"], "")
        self.assertEqual(manager["boundary"], "machine-demo.scope")

        with patch.object(inspector, "run_command") as run_command:
            resolved = process_analysis.inspect_manager_unit(manager)

        run_command.assert_not_called()
        commands = inspector.build_suggested_commands(process, resolved)
        self.assertFalse(any("systemctl" in command for command in commands))

    def test_standalone_script_bootstraps_project_imports_from_foreign_cwd(self):
        script = Path(inspector.__file__).resolve()
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)

        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [sys.executable, str(script)],
                cwd=tmpdir,
                env=env,
                text=True,
                capture_output=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage:", result.stdout)


if __name__ == "__main__":
    unittest.main()
