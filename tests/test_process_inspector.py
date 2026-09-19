import contextlib
import io
import shlex
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from diagnostics import process_inspector as inspector


class ProcParsingAndDiscoveryTests(unittest.TestCase):
    def test_read_helpers_return_content_and_swallow_expected_errors(self):
        text_path = Mock()
        text_path.read_text.return_value = "hello"
        self.assertEqual(inspector.read_text_file(text_path), "hello")
        text_path.read_text.assert_called_once_with(encoding="utf-8", errors="replace")

        link_path = Mock()
        with patch.object(
            inspector.os,
            "readlink",
            return_value="/resolved/path",
        ) as readlink:
            self.assertEqual(inspector.read_link(link_path), "/resolved/path")
        readlink.assert_called_once_with(link_path)

        for error in (PermissionError(), FileNotFoundError(), OSError()):
            with self.subTest(helper="read_text_file", error=type(error).__name__):
                failing = Mock()
                failing.read_text.side_effect = error
                self.assertEqual(inspector.read_text_file(failing), "")
            with self.subTest(helper="read_link", error=type(error).__name__), patch.object(
                inspector.os,
                "readlink",
                side_effect=error,
            ):
                self.assertEqual(inspector.read_link(Mock()), "")

    def test_parse_status_handles_valid_missing_and_invalid_ppid(self):
        self.assertEqual(
            inspector.parse_status("Name:\tdemo\nPPid:\t42\nState:\tS\n"),
            ("demo", 42),
        )
        self.assertEqual(inspector.parse_status("Name:\tonly-name\n"), ("only-name", 0))
        self.assertEqual(inspector.parse_status("PPid:\tnot-a-number\n"), ("", 0))
        self.assertEqual(inspector.parse_uid("Uid:\t1000\t1000\t1000\t1000\n"), 1000)
        self.assertIsNone(inspector.parse_uid("Uid:\tnot-a-number\n"))
        self.assertIsNone(inspector.parse_uid("Name:\tdemo\n"))

    @patch.object(inspector, "read_link")
    @patch.object(inspector, "read_text_file")
    def test_get_process_info_builds_normalized_record(self, read_text, read_link):
        def fake_read(path):
            path = str(path)
            if path.endswith("/status"):
                return "Name:\tdemo\nPPid:\t7\nUid:\t1000\t1000\t1000\t1000\n"
            if path.endswith("/cmdline"):
                return "python\x00worker.py\x00--flag\x00"
            if path.endswith("/cgroup"):
                return "0::/system.slice/demo.service\n"
            self.fail(f"unexpected read path: {path}")

        def fake_link(path):
            path = str(path)
            if path.endswith("/exe"):
                return "/usr/bin/python3"
            if path.endswith("/cwd"):
                return "/srv/demo"
            self.fail(f"unexpected link path: {path}")

        read_text.side_effect = fake_read
        read_link.side_effect = fake_link

        self.assertEqual(
            inspector.get_process_info(123),
            {
                "pid": 123,
                "ppid": 7,
                "uid": 1000,
                "name": "demo",
                "cmdline": "python worker.py --flag",
                "exe": "/usr/bin/python3",
                "cwd": "/srv/demo",
                "cgroup": "0::/system.slice/demo.service",
            },
        )

    @patch.object(inspector, "read_text_file", return_value="")
    def test_get_process_info_stops_when_status_is_unreadable(self, read_text):
        self.assertEqual(inspector.get_process_info(123), {})
        self.assertEqual(read_text.call_count, 1)

    def test_is_inspector_process_detects_current_pid_or_script_name(self):
        with patch.object(inspector.os, "getpid", return_value=999):
            self.assertTrue(inspector.is_inspector_process({"pid": 999, "cmdline": "demo"}))
            self.assertTrue(inspector.is_inspector_process({
                "pid": 123,
                "cmdline": "python diagnostics/process_inspector.py demo",
            }))
            self.assertFalse(inspector.is_inspector_process({"pid": 123, "cmdline": "demo"}))

    @patch.object(inspector, "get_process_info")
    def test_list_processes_filters_non_numeric_empty_and_inspector_entries(self, get_info):
        fake_root = Mock()
        fake_root.iterdir.return_value = [
            SimpleNamespace(name="not-a-pid"),
            SimpleNamespace(name="101"),
            SimpleNamespace(name="202"),
            SimpleNamespace(name="303"),
        ]
        get_info.side_effect = [
            {"pid": 101, "cmdline": "worker"},
            {},
            {"pid": 303, "cmdline": "python process_inspector.py demo"},
        ]

        with patch.object(inspector, "PROC_ROOT", fake_root), patch.object(
            inspector.os, "getpid", return_value=999
        ):
            self.assertEqual(inspector.list_processes(), [{"pid": 101, "cmdline": "worker"}])

        self.assertEqual([call.args[0] for call in get_info.call_args_list], [101, 202, 303])

    def test_list_processes_returns_empty_when_proc_cannot_be_listed(self):
        for error in (PermissionError(), FileNotFoundError(), OSError()):
            with self.subTest(error=type(error).__name__):
                fake_root = Mock()
                fake_root.iterdir.side_effect = error
                with patch.object(inspector, "PROC_ROOT", fake_root):
                    self.assertEqual(inspector.list_processes(), [])

    @patch.object(inspector, "list_processes")
    def test_find_processes_by_query_matches_pid_and_text_case_insensitively(self, list_processes):
        list_processes.return_value = [
            {
                "pid": 123,
                "name": "Python",
                "cmdline": "python worker.py",
                "exe": "/usr/bin/python3",
                "cwd": "/srv/demo",
                "cgroup": "0::/system.slice/demo.service",
            },
            {
                "pid": 456,
                "name": "node",
                "cmdline": "node server.js",
                "exe": "/usr/bin/node",
                "cwd": "/opt/API-Service",
                "cgroup": "",
            },
        ]

        self.assertEqual([p["pid"] for p in inspector.find_processes_by_query("123")], [123])
        self.assertEqual([p["pid"] for p in inspector.find_processes_by_query("api-service")], [456])
        self.assertEqual([p["pid"] for p in inspector.find_processes_by_query("DEMO.SERVICE")], [123])
        self.assertEqual(inspector.find_processes_by_query("missing"), [])

    @patch.object(inspector, "list_processes")
    def test_find_processes_by_query_rejects_blank_query_without_scanning(self, list_processes):
        self.assertEqual(inspector.find_processes_by_query("   "), [])
        list_processes.assert_not_called()

    @patch.object(inspector, "get_process_info")
    def test_get_parent_chain_follows_parents_and_stops_before_init(self, get_info):
        processes = {
            9: {"pid": 9, "ppid": 4, "name": "child"},
            4: {"pid": 4, "ppid": 1, "name": "parent"},
        }
        get_info.side_effect = lambda pid: processes.get(pid, {})

        self.assertEqual([p["pid"] for p in inspector.get_parent_chain(9)], [9, 4])
        self.assertEqual([call.args[0] for call in get_info.call_args_list], [9, 4])

    @patch.object(inspector, "get_process_info")
    def test_get_parent_chain_breaks_cycles_missing_processes_and_invalid_pid(self, get_info):
        cyclic = {
            9: {"pid": 9, "ppid": 4},
            4: {"pid": 4, "ppid": 9},
        }
        get_info.side_effect = lambda pid: cyclic.get(pid, {})
        self.assertEqual([p["pid"] for p in inspector.get_parent_chain(9)], [9, 4])

        get_info.reset_mock()
        get_info.side_effect = lambda pid: {}
        self.assertEqual(inspector.get_parent_chain(77), [])
        self.assertEqual(inspector.get_parent_chain(0), [])


