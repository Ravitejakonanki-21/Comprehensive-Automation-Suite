"""
system_monitor/monitor.py — Real-time system monitor with alert thresholds.

Features:
  • CPU, RAM, Disk, Network, Process monitoring via psutil
  • Configurable alert thresholds (settings.ini)
  • Email alerts via Emailer integration
  • Background polling thread (non-blocking)
  • Snapshot history (rolling window of N samples)
  • CSV + JSON report export
  • Independently runnable: python -m system_monitor.monitor

Usage:
    from system_monitor.monitor import SystemMonitor
    mon = SystemMonitor()
    mon.start()           # begin background polling
    snap = mon.snapshot() # get current readings
    mon.stop()
    mon.export_csv()
"""

import csv
import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil

try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import system_monitor_cfg, email_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace  # type: ignore
    system_monitor_cfg = SimpleNamespace(  # type: ignore
        cpu_threshold=85.0, ram_threshold=80.0, disk_threshold=90.0,
        network_threshold_mbps=100.0, poll_interval=5,
        report_dir=Path("data/reports"), email_alerts=False, alert_email="",
    )
    import logging
    def get_logger(name, **kw):  # type: ignore
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("system_monitor.monitor", log_filename="system_monitor")

# Max history samples kept in memory (rolling window)
_MAX_HISTORY = 500


# ── Data snapshot ─────────────────────────────────────────────────────────────

class SystemSnapshot:
    """One point-in-time reading of all system metrics."""

    def __init__(self) -> None:
        self.timestamp   = datetime.now().isoformat(timespec="seconds")
        self.cpu_pct     = 0.0
        self.ram_total   = 0
        self.ram_used    = 0
        self.ram_pct     = 0.0
        self.disk_total  = 0
        self.disk_used   = 0
        self.disk_pct    = 0.0
        self.net_bytes_sent = 0
        self.net_bytes_recv = 0
        self.net_mbps_sent  = 0.0
        self.net_mbps_recv  = 0.0
        self.top_processes: list[dict[str, Any]] = []
        self.alerts: list[str] = []

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp":      self.timestamp,
            "cpu_pct":        self.cpu_pct,
            "ram_pct":        self.ram_pct,
            "ram_used_mb":    round(self.ram_used / 1024 / 1024, 1),
            "ram_total_mb":   round(self.ram_total / 1024 / 1024, 1),
            "disk_pct":       self.disk_pct,
            "disk_used_gb":   round(self.disk_used / 1024 / 1024 / 1024, 2),
            "disk_total_gb":  round(self.disk_total / 1024 / 1024 / 1024, 2),
            "net_mbps_sent":  self.net_mbps_sent,
            "net_mbps_recv":  self.net_mbps_recv,
            "top_processes":  self.top_processes,
            "alerts":         self.alerts,
        }


# ── Main monitor class ────────────────────────────────────────────────────────

