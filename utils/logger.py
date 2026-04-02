"""
utils/logger.py — Centralised rotating-file logger for Automation Suite.

Usage (in any module):
    from utils.logger import get_logger
    log = get_logger(__name__)
    log.info("Module started")

Features:
  • RotatingFileHandler — caps each log file at 5 MB, keeps 5 backups
  • Coloured console output (no external lib required)
  • One log file per module in the configured logs/ directory
  • Log level driven by GeneralConfig.log_level (set in settings.ini)
"""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ── Import config (with graceful fallback if run standalone) ─────────────────
try:
    from config import general_cfg  # type: ignore
    _LOG_DIR   = Path(general_cfg.log_dir)
    _LOG_LEVEL = getattr(logging, general_cfg.log_level.upper(), logging.INFO)
except Exception:
    _LOG_DIR   = Path(__file__).resolve().parent.parent / "logs"
    _LOG_LEVEL = logging.INFO

_LOG_DIR.mkdir(parents=True, exist_ok=True)

# ── Max 5 MB per file, keep 5 rotations ─────────────────────────────────────
_MAX_BYTES  = 5 * 1024 * 1024   # 5 MB
_BACKUP_CNT = 5

# ── ANSI colour codes for the console handler ────────────────────────────────
_COLOURS: dict[int, str] = {
    logging.DEBUG:    "\033[36m",   # Cyan
    logging.INFO:     "\033[32m",   # Green
    logging.WARNING:  "\033[33m",   # Yellow
    logging.ERROR:    "\033[31m",   # Red
    logging.CRITICAL: "\033[35m",   # Magenta
}
_RESET = "\033[0m"


class _ColouredFormatter(logging.Formatter):
    """Inject ANSI colours into console log records."""

    FMT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    DATEFMT = "%Y-%m-%d %H:%M:%S"

    def format(self, record: logging.LogRecord) -> str:
        colour = _COLOURS.get(record.levelno, "")
        record.levelname = f"{colour}{record.levelname}{_RESET}"
        return super().format(record)


class _PlainFormatter(logging.Formatter):
    """Plain formatter for file output (no ANSI codes in log files)."""

    FMT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    DATEFMT = "%Y-%m-%d %H:%M:%S"

    def __init__(self) -> None:
        super().__init__(fmt=self.FMT, datefmt=self.DATEFMT)


# ── Registry so we never add duplicate handlers ──────────────────────────────
_registry: dict[str, logging.Logger] = {}


def get_logger(name: str, log_filename: str | None = None) -> logging.Logger:
    """
    Return a named logger with both console and rotating-file handlers.

    Args:
        name:         Logger name — use __name__ from the calling module.
        log_filename: Optional explicit filename (no extension). Defaults to
                      the last segment of `name` (e.g. 'organizer').

    Returns:
        Configured logging.Logger instance.
    """
    if name in _registry:
        return _registry[name]

    logger = logging.getLogger(name)
    logger.setLevel(_LOG_LEVEL)
    logger.propagate = False  # Prevent double-logging via root logger

    # ── File handler ─────────────────────────────────────────────────────────
    stem = log_filename or name.split(".")[-1]
    log_path = _LOG_DIR / f"{stem}.log"
    fh = RotatingFileHandler(
        log_path,
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_CNT,
        encoding="utf-8",
    )
    fh.setLevel(_LOG_LEVEL)
    fh.setFormatter(_PlainFormatter())

    # ── Console handler ───────────────────────────────────────────────────────
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(_LOG_LEVEL)
    ch.setFormatter(
        _ColouredFormatter(
            fmt=_ColouredFormatter.FMT,
            datefmt=_ColouredFormatter.DATEFMT,
        )
    )

    logger.addHandler(fh)
    logger.addHandler(ch)

    _registry[name] = logger
    return logger


def set_global_level(level: str | int) -> None:
    """
    Dynamically change the log level for all registered loggers.

    Args:
        level: A string ('DEBUG', 'INFO', …) or a logging constant.
    """
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    for lg in _registry.values():
        lg.setLevel(level)
        for handler in lg.handlers:
            handler.setLevel(level)


# ── Quick smoke-test when run directly ───────────────────────────────────────
if __name__ == "__main__":
    log = get_logger("utils.logger", log_filename="test_logger")
    log.debug("DEBUG — detailed diagnostic info")
    log.info("INFO  — module started successfully")
    log.warning("WARNING — something unusual happened")
    log.error("ERROR — an error occurred but execution continues")
    log.critical("CRITICAL — system cannot continue")
    print(f"\nLog written to: {_LOG_DIR}/test_logger.log")