class ManagerDetectionTests(unittest.TestCase):
    def test_extract_cgroup_item_returns_nearest_matching_segment(self):
        cgroup = "0::/user.slice/outer.service/app.slice/inner.service"
        self.assertEqual(inspector.extract_cgroup_item(cgroup, ".service"), "inner.service")
        self.assertEqual(inspector.extract_cgroup_item(cgroup, ".slice"), "app.slice")
        self.assertEqual(inspector.extract_cgroup_item(cgroup, ".scope"), "")

    def test_detect_manager_covers_all_manager_types_and_precedence(self):
        cases = [
            (
                {"cgroup": "0::/system.slice/demo.service", "cmdline": "app.py", "ppid": 42},
                "systemd-system",
                "demo.service",
            ),
            (
                {
                    "cgroup": "0::/user.slice/user-1000.slice/app.slice/demo.service",
                    "cmdline": "worker",
                    "ppid": 42,
                },
                "systemd-user",
                "demo.service",
            ),
            (
                {"cgroup": "0::/user.slice/user-1000.slice/session-2.scope", "cmdline": "worker", "ppid": 42},
                "user-session",
                "",
            ),
            ({"cgroup": "", "cmdline": "python app.py", "ppid": 42}, "application-managed", ""),
            ({"cgroup": "", "cmdline": "worker", "ppid": 42}, "child-process", ""),
            ({"cgroup": "", "cmdline": "worker", "ppid": 1}, "unknown", ""),
        ]
        for process, expected_type, expected_unit in cases:
            with self.subTest(expected_type=expected_type):
                manager = inspector.detect_manager(process)
                self.assertEqual(manager["type"], expected_type)
                self.assertEqual(manager["unit"], expected_unit)
                self.assertTrue(manager["description"])

    def test_detect_manager_does_not_misclassify_user_manager_service_as_user_unit(self):
        manager = inspector.detect_manager(
            {
                "cgroup": (
                    "0::/user.slice/user-1000.slice/user@1000.service/"
                    "app.slice/app-terminal.scope"
                ),
                "cmdline": "terminal",
                "ppid": 42,
                "uid": 1000,
            }
        )

        self.assertEqual(manager["type"], "user-session")
        self.assertEqual(manager["unit"], "")
        self.assertEqual(manager["slice"], "app.slice")
        self.assertEqual(manager["uid"], 1000)

    def test_detect_manager_extracts_uid_and_real_inner_user_service(self):
        manager = inspector.detect_manager(
            {
                "cgroup": (
                    "0::/user.slice/user-1001.slice/user@1001.service/"
                    "app.slice/demo.service"
                ),
                "cmdline": "worker",
                "ppid": 42,
            }
        )

        self.assertEqual(manager["type"], "systemd-user")
        self.assertEqual(manager["unit"], "demo.service")
        self.assertEqual(manager["uid"], 1001)

    def test_custom_slice_service_is_system_manager_owned(self):
        manager = inspector.detect_manager(
            {
                "cgroup": "0::/custom.slice/demo.service",
                "cmdline": "worker",
                "ppid": 42,
                "uid": 1000,
            }
        )

        self.assertEqual(manager["type"], "systemd-system")
        self.assertEqual(manager["unit"], "demo.service")
        self.assertEqual(manager["slice"], "custom.slice")
        self.assertIsNone(manager["uid"])

    def test_user_unit_name_containing_system_slice_text_stays_user_managed(self):
        manager = inspector.detect_manager(
            {
                "cgroup": (
                    "0::/user.slice/user-1000.slice/user@1000.service/"
                    "app.slice/system.slice-watch.service"
                ),
                "cmdline": "worker",
                "ppid": 42,
                "uid": 2000,
            }
        )

        self.assertEqual(manager["type"], "systemd-user")
        self.assertEqual(manager["unit"], "system.slice-watch.service")
        self.assertEqual(manager["slice"], "app.slice")
        self.assertEqual(manager["uid"], 1000)

    def test_user_manager_boundary_uid_wins_over_process_uid(self):
        manager = inspector.detect_manager(
            {
                "cgroup": (
                    "0::/user.slice/user-1001.slice/user@1001.service/"
                    "app.slice/demo.service"
                ),
                "cmdline": "worker",
                "ppid": 42,
                "uid": 9999,
            }
        )

        self.assertEqual(manager["type"], "systemd-user")
        self.assertEqual(manager["unit"], "demo.service")
        self.assertEqual(manager["uid"], 1001)

    def test_user_manager_service_itself_belongs_to_system_manager(self):
        manager = inspector.detect_manager(
            {
                "cgroup": "0::/user.slice/user-1000.slice/user@1000.service",
                "cmdline": "/usr/lib/systemd/systemd --user",
                "ppid": 1,
                "uid": 1000,
            }
        )

        self.assertEqual(manager["type"], "systemd-system")
        self.assertEqual(manager["unit"], "user@1000.service")
        self.assertEqual(manager["slice"], "user-1000.slice")
        self.assertEqual(manager["uid"], 1000)

    def test_detect_process_owner_maps_known_types_and_unknown(self):
        expected = {
            "systemd-system": "systemd system service",
            "systemd-user": "systemd user service",
            "user-session": "systemd user session",
            "application-managed": "application-managed process",
            "child-process": "child process",
            "unknown": "unknown",
            "something-new": "unknown",
        }
        for manager_type, label in expected.items():
            with self.subTest(manager_type=manager_type):
                self.assertEqual(inspector.detect_process_owner({"type": manager_type}), label)

    def test_systemctl_base_distinguishes_user_manager(self):
        self.assertEqual(inspector.systemctl_base("systemd-user"), ["systemctl", "--user"])
        self.assertEqual(inspector.systemctl_base("systemd-system"), ["systemctl"])
        self.assertEqual(inspector.systemctl_base("unknown"), ["systemctl"])


