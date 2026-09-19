import queue
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from diagnostics import process_analysis
from diagnostics import process_inspector
from diagnostics import process_inspector_adapter
from ui import diagnostics_window


class ProcessAnalysisCacheTests(unittest.TestCase):
    @patch.object(process_analysis.inspector, "get_parent_chain", return_value=[])
    @patch.object(process_analysis.inspector, "run_command")
    @patch.object(process_analysis.inspector, "detect_manager")
    @patch.object(process_analysis.inspector, "find_processes_by_query")
    def test_same_unit_is_queried_once_and_main_pid_selects_primary(
        self,
        find_processes,
        detect_manager,
        run_command,
        get_parent_chain,
    ):
        find_processes.return_value = [
            {
                "pid": 21,
                "ppid": 20,
                "uid": 1000,
                "name": "worker",
                "cmdline": "python worker.py",
            },
            {
                "pid": 20,
                "ppid": 1,
                "uid": 1000,
                "name": "main",
                "cmdline": "python main.py",
            },
        ]
        detect_manager.side_effect = [
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
            },
            {
                "type": "systemd-system",
                "unit": "demo.service",
                "slice": "system.slice",
            },
        ]
        run_command.return_value = subprocess.CompletedProcess(
            [],
            0,
            (
                "LoadState=loaded\n"
                "ActiveState=active\n"
                "SubState=running\n"
                "Restart=always\n"
                "MainPID=20\n"
            ),
        )

        results = process_analysis.analyze_query("demo")
        groups = process_inspector.group_results(results)

        self.assertEqual(len(results), 2)
        run_command.assert_called_once_with(
            [
                "systemctl",
                "show",
                "--property=LoadState",
                "--property=ActiveState",
                "--property=SubState",
                "--property=Restart",
                "--property=MainPID",
                "--no-pager",
                "--",
                "demo.service",
            ]
        )
        self.assertEqual(results[0]["manager"]["restart_policy"], "always")
        self.assertEqual(results[0]["manager"]["main_pid"], 20)
        self.assertEqual(results[1]["manager"]["main_pid"], 20)
        self.assertEqual(groups[0]["primary"]["process"]["pid"], 20)
        self.assertEqual(groups[0]["primary_reason"], "systemd-main-pid")

    def test_user_cache_key_includes_uid(self):
        first = process_analysis.manager_cache_key(
            {
                "type": "systemd-user",
                "uid": 1000,
                "unit": "demo.service",
            }
        )
        second = process_analysis.manager_cache_key(
            {
                "type": "systemd-user",
                "uid": 1001,
                "unit": "demo.service",
            }
        )

        self.assertEqual(first, ("systemd-user", 1000, "demo.service"))
        self.assertEqual(second, ("systemd-user", 1001, "demo.service"))
        self.assertNotEqual(first, second)

    @patch.object(process_analysis.inspector, "run_command")
    @patch.object(process_analysis.inspector, "detect_manager")
    @patch.object(process_analysis.inspector, "find_processes_by_query")
    def test_cancellation_after_external_query_stops_remaining_work(
        self,
        find_processes,
        detect_manager,
        run_command,
    ):
        cancelled = {"value": False}
        find_processes.return_value = [
            {"pid": 10, "ppid": 1},
            {"pid": 20, "ppid": 1},
        ]
        detect_manager.side_effect = [
            {
                "type": "systemd-system",
                "unit": "one.service",
                "slice": "system.slice",
            },
            {
                "type": "systemd-system",
                "unit": "two.service",
                "slice": "system.slice",
            },
        ]

        def fake_run(command):
            cancelled["value"] = True
            return subprocess.CompletedProcess(
                command,
                0,
                "LoadState=loaded\nRestart=no\nMainPID=10\n",
            )

        run_command.side_effect = fake_run

        results = process_analysis.analyze_query(
            "demo",
            should_cancel=lambda: cancelled["value"],
        )

        self.assertEqual(results, [])
        self.assertEqual(run_command.call_count, 1)
        self.assertEqual(detect_manager.call_count, 1)


class AdapterCancellationTests(unittest.TestCase):
    @patch.object(process_inspector_adapter, "group_results", return_value=[])
    @patch.object(process_inspector_adapter, "analyze_query", return_value=[])
    def test_grouped_adapter_forwards_optional_cancel_callback(
        self,
        analyze_query,
        group_results,
    ):
        callback = Mock(return_value=False)

        result = process_inspector_adapter.analyze_grouped_query(
            "demo",
            should_cancel=callback,
        )

        self.assertEqual(result, [])
        analyze_query.assert_called_once_with(
            "demo",
            should_cancel=callback,
        )
        group_results.assert_called_once_with([])


class DiagnosticsWorkerCancellationTests(unittest.TestCase):
    def make_window(self):
        window = diagnostics_window.DiagnosticsWindow.__new__(
            diagnostics_window.DiagnosticsWindow
        )
        window.closed = False
        window.analysis_request_id = 7
        window.analysis_queue = queue.Queue()
        window.analysis_cancel_event = None
        window.on_close = None
        return window

    def test_cancelled_worker_does_not_enqueue_stale_result(self):
        window = self.make_window()
        cancel_event = threading.Event()

        def fake_analysis(query, should_cancel=None):
            self.assertEqual(query, "demo")
            cancel_event.set()
            self.assertTrue(should_cancel())
            return [{"group_key": "stale"}]

        with patch.object(
            diagnostics_window,
            "analyze_grouped_query",
            side_effect=fake_analysis,
        ):
            window._analysis_worker(7, "demo", cancel_event)

        self.assertTrue(window.analysis_queue.empty())

    def test_close_signals_running_worker_before_destroying_window(self):
        window = self.make_window()
        cancel_event = threading.Event()
        window.analysis_cancel_event = cancel_event
        window.window = Mock()
        window.on_close = Mock()

        window.close()

        self.assertTrue(window.closed)
        self.assertTrue(cancel_event.is_set())
        self.assertEqual(window.analysis_request_id, 8)
        window.on_close.assert_called_once_with()
        window.window.destroy.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
