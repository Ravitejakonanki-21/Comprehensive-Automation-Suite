"""
main.py — Entry point for the Comprehensive Automation Suite.

Responsibilities:
  1. Ensure runtime directories exist
  2. Initialise all module instances
  3. Start background services (monitor, scheduler, organizer if configured)
  4. Inject module references into the GUI dashboard
  5. Launch the Tkinter main loop
"""

import sys
import threading
from pathlib import Path

# ── Ensure project root is on sys.path ───────────────────────────────────────
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── Config first ─────────────────────────────────────────────────────────────
from config import ensure_dirs, general_cfg, system_monitor_cfg  # noqa: E402

ensure_dirs()

from utils.logger import get_logger  # noqa: E402

log = get_logger("main", log_filename="main")


def _init_modules():
    """Instantiate all automation modules. Returns a dict of module instances."""
    modules: dict = {}

    # ── File Organizer ────────────────────────────────────────────────────────
    try:
        from file_organizer.organizer import FileOrganizer
        modules["organizer"] = FileOrganizer()
        log.info("FileOrganizer loaded")
    except Exception as exc:
        log.error("FileOrganizer init failed: %s", exc)
        modules["organizer"] = None

    # ── Web Scraper ───────────────────────────────────────────────────────────
    try:
        from web_scraper.scraper import WebScraper
        modules["scraper"] = WebScraper()
        log.info("WebScraper loaded")
    except Exception as exc:
        log.error("WebScraper init failed: %s", exc)
        modules["scraper"] = None

    # ── Emailer ───────────────────────────────────────────────────────────────
    try:
        from email_automation.emailer import Emailer
        modules["emailer"] = Emailer()
        log.info("Emailer loaded")
    except Exception as exc:
        log.error("Emailer init failed: %s", exc)
        modules["emailer"] = None

    # ── System Monitor ────────────────────────────────────────────────────────
    try:
        from system_monitor.monitor import SystemMonitor
        modules["monitor"] = SystemMonitor()
        log.info("SystemMonitor loaded")
    except Exception as exc:
        log.error("SystemMonitor init failed: %s", exc)
        modules["monitor"] = None

    # ── Task Scheduler ────────────────────────────────────────────────────────
    try:
        from task_scheduler.scheduler import TaskScheduler
        modules["scheduler"] = TaskScheduler()
        log.info("TaskScheduler loaded")
    except Exception as exc:
        log.error("TaskScheduler init failed: %s", exc)
        modules["scheduler"] = None

    return modules


def _start_background_services(modules: dict) -> None:
    """Auto-start monitor and scheduler in background threads."""

    monitor = modules.get("monitor")
    if monitor:
        threading.Thread(target=monitor.start, daemon=True, name="sysmon-autostart").start()
        log.info("SystemMonitor auto-started")

    scheduler = modules.get("scheduler")
    if scheduler:
        threading.Thread(target=scheduler.start, daemon=True, name="scheduler-autostart").start()
        log.info("TaskScheduler auto-started")


def _register_built_in_tasks(modules: dict) -> None:
    """Register built-in recurring tasks into the task scheduler."""
    scheduler = modules.get("scheduler")
    monitor   = modules.get("monitor")

    if not scheduler:
        return

    # ── Auto-export system monitor report every 1 hour ─────────────────────
    if monitor:
        def _export_report():
            try:
                monitor.export_csv()
                monitor.export_json()
                log.info("Scheduled monitor report exported")
            except Exception as exc:
                log.error("Scheduled report export failed: %s", exc)

        scheduler.add_task(
            name="System Report Export",
            func=_export_report,
            interval="every:1:hours",
            func_ref="system_monitor.monitor.SystemMonitor.export_csv",
        )
        log.info("Built-in task registered: System Report Export")


def main() -> None:
    log.info("=" * 60)
    log.info("Starting %s v%s", general_cfg.app_name, general_cfg.version)
    log.info("=" * 60)

    # ── Initialise all modules ────────────────────────────────────────────────
    modules = _init_modules()

    # ── Start background services ─────────────────────────────────────────────
    _start_background_services(modules)

    # ── Register built-in scheduled tasks ─────────────────────────────────────
    try:
        _register_built_in_tasks(modules)
    except Exception as exc:
        log.error("Built-in task registration failed: %s", exc)

    # ── Launch GUI (blocks until window closed) ───────────────────────────────
    try:
        from gui.dashboard import Dashboard
        app = Dashboard()
        # Inject module references so tabs can control them
        app.organizer = modules.get("organizer")
        app.scraper   = modules.get("scraper")
        app.emailer   = modules.get("emailer")
        app.monitor   = modules.get("monitor")
        app.scheduler = modules.get("scheduler")
        log.info("GUI initialised — entering Tk main loop")
        app.mainloop()
    except ImportError as exc:
        log.critical("GUI could not be loaded: %s", exc)
        sys.exit(1)
    except Exception as exc:
        log.critical("Fatal error in GUI: %s", exc, exc_info=True)
        sys.exit(1)

    # ── Cleanup on exit ───────────────────────────────────────────────────────
    log.info("Main loop exited — shutting down services …")
    for name, svc in modules.items():
        if svc and hasattr(svc, "is_running") and svc.is_running:
            try:
                svc.stop()
                log.info("%s stopped cleanly", name)
            except Exception as exc:
                log.warning("Error stopping %s: %s", name, exc)
    log.info("Goodbye.")


if __name__ == "__main__":
    main()