class SystemdInspectionTests(unittest.TestCase):
    @patch.object(inspector.subprocess, "run")
    def test_run_command_uses_read_only_subprocess_wrapper_settings(self, run):
        completed = subprocess.CompletedProcess(["systemctl", "show"], 0, "loaded\n", "")
        run.return_value = completed

        self.assertIs(inspector.run_command(["systemctl", "show"]), completed)
        run.assert_called_once_with(
            ["systemctl", "show"], text=True, capture_output=True, timeout=10
        )

    def test_run_command_returns_none_for_expected_execution_errors(self):
        errors = (
            PermissionError(),
            FileNotFoundError(),
            subprocess.TimeoutExpired(["demo"], 10),
            OSError(),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__), patch.object(
                inspector.subprocess, "run", side_effect=error
            ):
                self.assertIsNone(inspector.run_command(["demo"]))

    @patch.object(inspector, "run_command")
    def test_verify_systemd_unit_queries_correct_manager_and_preserves_input(self, run):
        for kind, base in (
            ("systemd-system", ["systemctl"]),
            ("systemd-user", ["systemctl", "--user"]),
        ):
            with self.subTest(kind=kind):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess(
                    [],
                    0,
                    "LoadState=loaded\nActiveState=active\nSubState=running\n",
                )
                original = {"type": kind, "unit": "demo.service", "description": "demo"}
                result = inspector.verify_systemd_unit(original)

                self.assertEqual(result["health"], "healthy")
                self.assertTrue(result["unit_exists"])
                self.assertEqual(result["warning"], "")
                self.assertNotIn("health", original)
                run.assert_called_once_with(base + [
                    "show",
                    "--property=LoadState",
                    "--property=ActiveState",
                    "--property=SubState",
                    "--no-pager",
                    "--",
                    "demo.service",
                ])

    @patch.object(inspector, "run_command")
    def test_verify_systemd_unit_keeps_execution_failures_unknown(self, run):
        results = (
            None,
            subprocess.CompletedProcess([], 1, "loaded\n"),
            subprocess.CompletedProcess([], 0, ""),
        )
        for command_result in results:
            with self.subTest(command_result=command_result):
                run.return_value = command_result
                manager = inspector.verify_systemd_unit({
                    "type": "systemd-system", "unit": "demo.service",
                })
                self.assertIsNone(manager["unit_exists"])
                self.assertEqual(manager["health"], "unknown")
                self.assertTrue(manager["warning"])

    @patch.object(inspector, "run_command")
    def test_verify_systemd_unit_only_marks_explicit_not_found_as_orphaned(self, run):
        run.return_value = subprocess.CompletedProcess(
            [],
            0,
            "LoadState=not-found\nActiveState=inactive\nSubState=dead\n",
        )

        manager = inspector.verify_systemd_unit({
            "type": "systemd-system", "unit": "demo.service",
        })

        self.assertFalse(manager["unit_exists"])
        self.assertEqual(manager["health"], "orphaned")
        self.assertIn("LoadState=not-found", manager["warning"])

    @patch.object(inspector, "run_command")
    def test_non_loaded_non_missing_load_state_is_unknown_not_healthy(self, run):
        run.return_value = subprocess.CompletedProcess(
            [],
            0,
            "LoadState=bad-setting\nActiveState=inactive\nSubState=dead\n",
        )

        manager = inspector.verify_systemd_unit({
            "type": "systemd-system", "unit": "demo.service",
        })

        self.assertTrue(manager["unit_exists"])
        self.assertEqual(manager["health"], "unknown")
        self.assertIn("bad-setting", manager["warning"])

    @patch.object(inspector, "run_command")
    def test_foreign_user_manager_is_not_queried_through_current_user_bus(self, run):
        with patch.object(inspector.os, "getuid", return_value=1000):
            manager = inspector.verify_systemd_unit({
                "type": "systemd-user",
                "unit": "demo.service",
                "uid": 1001,
            })

        self.assertIsNone(manager["unit_exists"])
        self.assertEqual(manager["health"], "unknown")
        self.assertIn("UID 1001", manager["warning"])
        run.assert_not_called()

    @patch.object(inspector, "run_command")
    def test_verify_systemd_unit_skips_non_service_or_missing_unit(self, run):
        for manager in (
            {"type": "child-process", "unit": "demo.service"},
            {"type": "systemd-user", "unit": ""},
        ):
            with self.subTest(manager=manager):
                result = inspector.verify_systemd_unit(manager)
                self.assertIsNone(result["unit_exists"])
                self.assertEqual(result["health"], "unknown")
                self.assertEqual(result["warning"], "")
        run.assert_not_called()

    @patch.object(inspector, "run_command")
    def test_effective_policy_queries_for_both_managers(self, run):
        for kind, base in (
            ("systemd-system", ["systemctl"]),
            ("systemd-user", ["systemctl", "--user"]),
        ):
            for policy in inspector.RESPAWN_POLICIES | {"no"}:
                with self.subTest(kind=kind, policy=policy):
                    run.reset_mock()
                    run.return_value = subprocess.CompletedProcess([], 0, policy + "\n")
                    manager = {"type": kind, "unit": "demo.service"}
                    self.assertEqual(inspector.detect_restart_policy(manager), policy)
                    run.assert_called_once_with(base + [
                        "show", "--property=Restart", "--value", "--", "demo.service",
                    ])

    @patch.object(inspector, "run_command")
    def test_unavailable_or_unrecognized_policy_is_unknown(self, run):
        for result in (
            None,
            subprocess.CompletedProcess([], 1, "always"),
            subprocess.CompletedProcess([], 0, ""),
            subprocess.CompletedProcess([], 0, "unexpected"),
        ):
            with self.subTest(result=result):
                run.return_value = result
                self.assertEqual(inspector.detect_restart_policy({
                    "type": "systemd-user", "unit": "demo.service",
                }), "unknown")

    @patch.object(inspector, "run_command")
    def test_non_service_does_not_query_systemctl(self, run):
        for manager in ({"type": "child-process"}, {"type": "systemd-user"}):
            self.assertEqual(inspector.detect_restart_policy(manager), "unknown")
        run.assert_not_called()


