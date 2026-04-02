"""
tests/test_task_scheduler.py — Unit tests for TaskScheduler
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from task_scheduler.scheduler import TaskScheduler, ScheduledTask


class TestScheduledTask:
    def test_defaults(self):
        t = ScheduledTask(name="Test", interval="every:5:seconds")
        assert t.enabled is True
        assert t.run_count == 0
        assert t.task_id

    def test_to_dict_keys(self):
        t = ScheduledTask(name="Test", interval="every:5:seconds")
        d = t.to_dict()
        for key in ("task_id", "name", "interval", "enabled", "run_count", "last_run"):
            assert key in d

    def test_from_dict_roundtrip(self):
        t1 = ScheduledTask(name="Demo", interval="every:10:minutes")
        d  = t1.to_dict()
        t2 = ScheduledTask.from_dict(d)
        assert t2.name     == t1.name
        assert t2.interval == t1.interval
        assert t2.task_id  == t1.task_id


class TestTaskSchedulerAPI:
    def test_add_and_get_task(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        result = {"ran": False}
        def _fn(): result["ran"] = True
        tid = s.add_task("TestJob", _fn, "every:60:seconds")
        assert tid
        tasks = s.get_tasks()
        names = [t["name"] for t in tasks]
        assert "TestJob" in names

    def test_remove_task(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        def _fn(): pass
        tid = s.add_task("TempJob", _fn, "every:60:seconds")
        assert s.remove_task(tid)
        assert not any(t["task_id"] == tid for t in s.get_tasks())

    def test_disable_and_enable(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        def _fn(): pass
        tid = s.add_task("ToggleJob", _fn, "every:60:seconds")
        s.disable_task(tid)
        assert not s.get_task(tid)["enabled"]
        s.enable_task(tid)
        assert s.get_task(tid)["enabled"]

    def test_run_now(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        counter = {"n": 0}
        def _fn(): counter["n"] += 1
        tid = s.add_task("RunNowJob", _fn, "every:60:seconds")
        s.run_now(tid)
        time.sleep(0.2)
        assert counter["n"] == 1
        assert s.get_task(tid)["run_count"] == 1

    def test_task_executes_on_schedule(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        counter = {"n": 0}
        def _fn(): counter["n"] += 1
        s.add_task("FastJob", _fn, "every:2:seconds")
        s.start()
        time.sleep(5)
        s.stop()
        assert counter["n"] >= 2

    def test_error_in_task_doesnt_crash_scheduler(self, tmp_path):
        s = TaskScheduler()
        s._tasks_file = tmp_path / "tasks.json"
        def _bad(): raise RuntimeError("intentional error")
        s.add_task("BadJob", _bad, "every:1:seconds")
        s.start()
        time.sleep(2.5)
        s.stop()
        task = [t for t in s.get_tasks() if t["name"] == "BadJob"][0]
        assert task["last_status"] == "error"
        assert "intentional error" in task["last_error"]

    def test_persistence(self, tmp_path):
        tasks_file = tmp_path / "tasks.json"
        s1 = TaskScheduler()
        s1._tasks_file = tasks_file
        def _fn(): pass
        s1.add_task("PersistJob", _fn, "every:60:seconds")
        # Reload from disk
        s2 = TaskScheduler()
        s2._tasks_file = tasks_file
        s2._load_from_disk()
        names = [t["name"] for t in s2.get_tasks()]
        assert "PersistJob" in names