class SystemMonitor:
    """
    Polls system metrics at a configurable interval, fires alerts,
    and maintains a rolling history of snapshots.
    """

    def __init__(
        self,
        cpu_threshold:  float | None = None,
        ram_threshold:  float | None = None,
        disk_threshold: float | None = None,
        net_threshold:  float | None = None,
        poll_interval:  int   | None = None,
    ) -> None:
        self._cpu_th  = cpu_threshold  or system_monitor_cfg.cpu_threshold
        self._ram_th  = ram_threshold  or system_monitor_cfg.ram_threshold
        self._disk_th = disk_threshold or system_monitor_cfg.disk_threshold
        self._net_th  = net_threshold  or system_monitor_cfg.network_threshold_mbps
        self._interval = poll_interval or system_monitor_cfg.poll_interval

        self._history: deque[SystemSnapshot] = deque(maxlen=_MAX_HISTORY)
        self._lock    = threading.Lock()
        self._thread: threading.Thread | None = None
        self._running = False

        # Network baseline for delta calculation
        self._prev_net = psutil.net_io_counters()
        self._prev_time = time.monotonic()

        # Alert cooldown: don't spam the same alert within 60s
        self._alert_cooldown: dict[str, float] = {}
        self._alert_cooldown_sec = 60

        # Ensure report directory
        self._report_dir = Path(system_monitor_cfg.report_dir)
        self._report_dir.mkdir(parents=True, exist_ok=True)

        log.info("SystemMonitor ready | interval=%ds | thresholds CPU=%.0f%% RAM=%.0f%% Disk=%.0f%%",
                 self._interval, self._cpu_th, self._ram_th, self._disk_th)

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start background polling thread."""
        if self._running:
            log.warning("SystemMonitor already running.")
            return
        self._running = True
        self._thread  = threading.Thread(
            target=self._poll_loop, daemon=True, name="sysmon-poller"
        )
        self._thread.start()
        log.info("SystemMonitor started (daemon thread)")

    def stop(self) -> None:
        """Stop background polling."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=self._interval + 2)
        log.info("SystemMonitor stopped.")

    @property
    def is_running(self) -> bool:
        return self._running

    def snapshot(self) -> SystemSnapshot:
        """Take an immediate one-off snapshot (does NOT store in history)."""
        return self._collect()

    def latest(self) -> SystemSnapshot | None:
        """Return the most recent polled snapshot, or None if not started."""
        with self._lock:
            return self._history[-1] if self._history else None

    def get_history(self, last_n: int | None = None) -> list[dict]:
        with self._lock:
            items = list(self._history)
        if last_n:
            items = items[-last_n:]
        return [s.to_dict() for s in items]

    def get_summary(self) -> dict[str, Any]:
        """Aggregate stats over the stored history."""
        history = self.get_history()
        if not history:
            return {}

        def _avg(key: str) -> float:
            vals = [h[key] for h in history if isinstance(h.get(key), (int, float))]
            return round(sum(vals) / len(vals), 2) if vals else 0.0

        def _max(key: str) -> float:
            vals = [h[key] for h in history if isinstance(h.get(key), (int, float))]
            return round(max(vals), 2) if vals else 0.0

        return {
            "samples":       len(history),
            "avg_cpu_pct":   _avg("cpu_pct"),
            "max_cpu_pct":   _max("cpu_pct"),
            "avg_ram_pct":   _avg("ram_pct"),
            "max_ram_pct":   _max("ram_pct"),
            "avg_disk_pct":  _avg("disk_pct"),
        }

    # ── Export ────────────────────────────────────────────────────────────────

    def export_csv(self, path: Path | str | None = None) -> Path:
        ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = Path(path or self._report_dir / f"sysmon_{ts}.csv")
        data = self.get_history()
        if not data:
            log.warning("No history to export.")
            return path
        flat_keys = ["timestamp", "cpu_pct", "ram_pct", "ram_used_mb", "ram_total_mb",
                     "disk_pct", "disk_used_gb", "disk_total_gb",
                     "net_mbps_sent", "net_mbps_recv"]
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=flat_keys, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
        log.info("CSV export → %s", path)
        return path

    def export_json(self, path: Path | str | None = None) -> Path:
        ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = Path(path or self._report_dir / f"sysmon_{ts}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({
                "summary": self.get_summary(),
                "history": self.get_history(),
            }, f, indent=2)
        log.info("JSON export → %s", path)
        return path

    # ── Internal ──────────────────────────────────────────────────────────────

    def _collect(self) -> SystemSnapshot:
        snap = SystemSnapshot()

        # ── CPU ──────────────────────────────────────────────────────────────
        try:
            snap.cpu_pct = psutil.cpu_percent(interval=1)
        except Exception as exc:
            log.error("CPU read error: %s", exc)

        # ── RAM ──────────────────────────────────────────────────────────────
        try:
            vm = psutil.virtual_memory()
            snap.ram_total = vm.total
            snap.ram_used  = vm.used
            snap.ram_pct   = vm.percent
        except Exception as exc:
            log.error("RAM read error: %s", exc)

        # ── Disk ─────────────────────────────────────────────────────────────
        try:
            du = psutil.disk_usage("/")
            snap.disk_total = du.total
            snap.disk_used  = du.used
            snap.disk_pct   = du.percent
        except Exception as exc:
            log.error("Disk read error: %s", exc)

        # ── Network (delta) ───────────────────────────────────────────────────
        try:
            now_net  = psutil.net_io_counters()
            now_time = time.monotonic()
            elapsed  = now_time - self._prev_time or 1.0
            sent_bps = (now_net.bytes_sent - self._prev_net.bytes_sent) / elapsed
            recv_bps = (now_net.bytes_recv - self._prev_net.bytes_recv) / elapsed
            snap.net_bytes_sent = now_net.bytes_sent
            snap.net_bytes_recv = now_net.bytes_recv
            snap.net_mbps_sent  = round(sent_bps / 1024 / 1024, 3)
            snap.net_mbps_recv  = round(recv_bps / 1024 / 1024, 3)
            self._prev_net  = now_net
            self._prev_time = now_time
        except Exception as exc:
            log.error("Network read error: %s", exc)

        # ── Top 5 processes by CPU ────────────────────────────────────────────
        try:
            procs = []
            for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
                try:
                    procs.append(p.info)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            snap.top_processes = sorted(
                procs, key=lambda x: x.get("cpu_percent") or 0, reverse=True
            )[:5]
        except Exception as exc:
            log.error("Process list error: %s", exc)

        # ── Alert checks ──────────────────────────────────────────────────────
        snap.alerts = self._check_alerts(snap)

        return snap

    def _check_alerts(self, snap: SystemSnapshot) -> list[str]:
        alerts: list[str] = []
        now = time.monotonic()

        checks = [
            ("CPU",     snap.cpu_pct,      self._cpu_th,  "cpu_pct"),
            ("RAM",     snap.ram_pct,      self._ram_th,  "ram_pct"),
            ("Disk",    snap.disk_pct,     self._disk_th, "disk_pct"),
            ("Network", snap.net_mbps_sent, self._net_th, "net_mbps"),
        ]
        for name, value, threshold, key in checks:
            if value >= threshold:
                msg = f"{name} at {value:.1f}% (threshold {threshold:.0f}%)"
                alerts.append(msg)
                # Cooldown check
                last = self._alert_cooldown.get(key, 0)
                if now - last > self._alert_cooldown_sec:
                    self._alert_cooldown[key] = now
                    log.warning("ALERT: %s", msg)
                    self._fire_alert(name, key, value, threshold)

        return alerts

    def _fire_alert(self, alert_type: str, metric: str, value: float, threshold: float) -> None:
        if not system_monitor_cfg.email_alerts or not system_monitor_cfg.alert_email:
            return
        try:
            from email_automation.emailer import Emailer
            em = Emailer()
            em.send_alert(
                alert_type=alert_type, metric=metric,
                value=f"{value:.1f}%", threshold=f"{threshold:.0f}%",
                to=[system_monitor_cfg.alert_email],
            )
        except Exception as exc:
            log.error("Alert email failed: %s", exc)

    def _poll_loop(self) -> None:
        log.debug("Poll loop started")
        while self._running:
            try:
                snap = self._collect()
                with self._lock:
                    self._history.append(snap)
                log.debug("Poll: CPU=%.1f%% RAM=%.1f%% Disk=%.1f%%",
                          snap.cpu_pct, snap.ram_pct, snap.disk_pct)
            except Exception as exc:
                log.error("Poll loop error: %s", exc)
            time.sleep(self._interval)

    def __enter__(self) -> "SystemMonitor":
        self.start()
        return self

    def __exit__(self, *_) -> None:
        self.stop()


# ── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="System Monitor — Automation Suite")
    parser.add_argument("--duration", type=int, default=15, help="Seconds to monitor (default 15)")
    parser.add_argument("--interval", type=int, default=3,  help="Poll interval in seconds")
    args = parser.parse_args()

    print(f"Monitoring for {args.duration}s (interval={args.interval}s) …\n")

    with SystemMonitor(poll_interval=args.interval) as mon:
        for _ in range(args.duration // args.interval):
            time.sleep(args.interval)
            snap = mon.latest()
            if snap:
                alerts_str = " ⚠️ " + " | ".join(snap.alerts) if snap.alerts else ""
                print(f"[{snap.timestamp}] CPU:{snap.cpu_pct:5.1f}%  "
                      f"RAM:{snap.ram_pct:5.1f}%  Disk:{snap.disk_pct:5.1f}%  "
                      f"Net↑{snap.net_mbps_sent:.2f}MB/s  ↓{snap.net_mbps_recv:.2f}MB/s"
                      f"{alerts_str}")

    print("\nSummary:", mon.get_summary())
    mon.export_csv()
    mon.export_json()