class CommandBuilderTests(unittest.TestCase):
    def test_split_cmdline_handles_quotes_blank_and_malformed_input(self):
        self.assertEqual(inspector.split_cmdline(""), [])
        self.assertEqual(
            inspector.split_cmdline('python "worker script.py" --flag'),
            ["python", "worker script.py", "--flag"],
        )
        self.assertEqual(
            inspector.split_cmdline('python "unterminated argument'),
            ["python", '"unterminated', "argument"],
        )

    def test_choose_respawn_search_term_prefers_launched_program(self):
        cases = [
            (
                {"pid": 1, "cmdline": "python3 -u worker.py --flag", "cwd": "/srv/app", "exe": "/usr/bin/python3"},
                "/srv/app/worker.py",
            ),
            (
                {"pid": 2, "cmdline": "python /opt/worker.py", "cwd": "/srv/app", "exe": "/usr/bin/python"},
                "/opt/worker.py",
            ),
            (
                {"pid": 3, "cmdline": "/usr/bin/node --flag /srv/server.js", "cwd": "/srv", "exe": "/usr/bin/node"},
                "/srv/server.js",
            ),
            (
                {"pid": 4, "cmdline": "/usr/bin/node server.js", "cwd": "/srv", "exe": "/usr/bin/node"},
                "/usr/bin/node",
            ),
            ({"pid": 77, "cmdline": "", "cwd": "", "exe": ""}, "77"),
        ]
        for process, expected in cases:
            with self.subTest(process=process):
                self.assertEqual(inspector.choose_respawn_search_term(process), expected)

    def test_build_respawn_test_commands_for_systemd_are_read_only(self):
        process = {"pid": 123}
        for kind, base in (
            ("systemd-system", ["systemctl"]),
            ("systemd-user", ["systemctl", "--user"]),
        ):
            with self.subTest(kind=kind):
                commands = inspector.build_respawn_test_commands(
                    process, {"type": kind, "unit": "demo.service"}
                )
                self.assertEqual(len(commands), 2)
                for command in commands:
                    parts = shlex.split(command)
                    self.assertEqual(parts[:len(base)], base)
                    self.assertIn(parts[len(base)], {"show", "status"})
                    self.assertIn("demo.service", parts)

    def test_build_respawn_test_commands_rejects_systemd_without_unit(self):
        self.assertEqual(
            inspector.build_respawn_test_commands(
                {"pid": 123}, {"type": "systemd-user", "unit": ""}
            ),
            [],
        )

    def test_build_respawn_test_commands_for_unmanaged_process_are_manual_only(self):
        commands = inspector.build_respawn_test_commands({
            "pid": 123,
            "cmdline": "python worker.py",
            "cwd": "/srv/demo",
            "exe": "/usr/bin/python3",
        })
        self.assertEqual(commands[0], "ps -fp 123")
        self.assertEqual(
            shlex.split(commands[1]),
            ["python", "diagnostics/process_inspector.py", "/srv/demo/worker.py"],
        )
        self.assertFalse(any(command.startswith("kill ") for command in commands))

    def test_safe_slice_target_blocks_generic_and_user_root_slices(self):
        unsafe = (
            "",
            "-.slice",
            "system.slice",
            "user.slice",
            "machine.slice",
            "app.slice",
            "session.slice",
            "background.slice",
            "user-1000.slice",
        )
        for slice_name in unsafe:
            with self.subTest(slice_name=slice_name):
                self.assertFalse(inspector.is_safe_slice_target(slice_name))
        self.assertFalse(inspector.is_safe_slice_target("app.slice"))
        self.assertTrue(inspector.is_safe_slice_target("demo-workers.slice"))

    def test_build_slice_recovery_commands_by_manager(self):
        self.assertEqual(
            inspector.build_slice_recovery_commands({
                "type": "systemd-user", "slice": "app.slice",
            }),
            [],
        )
        self.assertEqual(
            inspector.build_slice_recovery_commands({
                "type": "systemd-system", "slice": "demo.slice",
            }),
            ["systemctl status -- demo.slice"],
        )
        self.assertEqual(
            inspector.build_slice_recovery_commands({
                "type": "child-process", "slice": "demo.slice",
            }),
            [],
        )
        self.assertEqual(
            inspector.build_slice_recovery_commands({
                "type": "systemd-system", "slice": "system.slice",
            }),
            [],
        )

    def test_build_suggested_commands_for_systemd_healthy_and_orphaned(self):
        healthy = inspector.build_suggested_commands(
            {"pid": 123, "ppid": 1},
            {"type": "systemd-system", "unit": "demo.service", "health": "healthy"},
        )
        self.assertEqual(healthy, [
            "sudo systemctl status -- demo.service",
            "sudo systemctl stop -- demo.service",
            "sudo systemctl disable -- demo.service",
            "sudo journalctl -u demo.service -n 80 --no-pager",
        ])

        orphaned = inspector.build_suggested_commands(
            {"pid": 456, "ppid": 1},
            {"type": "systemd-user", "unit": "demo.service", "health": "orphaned"},
        )
        self.assertEqual(orphaned, [
            "systemctl --user status -- demo.service",
            "journalctl --user -u demo.service -n 80 --no-pager",
            "systemctl --user list-units --all",
            "systemctl --user list-unit-files",
            "systemd-cgls --user",
        ])
        self.assertNotIn(" stop ", " ".join(orphaned))
        self.assertNotIn(" disable ", " ".join(orphaned))

        unknown = inspector.build_suggested_commands(
            {"pid": 457, "ppid": 1},
            {"type": "systemd-system", "unit": "demo.service", "health": "unknown"},
        )
        self.assertNotIn(" stop ", " ".join(unknown))
        self.assertNotIn(" disable ", " ".join(unknown))

    def test_escaped_systemd_unit_is_shell_quoted_without_changing_target(self):
        unit = r"foo\x2dbar.service"
        commands = inspector.build_suggested_commands(
            {"pid": 123, "ppid": 1},
            {
                "type": "systemd-system",
                "unit": unit,
                "health": "healthy",
            },
        )

        for command in commands:
            parts = shlex.split(command)
            if "systemctl" in parts:
                self.assertEqual(parts[-1], unit)
            elif "journalctl" in parts:
                self.assertEqual(parts[parts.index("-u") + 1], unit)

        self.assertFalse(any("foox2dbar.service" in command for command in commands))

    def test_escaped_slice_is_shell_quoted_without_changing_target(self):
        slice_name = r"foo\x2dbar.slice"
        commands = inspector.build_slice_recovery_commands(
            {
                "type": "systemd-system",
                "slice": slice_name,
            }
        )

        self.assertEqual(len(commands), 1)
        self.assertEqual(shlex.split(commands[0])[-1], slice_name)
        self.assertNotIn("foox2dbar.slice", commands[0])

    def test_build_suggested_commands_for_non_systemd_processes(self):
        child = inspector.build_suggested_commands(
            {"pid": 123, "ppid": 42}, {"type": "child-process"}
        )
        self.assertEqual(child, ["ps -fp 123", "ps -fp 42", "pstree -sp 123"])

        unknown = inspector.build_suggested_commands(
            {"pid": 123, "ppid": 1}, {"type": "unknown"}
        )
        self.assertEqual(unknown, ["ps -fp 123", "pstree -sp 123"])


