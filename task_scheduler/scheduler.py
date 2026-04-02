"""
task_scheduler/scheduler.py — Cron-like task scheduler with JSON persistence.

Features:
  • schedule-lib intervals: every N seconds/minutes/hours/days, weekly, daily@HH:MM
  • Tasks persist to configs/tasks.json (survives restarts)
  • Named tasks, enable/disable without deleting
  • Run-count + last-run tracking
  • GUI-observable: get_tasks() returns live status dicts
  • Background thread tick loop
  • Independently runnable: python -m task_scheduler.scheduler

Usage:
    from task_scheduler.scheduler import TaskScheduler
    sched = TaskScheduler()
    sched.add_task("ping", lambda: print("ping"), interval="every:30:seconds")
    sched.start()
"""

import json
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import schedule

try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import task_scheduler_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace  # type: ignore
    task_scheduler_cfg = SimpleNamespace(  # type: ignore
        tasks_file=Path("configs/tasks.json"), tick_interval=1,
    )
    import logging
    def get_logger(name, **kw):  # type: ignore
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("task_scheduler.scheduler", log_filename="task_scheduler")


# ── Task definition ───────────────────────────────────────────────────────────

class ScheduledTask:
    """
    Represents a single scheduled task.

    interval format (string):
        "every:N:seconds"      — every N seconds
        "every:N:minutes"      — every N minutes
        "every:N:hours"        — every N hours
        "every:N:days"         — every N days
        "daily:HH:MM"          — once a day at HH:MM
        "weekly:WEEKDAY:HH:MM" — e.g. "weekly:monday:09:00"
    """

    def __init__(
        self,
        name:     str,
        interval: str,
        func:     Callable | None = None,
        func_ref: str | None = None,    # dotted string for JSON persistence
        args:     list | None = None,
        kwargs:   dict | None = None,
        enabled:  bool = True,
        task_id:  str | None = None,
    ) -> None:
        self.task_id  = task_id or str(uuid.uuid4())[:8]
        self.name     = name
        self.interval = interval
        self.func     = func
        self.func_ref = func_ref or ""
        self.args     = args or []
        self.kwargs   = kwargs or {}
        self.enabled  = enabled
        self.run_count  = 0
        self.last_run   = ""
        self.last_status = "pending"
        self.last_error  = ""
        self._job: schedule.Job | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id":     self.task_id,
            "name":        self.name,
            "interval":    self.interval,
            "func_ref":    self.func_ref,
            "args":        self.args,
            "kwargs":      self.kwargs,
            "enabled":     self.enabled,
            "run_count":   self.run_count,
            "last_run":    self.last_run,
            "last_status": self.last_status,
            "last_error":  self.last_error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScheduledTask":
        t = cls(
            name=data["name"], interval=data["interval"],
            func_ref=data.get("func_ref", ""),
            args=data.get("args", []), kwargs=data.get("kwargs", {}),
            enabled=data.get("enabled", True), task_id=data.get("task_id"),
        )
        t.run_count   = data.get("run_count", 0)
        t.last_run    = data.get("last_run", "")
        t.last_status = data.get("last_status", "pending")
        t.last_error  = data.get("last_error", "")
        return t


# ── Scheduler ────────────────────────────────────────────────────────────────

