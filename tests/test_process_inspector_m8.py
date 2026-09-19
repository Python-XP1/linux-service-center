import subprocess
import unittest
from unittest.mock import patch

from diagnostics import process_inspector as inspector


class ProcessInspectorM8Tests(unittest.TestCase):
    def test_proc_stat_start_time_handles_spaces_in_comm(self):
        fields_after_comm = ["S"] + ["0"] * 18 + ["424242"] + ["0"] * 4
        stat_text = (
            "123 (worker name with spaces) "
            + " ".join(fields_after_comm)
            + "\n"
        )

        self.assertEqual(
            inspector.parse_proc_stat_start_time(stat_text),
            424242,
        )
        self.assertIsNone(inspector.parse_proc_stat_start_time(""))
        self.assertIsNone(
            inspector.parse_proc_stat_start_time("123 (broken) S 0 0")
        )

    def test_proc_cmdline_preserves_original_argument_boundaries(self):
        raw = "python\x00worker script.py\x00\x00--flag\x00"

        argv = inspector.parse_proc_cmdline(raw)

        self.assertEqual(
            argv,
            ["python", "worker script.py", "", "--flag"],
        )

    @patch.object(inspector, "read_link", return_value="/tmp/demo")
    @patch.object(inspector, "read_text_file")
    @patch.object(
        inspector,
        "read_process_start_time",
        side_effect=[100, 101],
    )
    def test_process_snapshot_is_rejected_when_pid_identity_changes(
        self,
        start_time,
        read_text,
        read_link,
    ):
        def fake_read(path):
            path = str(path)
            if path.endswith("/status"):
                return "Name:\tdemo\nPPid:\t1\nUid:\t1000\t1000\t1000\t1000\n"
            if path.endswith("/cmdline"):
                return "python\x00worker.py\x00"
            if path.endswith("/cgroup"):
                return "0::/system.slice/demo.service\n"
            return ""

        read_text.side_effect = fake_read

        self.assertEqual(inspector.get_process_info(123), {})
        self.assertEqual(start_time.call_count, 2)

    @patch.object(inspector, "list_processes")
    def test_numeric_query_is_pid_only_not_text_search(self, list_processes):
        list_processes.return_value = [
            {"pid": 123, "cmdline": "python worker.py"},
            {"pid": 456, "cmdline": "python worker.py --parent 123"},
        ]

        result = inspector.find_processes_by_query("123")

        self.assertEqual([process["pid"] for process in result], [123])

    @patch.object(inspector, "get_parent_chain", return_value=[{"pid": 42}])
    @patch.object(inspector, "find_processes_by_query")
    @patch.object(inspector, "detect_restart_policy", return_value="unknown")
    @patch.object(inspector, "verify_systemd_unit")
    @patch.object(inspector, "detect_manager")
    def test_analysis_parent_chain_starts_at_parent_not_subject(
        self,
        detect_manager,
        verify_unit,
        restart_policy,
        find_processes,
        get_parent_chain,
    ):
        process = {
            "pid": 123,
            "ppid": 42,
            "name": "worker",
            "cmdline": "python worker.py",
            "cgroup": "",
        }
        manager = {
            "type": "child-process",
            "unit": "",
            "slice": "",
            "health": "unknown",
            "warning": "",
        }
        find_processes.return_value = [process]
        detect_manager.return_value = manager
        verify_unit.return_value = dict(manager)

        inspector.analyze_query("worker")

        get_parent_chain.assert_called_once_with(42)

    def test_confidence_is_explicitly_heuristic_and_reduces_cgroup_double_count(self):
        result = inspector.build_confidence_score(
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
                "restart_policy": "unknown",
                "health": "unknown",
            },
            [],
        )

        self.assertEqual(result["kind"], "heuristic")
        self.assertFalse(result["is_probability"])
        self.assertIn("not a calibrated probability", result["note"])
        self.assertEqual(result["score"], 50)

    def test_unverified_process_snapshot_caps_heuristic_score(self):
        process = inspector.ProcessSnapshot(
            {"pid": 123},
            argv=["python", "worker.py"],
            start_time_ticks=None,
            snapshot_stable=False,
        )

        result = inspector.build_confidence_score(
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
                "restart_policy": "always",
                "health": "healthy",
            },
            [{"pid": 42}],
            process,
        )

        self.assertLessEqual(result["score"], 50)
        self.assertTrue(
            any("start time" in warning for warning in result["warnings"])
        )

    def test_group_primary_prefers_main_pid_then_unique_group_root(self):
        first = {
            "group_key": "systemd-system:demo.service",
            "process": {"pid": 11, "ppid": 10},
            "manager": {"main_pid": 10},
        }
        main = {
            "group_key": "systemd-system:demo.service",
            "process": {"pid": 10, "ppid": 1},
            "manager": {"main_pid": 10},
        }

        group = inspector.group_results([first, main])[0]

        self.assertIs(group["primary"], main)
        self.assertEqual(group["primary_reason"], "systemd-main-pid")

        child = {
            "group_key": "child-group",
            "process": {"pid": 21, "ppid": 20},
            "manager": {},
        }
        root = {
            "group_key": "child-group",
            "process": {"pid": 20, "ppid": 1},
            "manager": {},
        }

        root_group = inspector.group_results([child, root])[0]

        self.assertIs(root_group["primary"], root)
        self.assertEqual(root_group["primary_reason"], "group-root")

    def test_respawn_commands_never_generate_raw_pid_kill_recipe(self):
        stable = inspector.ProcessSnapshot(
            {
                "pid": 123,
                "ppid": 1,
                "cmdline": "python worker.py",
                "cwd": "/srv/demo",
                "exe": "/usr/bin/python3",
            },
            argv=["python", "worker.py"],
            start_time_ticks=555,
            snapshot_stable=True,
        )
        unstable = inspector.ProcessSnapshot(
            dict(stable),
            argv=["python", "worker.py"],
            start_time_ticks=None,
            snapshot_stable=False,
        )

        stable_commands = inspector.build_respawn_test_commands(stable)
        unstable_commands = inspector.build_respawn_test_commands(unstable)

        for commands in (stable_commands, unstable_commands):
            self.assertEqual(commands[0], "ps -fp 123")
            self.assertFalse(
                any(command.startswith("kill ") for command in commands)
            )
            self.assertFalse(
                any(command.startswith("sleep ") for command in commands)
            )

    def test_plain_unmanaged_process_also_gets_no_pid_kill_recipe(self):
        commands = inspector.build_respawn_test_commands(
            {
                "pid": 321,
                "ppid": 1,
                "cmdline": "python worker.py",
                "cwd": "/srv/demo",
                "exe": "/usr/bin/python3",
            }
        )

        self.assertEqual(commands[0], "ps -fp 321")
        self.assertFalse(any(command.startswith("kill ") for command in commands))
        self.assertFalse(any(command.startswith("sleep ") for command in commands))


if __name__ == "__main__":
    unittest.main()