class AdviceConfidenceAndGroupingTests(unittest.TestCase):
    def test_signal_specific_expectations(self):
        for policy, expected in {
            "no": "no automatic restart",
            "always": "after SIGTERM or SIGKILL",
            "on-success": "after SIGTERM, not SIGKILL",
            "on-failure": "after SIGKILL, not SIGTERM",
            "on-abnormal": "after SIGKILL, not SIGTERM",
            "on-abort": "after SIGKILL, not SIGTERM",
            "on-watchdog": "only a watchdog timeout",
            "unknown": "behavior unknown",
        }.items():
            with self.subTest(policy=policy):
                advice = inspector.build_recovery_advice({
                    "type": "systemd-system", "health": "healthy",
                    "unit": "demo.service", "restart_policy": policy,
                })
                self.assertIn(expected, advice["summary"])
                self.assertIn("MainPID", " ".join(advice["details"]))
                self.assertIn("RestartPreventExitStatus", " ".join(advice["details"]))

    def test_orphaned_recovery_advice_never_recommends_stopping_broad_slice(self):
        broad = inspector.build_recovery_advice({
            "type": "systemd-user",
            "health": "orphaned",
            "unit": "demo.service",
            "slice": "app.slice",
            "restart_policy": "unknown",
        })
        self.assertIn("not-found", broad["summary"])
        self.assertNotIn("Surrounding slice: app.slice", broad["details"])
        self.assertNotIn("stopping the surrounding slice", " ".join(broad["recommended_order"]).lower())

        specific = inspector.build_recovery_advice({
            "type": "systemd-system",
            "health": "orphaned",
            "unit": "demo.service",
            "slice": "demo-workers.slice",
            "restart_policy": "unknown",
        })
        self.assertIn("Surrounding slice: demo-workers.slice", specific["details"])
        self.assertIn("confirm its full process scope", " ".join(specific["recommended_order"]))
        self.assertNotIn("stop the surrounding slice", " ".join(specific["recommended_order"]).lower())

    def test_unknown_systemd_health_gets_diagnostic_only_advice(self):
        advice = inspector.build_recovery_advice({
            "type": "systemd-user",
            "health": "unknown",
            "unit": "demo.service",
            "warning": "Bus unavailable",
            "restart_policy": "unknown",
        })

        self.assertIn("inconclusive", advice["summary"].lower())
        self.assertIn("Bus unavailable", advice["details"])
        self.assertIn("No orphaned-unit conclusion", " ".join(advice["details"]))
        self.assertIn("read-only", " ".join(advice["recommended_order"]).lower())

    def test_application_and_unknown_recovery_advice(self):
        application = inspector.build_recovery_advice({
            "type": "application-managed", "health": "unknown",
        })
        self.assertIn("application", application["summary"].lower())
        self.assertIn("parent process", " ".join(application["details"]).lower())

        unknown = inspector.build_recovery_advice({"type": "unknown", "health": "unknown"})
        self.assertIn("No specific", unknown["summary"])
        self.assertIn("parent chain", " ".join(unknown["recommended_order"]).lower())

    def test_build_group_key_prefers_unit_then_slice_then_pid(self):
        process = {"pid": 123}
        self.assertEqual(
            inspector.build_group_key(process, {
                "type": "systemd-user", "unit": "demo.service", "slice": "app.slice",
            }),
            "systemd-user:demo.service",
        )
        self.assertEqual(
            inspector.build_group_key(process, {"type": "user-session", "slice": "app.slice"}),
            "user-session:app.slice",
        )
        self.assertEqual(inspector.build_group_key(process, {"type": "unknown"}), "pid:123")

    def test_build_confidence_score_reaches_100_with_all_signals(self):
        confidence = inspector.build_confidence_score(
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
                "restart_policy": "on-failure",
                "health": "healthy",
            },
            [{"pid": 123}],
        )
        self.assertEqual(confidence["score"], 100)
        self.assertEqual(len(confidence["signals"]), 6)
        self.assertEqual(confidence["warnings"], [])

    def test_build_confidence_score_reports_unknown_or_orphaned_warnings(self):
        unknown = inspector.build_confidence_score(
            {
                "type": "unknown",
                "unit": "",
                "slice": "",
                "restart_policy": "unknown",
                "health": "unknown",
            },
            [],
        )
        self.assertEqual(unknown["score"], 0)
        self.assertIn("No clear process manager detected.", unknown["warnings"])
        self.assertIn("Parent chain could not be resolved.", unknown["warnings"])

        orphaned = inspector.build_confidence_score(
            {
                "type": "systemd-user",
                "unit": "demo.service",
                "slice": "app.slice",
                "restart_policy": "unknown",
                "health": "orphaned",
            },
            [],
        )
        self.assertIn("Unit from cgroup is not loaded.", orphaned["warnings"])
        self.assertIn(
            "systemd explicitly reported LoadState=not-found.",
            orphaned["warnings"],
        )

    def test_group_results_merges_same_key_and_preserves_first_primary(self):
        first = {"group_key": "service:demo", "process": {"pid": 10, "name": "a"}}
        second = {"group_key": "service:demo", "process": {"pid": 11, "name": "b"}}
        third = {"group_key": "pid:12", "process": {"pid": 12, "name": "c"}}

        groups = inspector.group_results([first, second, third])

        self.assertEqual(len(groups), 2)
        self.assertIs(groups[0]["primary"], first)
        self.assertEqual(groups[0]["process_count"], 2)
        self.assertEqual(groups[0]["pids"], [10, 11])
        self.assertEqual([p["name"] for p in groups[0]["processes"]], ["a", "b"])
        self.assertEqual(groups[1]["pids"], [12])


