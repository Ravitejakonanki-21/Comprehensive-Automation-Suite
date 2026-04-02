"""
config.py — Central configuration loader for Automation Suite.

Reads configs/settings.ini and exposes typed helpers for every module.
All modules should import from here instead of reading the .ini directly.
"""

import configparser
import os
import sys
from pathlib import Path

# ── Resolve project root (one level up from this file) ──────────────────────
BASE_DIR: Path = Path(__file__).resolve().parent
CONFIG_PATH: Path = BASE_DIR / "configs" / "settings.ini"

# ── Singleton parser ─────────────────────────────────────────────────────────
_parser = configparser.ConfigParser(interpolation=None)

def _load() -> None:
    """Load (or reload) the settings file."""
    if not CONFIG_PATH.exists():
        print(f"[config] WARNING: settings.ini not found at {CONFIG_PATH}. "
              "Using built-in defaults.", file=sys.stderr)
        return
    _parser.read(CONFIG_PATH, encoding="utf-8")

_load()  # Load at import time


# ── Generic helpers ──────────────────────────────────────────────────────────

def get(section: str, key: str, fallback: str = "") -> str:
    """Return a raw string value from the config."""
    return _parser.get(section, key, fallback=fallback).strip()


def get_bool(section: str, key: str, fallback: bool = False) -> bool:
    """Return a boolean value from the config."""
    return _parser.getboolean(section, key, fallback=fallback)


def get_int(section: str, key: str, fallback: int = 0) -> int:
    """Return an integer value from the config."""
    return _parser.getint(section, key, fallback=fallback)


def get_float(section: str, key: str, fallback: float = 0.0) -> float:
    """Return a float value from the config."""
    return _parser.getfloat(section, key, fallback=fallback)


def get_list(section: str, key: str, fallback: list | None = None) -> list[str]:
    """Return a comma-separated value as a Python list (strips whitespace)."""
    raw = get(section, key, "")
    if not raw:
        return fallback if fallback is not None else []
    return [item.strip() for item in raw.split(",") if item.strip()]


def get_path(section: str, key: str, fallback: str = "") -> Path:
    """Return a config value resolved as an absolute Path."""
    raw = get(section, key, fallback)
    p = Path(raw).expanduser()
    return p if p.is_absolute() else BASE_DIR / p


# ── Module-specific config objects ───────────────────────────────────────────

class GeneralConfig:
    app_name: str        = get("general", "app_name", "Automation Suite")
    version: str         = get("general", "version", "1.0.0")
    debug: bool          = get_bool("general", "debug", False)
    log_level: str       = get("general", "log_level", "INFO")
    log_dir: Path        = get_path("general", "log_dir", "logs")


class FileOrganizerConfig:
    watch_folder: Path   = get_path("file_organizer", "watch_folder", "~/Downloads")
    output_folder: Path  = get_path("file_organizer", "output_folder", "~/Organized")
    poll_interval: int   = get_int("file_organizer", "poll_interval", 5)
    action: str          = get("file_organizer", "action", "move")   # move|copy|log_only


class WebScraperConfig:
    proxy_list: list[str]     = get_list("web_scraper", "proxy_list")
    request_delay: tuple[float, float] = tuple(                        # type: ignore[assignment]
        float(x) for x in get_list("web_scraper", "request_delay", ["2", "5"])
    )
    max_retries: int           = get_int("web_scraper", "max_retries", 3)
    timeout: int               = get_int("web_scraper", "timeout", 15)
    output_dir: Path           = get_path("web_scraper", "output_dir", "data/scraped")
    chromedriver_path: str     = get("web_scraper", "chromedriver_path", "")
    headless: bool             = get_bool("web_scraper", "headless", True)


class EmailConfig:
    smtp_host: str        = get("email_automation", "smtp_host", "smtp.gmail.com")
    smtp_port: int        = get_int("email_automation", "smtp_port", 587)
    use_tls: bool         = get_bool("email_automation", "use_tls", True)
    # TODO: Replace placeholder values via settings.ini before sending real emails
    sender_email: str     = get("email_automation", "sender_email", "TODO_YOUR_EMAIL@gmail.com")
    sender_password: str  = get("email_automation", "sender_password", "TODO_YOUR_APP_PASSWORD")
    default_recipient: list[str] = get_list(
        "email_automation", "default_recipient", ["TODO_RECIPIENT@example.com"]
    )
    template_dir: Path    = get_path("email_automation", "template_dir", "templates")
    smtp_retries: int     = get_int("email_automation", "smtp_retries", 2)


class SystemMonitorConfig:
    cpu_threshold: float       = get_float("system_monitor", "cpu_threshold", 85.0)
    ram_threshold: float       = get_float("system_monitor", "ram_threshold", 80.0)
    disk_threshold: float      = get_float("system_monitor", "disk_threshold", 90.0)
    network_threshold_mbps: float = get_float("system_monitor", "network_threshold_mbps", 100.0)
    poll_interval: int         = get_int("system_monitor", "poll_interval", 5)
    report_dir: Path           = get_path("system_monitor", "report_dir", "data/reports")
    email_alerts: bool         = get_bool("system_monitor", "email_alerts", False)
    alert_email: str           = get("system_monitor", "alert_email", "")


class TaskSchedulerConfig:
    tasks_file: Path     = get_path("task_scheduler", "tasks_file", "configs/tasks.json")
    tick_interval: int   = get_int("task_scheduler", "tick_interval", 1)


class GUIConfig:
    window_size: str     = get("gui", "window_size", "1200x750")
    theme: str           = get("gui", "theme", "dark")
    refresh_interval: int = get_int("gui", "refresh_interval", 3000)


# ── Convenience instances (import these in other modules) ────────────────────
general_cfg         = GeneralConfig()
file_organizer_cfg  = FileOrganizerConfig()
web_scraper_cfg     = WebScraperConfig()
email_cfg           = EmailConfig()
system_monitor_cfg  = SystemMonitorConfig()
task_scheduler_cfg  = TaskSchedulerConfig()
gui_cfg             = GUIConfig()


# ── Ensure key runtime directories exist ─────────────────────────────────────
def ensure_dirs() -> None:
    """Create runtime directories (logs, reports, scraped data) if missing."""
    dirs = [
        general_cfg.log_dir,
        system_monitor_cfg.report_dir,
        web_scraper_cfg.output_dir,
        email_cfg.template_dir,
        task_scheduler_cfg.tasks_file.parent,
    ]
    for d in dirs:
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"[config] Could not create directory {d}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    ensure_dirs()
    print(f"App      : {general_cfg.app_name} v{general_cfg.version}")
    print(f"Log dir  : {general_cfg.log_dir}")
    print(f"Watch    : {file_organizer_cfg.watch_folder}")
    print(f"SMTP host: {email_cfg.smtp_host}:{email_cfg.smtp_port}")
    print(f"CPU alert: {system_monitor_cfg.cpu_threshold}%")