class TaskScheduler:
    """
    Cron-like scheduler with persistence, enable/disable, and GUI observability.
    """

    def __init__(self) -> None:
        self._tasks: dict[str, ScheduledTask] = {}
        self._lock   = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False
        self._scheduler = schedule.Scheduler()
        self._tasks_file = Path(task_scheduler_cfg.tasks_file)
        self._tick  = task_scheduler_cfg.tick_interval
        self._tasks_file.parent.mkdir(parents=True, exist_ok=True)
        self._load_from_disk()
        log.info("TaskScheduler ready | tasks_file=%s", self._tasks_file)

    # ── Public API ────────────────────────────────────────────────────────────

    def add_task(
        self,
        name:     str,
        func:     Callable,
        interval: str,
        args:     list | None = None,
        kwargs:   dict | None = None,
        func_ref: str | None = None,
        enabled:  bool = True,
    ) -> str:
        """
        Register a new task. Returns its task_id.

        interval examples:
            "every:30:seconds", "every:5:minutes", "every:1:hours",
            "daily:08:30", "weekly:monday:09:00"
        """
        task = ScheduledTask(
            name=name, interval=interval, func=func,
            func_ref=func_ref, args=args, kwargs=kwargs, enabled=enabled,
        )
        with self._lock:
            self._tasks[task.task_id] = task
        if enabled:
            self._register_job(task)
        self._save_to_disk()
        log.info("Task added: [%s] %s | interval=%s", task.task_id, name, interval)
        return task.task_id

    def remove_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.pop(task_id, None)
        if not task:
            log.warning("Task not found: %s", task_id)
            return False
        if task._job:
            try:
                self._scheduler.cancel_job(task._job)
            except Exception:
                pass
        self._save_to_disk()
        log.info("Task removed: [%s] %s", task_id, task.name)
        return True

    def enable_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
        if not task:
            return False
        task.enabled = True
        self._register_job(task)
        self._save_to_disk()
        log.info("Task enabled: [%s] %s", task_id, task.name)
        return True

    def disable_task(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
        if not task:
            return False
        task.enabled = False
        if task._job:
            try:
                self._scheduler.cancel_job(task._job)
            except Exception:
                pass
            task._job = None
        self._save_to_disk()
        log.info("Task disabled: [%s] %s", task_id, task.name)
        return True

    def run_now(self, task_id: str) -> bool:
        """Trigger a task immediately (outside the scheduler)."""
        with self._lock:
            task = self._tasks.get(task_id)
        if not task or not task.func:
            log.warning("Cannot run task %s (not found or no callable)", task_id)
            return False
        self._execute(task)
        return True

    def get_tasks(self) -> list[dict]:
        with self._lock:
            return [t.to_dict() for t in self._tasks.values()]

    def get_task(self, task_id: str) -> dict | None:
        with self._lock:
            t = self._tasks.get(task_id)
        return t.to_dict() if t else None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread  = threading.Thread(
            target=self._tick_loop, daemon=True, name="task-scheduler"
        )
        self._thread.start()
        log.info("TaskScheduler started (daemon thread)")

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        log.info("TaskScheduler stopped.")

    @property
    def is_running(self) -> bool:
        return self._running

    # ── Interval parser ───────────────────────────────────────────────────────

    def _register_job(self, task: ScheduledTask) -> None:
        if task._job:
            try:
                self._scheduler.cancel_job(task._job)
            except Exception:
                pass

        interval = task.interval
        parts     = interval.split(":")

        def _runner():
            self._execute(task)

        try:
            if parts[0] == "every":
                _, n, unit = parts
                job = getattr(self._scheduler.every(int(n)), unit).do(_runner)
            elif parts[0] == "daily":
                _, hh_mm = parts[0], parts[1] + ":" + parts[2]
                job = self._scheduler.every().day.at(hh_mm).do(_runner)
            elif parts[0] == "weekly":
                _, weekday, hh, mm = parts
                job = getattr(self._scheduler.every(), weekday).at(f"{hh}:{mm}").do(_runner)
            else:
                log.error("Unknown interval format: %s", interval)
                return
            task._job = job
        except Exception as exc:
            log.error("Could not register job for task %s: %s", task.name, exc)

    # ── Executor ──────────────────────────────────────────────────────────────

    def _execute(self, task: ScheduledTask) -> None:
        if not task.enabled or not task.func:
            return
        task.last_run = datetime.now().isoformat(timespec="seconds")
        try:
            log.info("Running task [%s] %s", task.task_id, task.name)
            task.func(*task.args, **task.kwargs)
            task.run_count  += 1
            task.last_status = "ok"
            task.last_error  = ""
            log.info("Task [%s] finished OK (total runs: %d)", task.task_id, task.run_count)
        except Exception as exc:
            task.last_status = "error"
            task.last_error  = traceback.format_exc()
            log.error("Task [%s] %s failed: %s", task.task_id, task.name, exc)
        finally:
            self._save_to_disk()

    # ── Tick loop ─────────────────────────────────────────────────────────────

    def _tick_loop(self) -> None:
        while self._running:
            try:
                self._scheduler.run_pending()
            except Exception as exc:
                log.error("Scheduler tick error: %s", exc)
            time.sleep(self._tick)

    # ── Persistence ───────────────────────────────────────────────────────────

    def _save_to_disk(self) -> None:
        try:
            with self._lock:
                data = [t.to_dict() for t in self._tasks.values()]
            with open(self._tasks_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError as exc:
            log.error("Could not save tasks to disk: %s", exc)

    def _load_from_disk(self) -> None:
        if not self._tasks_file.exists():
            return
        try:
            with open(self._tasks_file, encoding="utf-8") as f:
                data = json.load(f)
            for d in data:
                task = ScheduledTask.from_dict(d)
                # func cannot be restored from JSON (no pickle) — must be re-registered by caller
                self._tasks[task.task_id] = task
            log.info("Loaded %d tasks from disk (callables must be re-registered).", len(data))
        except (json.JSONDecodeError, OSError) as exc:
            log.error("Could not load tasks from disk: %s", exc)

    def __enter__(self) -> "TaskScheduler":
        self.start()
        return self

    def __exit__(self, *_) -> None:
        self.stop()


# ── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Task Scheduler — Automation Suite")
    parser.add_argument("--demo", action="store_true", help="Run a 20s demo with test tasks")
    args = parser.parse_args()

    if args.demo:
        counter: dict[str, int] = {"n": 0}

        def task_a():
            counter["n"] += 1
            print(f"  [Task A] tick #{counter['n']} @ {datetime.now().strftime('%H:%M:%S')}")

        def task_b():
            print(f"  [Task B] running @ {datetime.now().strftime('%H:%M:%S')}")

        with TaskScheduler() as sched:
            sched.add_task("Heartbeat", task_a, "every:5:seconds")
            sched.add_task("Report", task_b, "every:10:seconds")
            print("Scheduler demo (20s) — Ctrl+C to stop early\n")
            try:
                for _ in range(20):
                    time.sleep(1)
                    tasks = sched.get_tasks()
                    enabled = [t["name"] for t in tasks if t["enabled"]]
            except KeyboardInterrupt:
                pass
            print("\nFinal task states:")
            for t in sched.get_tasks():
                print(f"  [{t['task_id']}] {t['name']:20s} | runs={t['run_count']} | last={t['last_run']}")
    else:
        print("Use --demo to run a 20-second demonstration.")