class AnalysisIntegrationTests(unittest.TestCase):
    @patch.object(inspector, "get_parent_chain", return_value=[])
    @patch.object(inspector, "find_processes_by_query")
    @patch.object(inspector, "run_command")
    def test_analysis_only_runs_show_and_exposes_diagnosis(self, run, find, parents):
        for kind, cgroup in (
            ("systemd-system", "0::/system.slice/demo.service"),
            (
                "systemd-user",
                "0::/user.slice/user-1000.slice/app.slice/demo.service",
            ),
        ):
            with self.subTest(kind=kind):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess(
                    [],
                    0,
                    (
                        "LoadState=loaded\n"
                        "ActiveState=active\n"
                        "SubState=running\n"
                        "Restart=on-failure\n"
                        "MainPID=123\n"
                    ),
                )
                find.return_value = [
                    {
                        "pid": 123,
                        "ppid": 1,
                        "uid": 1000,
                        "cgroup": cgroup,
                    }
                ]

                with patch.object(inspector.os, "getuid", return_value=1000):
                    result = inspector.analyze_query("demo")[0]

                self.assertEqual(result["manager"]["health"], "healthy")
                self.assertEqual(len(run.call_args_list), 1)

                for call in run.call_args_list:
                    base = inspector.systemctl_base(kind)
                    self.assertEqual(
                        call.args[0][:len(base)],
                        base,
                    )
                    self.assertIn("show", call.args[0])
                    self.assertIn("--", call.args[0])
                    self.assertEqual(call.args[0][-1], "demo.service")

                for command in result["respawn_test_commands"]:
                    parts = shlex.split(command)
                    base = inspector.systemctl_base(kind)
                    self.assertEqual(parts[:len(base)], base)
                    self.assertIn(parts[len(base)], {"show", "status"})

                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    inspector.print_process_result(result)
                self.assertIn(
                    "after SIGKILL, not SIGTERM",
                    output.getvalue(),
                )

    @patch.object(inspector, "get_parent_chain")
    @patch.object(inspector, "find_processes_by_query")
    @patch.object(inspector, "run_command")
    def test_analysis_of_child_process_uses_no_systemctl_and_builds_complete_result(
        self,
        run,
        find,
        parents,
    ):
        process = {
            "pid": 123,
            "ppid": 42,
            "uid": 1000,
            "name": "worker",
            "cmdline": "python worker.py",
            "exe": "/usr/bin/python3",
            "cwd": "/srv/demo",
            "cgroup": "",
        }
        find.return_value = [process]
        parents.return_value = [
            process,
            {"pid": 42, "ppid": 1, "uid": 1000, "name": "launcher"},
        ]

        result = inspector.analyze_query("worker")[0]

        run.assert_not_called()
        self.assertEqual(result["owner_hint"], "child process")
        self.assertEqual(result["manager"]["type"], "child-process")
        self.assertEqual(result["manager"]["restart_policy"], "unknown")
        self.assertEqual(result["group_key"], "pid:123")
        self.assertIn("ps -fp 42", result["suggested_commands"])
        self.assertEqual(result["respawn_test_commands"][0], "ps -fp 123")
        self.assertFalse(
            any(
                command.startswith("kill ")
                for command in result["respawn_test_commands"]
            )
        )
        self.assertEqual(result["slice_recovery_commands"], [])
        self.assertGreater(result["confidence"]["score"], 0)

        application_summary = inspector.build_recovery_advice(
            {
                "type": "application-managed",
                "health": "unknown",
            }
        )["summary"]
        self.assertIn("application", application_summary.lower())
        self.assertIn("launcher", application_summary.lower())
        self.assertEqual(result["parent_chain"], parents.return_value)


if __name__ == "__main__":
    unittest.main()
