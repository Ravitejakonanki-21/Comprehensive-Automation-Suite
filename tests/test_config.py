"""
tests/test_config.py — Unit tests for config.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from config import (
    get, get_bool, get_int, get_float, get_list, get_path,
    general_cfg, file_organizer_cfg, email_cfg, system_monitor_cfg,
    task_scheduler_cfg, gui_cfg,
)


class TestConfigHelpers:
    def test_get_returns_string(self):
        val = get("general", "app_name", "default")
        assert isinstance(val, str)
        assert len(val) > 0

    def test_get_fallback(self):
        val = get("nonexistent_section", "nonexistent_key", "FALLBACK")
        assert val == "FALLBACK"

    def test_get_bool(self):
        val = get_bool("general", "debug", False)
        assert isinstance(val, bool)

    def test_get_int(self):
        val = get_int("file_organizer", "poll_interval", 5)
        assert isinstance(val, int)
        assert val > 0

    def test_get_float(self):
        val = get_float("system_monitor", "cpu_threshold", 85.0)
        assert isinstance(val, float)
        assert 0 < val <= 100

    def test_get_list_empty(self):
        val = get_list("web_scraper", "proxy_list", [])
        assert isinstance(val, list)

    def test_get_path(self):
        p = get_path("general", "log_dir", "logs")
        assert isinstance(p, Path)


class TestConfigObjects:
    def test_general_cfg(self):
        assert general_cfg.app_name
        assert general_cfg.version

    def test_file_organizer_cfg(self):
        assert isinstance(file_organizer_cfg.poll_interval, int)
        assert file_organizer_cfg.action in ("move", "copy", "log_only")

    def test_email_cfg(self):
        assert email_cfg.smtp_port in (25, 465, 587, 2525)
        assert isinstance(email_cfg.use_tls, bool)

    def test_system_monitor_thresholds(self):
        assert 0 < system_monitor_cfg.cpu_threshold <= 100
        assert 0 < system_monitor_cfg.ram_threshold <= 100
        assert 0 < system_monitor_cfg.disk_threshold <= 100

    def test_gui_cfg(self):
        assert "x" in gui_cfg.window_size   # e.g. "1200x750"
        assert gui_cfg.theme in ("dark", "light")
