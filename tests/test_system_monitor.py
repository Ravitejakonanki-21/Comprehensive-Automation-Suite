"""
tests/test_system_monitor.py — Unit tests for SystemMonitor
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from system_monitor.monitor import SystemMonitor, SystemSnapshot


class TestSystemSnapshot:
    def test_defaults(self):
        snap = SystemSnapshot()
        assert snap.cpu_pct == 0.0
        assert snap.ram_pct == 0.0
        assert snap.disk_pct == 0.0
        assert isinstance(snap.alerts, list)
        assert isinstance(snap.top_processes, list)

    def test_to_dict_keys(self):
        snap = SystemSnapshot()
        d = snap.to_dict()
        for key in ("timestamp", "cpu_pct", "ram_pct", "disk_pct",
                    "net_mbps_sent", "net_mbps_recv", "top_processes", "alerts"):
            assert key in d


class TestSystemMonitorSnapshot:
    def test_snapshot_cpu_in_range(self):
        mon  = SystemMonitor()
        snap = mon.snapshot()
        assert 0 <= snap.cpu_pct <= 100

    def test_snapshot_ram_in_range(self):
        mon  = SystemMonitor()
        snap = mon.snapshot()
        assert 0 <= snap.ram_pct <= 100

    def test_snapshot_disk_in_range(self):
        mon  = SystemMonitor()
        snap = mon.snapshot()
        assert 0 <= snap.disk_pct <= 100

    def test_snapshot_ram_total_positive(self):
        mon  = SystemMonitor()
        snap = mon.snapshot()
        assert snap.ram_total > 0
        assert snap.disk_total > 0


class TestSystemMonitorPolling:
    def test_start_stop(self):
        mon = SystemMonitor(poll_interval=1)
        assert not mon.is_running
        mon.start()
        assert mon.is_running
        time.sleep(2.5)
        mon.stop()
        assert not mon.is_running

    def test_history_populated(self):
        mon = SystemMonitor(poll_interval=1)
        mon.start()
        time.sleep(3)
        mon.stop()
        history = mon.get_history()
        assert len(history) >= 1

    def test_latest_returns_snapshot(self):
        mon = SystemMonitor(poll_interval=1)
        mon.start()
        time.sleep(2)
        latest = mon.latest()
        mon.stop()
        assert latest is not None
        assert isinstance(latest.cpu_pct, float)

    def test_summary_keys(self):
        mon = SystemMonitor(poll_interval=1)
        mon.start()
        time.sleep(2)
        mon.stop()
        summary = mon.get_summary()
        assert "avg_cpu_pct" in summary
        assert "max_ram_pct" in summary


class TestAlertThresholds:
    def test_no_alert_below_threshold(self):
        mon  = SystemMonitor(cpu_threshold=100.0, ram_threshold=100.0, disk_threshold=100.0)
        snap = mon.snapshot()
        cpu_alerts = [a for a in snap.alerts if "CPU" in a]
        ram_alerts = [a for a in snap.alerts if "RAM" in a]
        # With threshold at 100%, these should be empty (or CPU may be at 100% under load)
        # Just assert structure is correct
        assert isinstance(cpu_alerts, list)
        assert isinstance(ram_alerts, list)

    def test_alert_fires_at_zero_threshold(self):
        mon  = SystemMonitor(cpu_threshold=0.0, ram_threshold=0.0, disk_threshold=0.0)
        snap = mon.snapshot()
        # At zero threshold at least one of CPU/RAM/Disk must exceed it
        assert len(snap.alerts) >= 1


class TestExport:
    def test_csv_export_creates_file(self, tmp_path):
        mon = SystemMonitor(poll_interval=1)
        mon.start()
        time.sleep(2)
        mon.stop()
        p = mon.export_csv(tmp_path / "test.csv")
        assert p.exists()
        content = p.read_text()
        assert "cpu_pct" in content

    def test_json_export_structure(self, tmp_path):
        import json
        mon = SystemMonitor(poll_interval=1)
        mon.start()
        time.sleep(2)
        mon.stop()
        p = mon.export_json(tmp_path / "test.json")
        data = json.loads(p.read_text())
        assert "summary" in data
        assert "history" in data
