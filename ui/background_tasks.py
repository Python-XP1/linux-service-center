"""Threaded Tkinter task runner.

Background workers never touch Tk widgets directly. Results are delivered back
to the Tk thread through a queue polled with root.after().
"""

from __future__ import annotations

from dataclasses import dataclass
import queue
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any


@dataclass
class _PendingTask:
    key: str | None
    on_success: Callable[[Any], None] | None
    on_error: Callable[[Exception], None] | None
    on_timeout: Callable[[], None] | None
    deadline: float | None
    timed_out: bool = False


class UiTaskRunner:
    """Run bounded amounts of blocking work without blocking Tk's main loop."""

    def __init__(
        self,
        root,
        *,
        poll_interval_ms: int = 50,
        max_workers: int = 4,
    ):
        self.root = root
        self.poll_interval_ms = poll_interval_ms
        self._results: queue.Queue[tuple[int, bool, Any]] = queue.Queue()
        self._pending: dict[int, _PendingTask] = {}
        self._active_keys: dict[str, int] = {}
        self._next_task_id = 1
        self._closed = False
        self._poll_id = None
        self._worker_slots = threading.BoundedSemaphore(max_workers)
        self._schedule_poll()

    def is_active(self, key: str) -> bool:
        return key in self._active_keys

    def submit(
        self,
        func: Callable[[], Any],
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        on_timeout: Callable[[], None] | None = None,
        key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> bool:
        if self._closed:
            return False

        if key is not None and key in self._active_keys:
            return False

        if not self._worker_slots.acquire(blocking=False):
            return False

        task_id = self._next_task_id
        self._next_task_id += 1

        deadline = None
        if timeout_seconds is not None:
            deadline = time.monotonic() + max(0.0, float(timeout_seconds))

        self._pending[task_id] = _PendingTask(
            key=key,
            on_success=on_success,
            on_error=on_error,
            on_timeout=on_timeout,
            deadline=deadline,
        )
        if key is not None:
            self._active_keys[key] = task_id

        worker = threading.Thread(
            target=self._worker,
            args=(task_id, func),
            daemon=True,
        )
        worker.start()
        return True

    def close(self) -> None:
        self._closed = True
        self._pending.clear()
        self._active_keys.clear()

        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def _worker(self, task_id: int, func: Callable[[], Any]) -> None:
        try:
            value = func()
        except Exception as error:
            self._results.put((task_id, False, error))
        else:
            self._results.put((task_id, True, value))
        finally:
            self._worker_slots.release()

    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            self._poll_id = self.root.after(
                self.poll_interval_ms,
                self._poll,
            )
        except Exception:
            self._poll_id = None

    def _release_task(self, task_id: int) -> _PendingTask | None:
        pending = self._pending.pop(task_id, None)
        if pending is None:
            return None

        if pending.key is not None:
            active_id = self._active_keys.get(pending.key)
            if active_id == task_id:
                self._active_keys.pop(pending.key, None)

        return pending

    def _poll(self) -> None:
        self._poll_id = None

        if self._closed:
            return

        now = time.monotonic()
        timed_out = [
            task_id
            for task_id, pending in self._pending.items()
            if (
                not pending.timed_out
                and pending.deadline is not None
                and now >= pending.deadline
            )
        ]

        for task_id in timed_out:
            pending = self._pending.get(task_id)
            if pending is None:
                continue

            # A UI timeout means "stop waiting", not "the worker stopped".
            # Keep the task/key reserved until the worker result actually
            # arrives so a slow operation cannot be duplicated repeatedly.
            pending.timed_out = True
            pending.deadline = None
            if pending.on_timeout is not None:
                self._invoke_callback(pending.on_timeout)

        while True:
            try:
                task_id, succeeded, payload = self._results.get_nowait()
            except queue.Empty:
                break

            pending = self._release_task(task_id)
            if pending is None:
                continue

            if pending.timed_out:
                # The UI already reported timeout. The completed worker only
                # releases its key here; its late result is intentionally stale.
                continue

            if succeeded:
                if pending.on_success is not None:
                    self._invoke_callback(pending.on_success, payload)
            elif pending.on_error is not None:
                self._invoke_callback(pending.on_error, payload)

        self._schedule_poll()

    @staticmethod
    def _invoke_callback(callback: Callable, *args) -> None:
        try:
            callback(*args)
        except Exception:
            traceback.print_exc()
