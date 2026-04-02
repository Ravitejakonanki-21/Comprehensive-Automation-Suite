"""
file_organizer/organizer.py — Watchdog-based automatic file organizer.

Features:
  • Real-time monitoring via watchdog FileSystemEventHandler
  • Configurable categories (extension → subfolder mapping)
  • Actions: move | copy | log_only
  • Duplicate handling (auto-rename with counter suffix)
  • Export activity log as CSV or JSON
  • Independently runnable:  python -m file_organizer.organizer
  • Thread-safe — safe to use with Tkinter GUI

Usage:
    from file_organizer.organizer import FileOrganizer
    org = FileOrganizer()
    org.start()        # begin watching (non-blocking)
    org.stop()         # stop watching
    org.get_stats()    # returns dict of activity stats
"""

import csv
import json
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.polling import PollingObserver

# ── Config & logger (graceful fallback when run standalone) ──────────────────
try:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from config import file_organizer_cfg
    from utils.logger import get_logger
except ImportError:
    from types import SimpleNamespace  # type: ignore
    file_organizer_cfg = SimpleNamespace(  # type: ignore
        watch_folder=Path.home() / "Downloads",
        output_folder=Path.home() / "Organized",
        poll_interval=5,
        action="move",
    )

    import logging

    def get_logger(name: str, **kw):  # type: ignore
        logging.basicConfig(level=logging.DEBUG)
        return logging.getLogger(name)

log = get_logger("file_organizer.organizer", log_filename="file_organizer")

# ── Extension → category mapping ─────────────────────────────────────────────
CATEGORY_MAP: dict[str, str] = {
    # Images
    ".jpg": "Images", ".jpeg": "Images", ".png": "Images", ".gif": "Images",
    ".bmp": "Images", ".svg": "Images", ".webp": "Images", ".ico": "Images",
    ".tiff": "Images", ".heic": "Images",
    # Documents
    ".pdf": "Documents", ".doc": "Documents", ".docx": "Documents",
    ".txt": "Documents", ".md": "Documents", ".rst": "Documents",
    ".odt": "Documents", ".rtf": "Documents",
    # Spreadsheets
    ".xls": "Spreadsheets", ".xlsx": "Spreadsheets", ".csv": "Spreadsheets",
    ".ods": "Spreadsheets",
    # Presentations
    ".ppt": "Presentations", ".pptx": "Presentations", ".key": "Presentations",
    ".odp": "Presentations",
    # Videos
    ".mp4": "Videos", ".mkv": "Videos", ".avi": "Videos", ".mov": "Videos",
    ".wmv": "Videos", ".flv": "Videos", ".webm": "Videos", ".m4v": "Videos",
    # Audio
    ".mp3": "Audio", ".wav": "Audio", ".flac": "Audio", ".aac": "Audio",
    ".ogg": "Audio", ".m4a": "Audio", ".wma": "Audio",
    # Archives
    ".zip": "Archives", ".rar": "Archives", ".tar": "Archives",
    ".gz": "Archives", ".bz2": "Archives", ".7z": "Archives", ".xz": "Archives",
    # Code
    ".py": "Code", ".js": "Code", ".ts": "Code", ".html": "Code",
    ".css": "Code", ".java": "Code", ".c": "Code", ".cpp": "Code",
    ".h": "Code", ".go": "Code", ".rs": "Code", ".rb": "Code",
    ".php": "Code", ".sh": "Code", ".bat": "Code", ".json": "Code",
    ".xml": "Code", ".yaml": "Code", ".yml": "Code", ".toml": "Code",
    # Executables / Apps
    ".exe": "Executables", ".msi": "Executables", ".dmg": "Executables",
    ".app": "Executables", ".deb": "Executables", ".rpm": "Executables",
    # Data / Databases
    ".db": "Data", ".sqlite": "Data", ".sql": "Data",
    ".pkl": "Data", ".parquet": "Data", ".h5": "Data",
    # Fonts
    ".ttf": "Fonts", ".otf": "Fonts", ".woff": "Fonts", ".woff2": "Fonts",
}

# Files/directories to ignore during monitoring
IGNORE_NAMES: set[str] = {".DS_Store", "Thumbs.db", "desktop.ini", ".gitkeep"}


# ── Duplicate handler ─────────────────────────────────────────────────────────

def _resolve_duplicate(dest: Path) -> Path:
    """
    If `dest` already exists, append _(1), _(2), … until unique.
    Returns the final, unique destination path.
    """
    if not dest.exists():
        return dest
    stem, suffix, parent = dest.stem, dest.suffix, dest.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}_({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


# ── Activity record ───────────────────────────────────────────────────────────

class ActivityRecord:
    """Represents a single file-organizer action."""
    __slots__ = ("timestamp", "event_type", "src", "dest", "category", "status")

    def __init__(self, event_type: str, src: Path, dest: Path | None,
                 category: str, status: str) -> None:
        self.timestamp  = datetime.now().isoformat(timespec="seconds")
        self.event_type = event_type
        self.src        = str(src)
        self.dest       = str(dest) if dest else ""
        self.category   = category
        self.status     = status   # "ok" | "skipped" | "error"

    def to_dict(self) -> dict:
        return {
            "timestamp":  self.timestamp,
            "event_type": self.event_type,
            "source":     self.src,
            "destination":self.dest,
            "category":   self.category,
            "status":     self.status,
        }


# ── Watchdog event handler ────────────────────────────────────────────────────

class _OrganizerEventHandler(FileSystemEventHandler):
    """Internal watchdog handler — delegates to FileOrganizer._process."""

    def __init__(self, organizer: "FileOrganizer") -> None:
        super().__init__()
        self._organizer = organizer

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            # Small delay so the file finishes writing before we touch it
            time.sleep(0.5)
            self._organizer._process(Path(str(event.src_path)), "created")

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._organizer._process(Path(str(event.dest_path)), "moved_into_watch")


# ── Main organizer class ──────────────────────────────────────────────────────

class FileOrganizer:
    """
    Watchdog-based file organizer.

    Args:
        watch_folder:  Folder to monitor.  Defaults to config value.
        output_folder: Root folder for sorted files.  Defaults to config value.
        action:        "move" | "copy" | "log_only".  Defaults to config value.
        use_polling:   Force polling observer (useful on network / cloud drives).
    """

    def __init__(
        self,
        watch_folder:  Path | str | None = None,
        output_folder: Path | str | None = None,
        action:        str | None = None,
        use_polling:   bool = False,
    ) -> None:
        self.watch_folder  = Path(watch_folder  or file_organizer_cfg.watch_folder).expanduser()
        self.output_folder = Path(output_folder or file_organizer_cfg.output_folder).expanduser()
        self.action        = (action or file_organizer_cfg.action).lower()
        self._use_polling  = use_polling

        self._activity:  list[ActivityRecord] = []
        self._lock       = threading.Lock()
        self._observer:  Observer | None = None
        self._running    = False

        # Stats counters
        self._stats: dict[str, int] = {
            "moved": 0, "copied": 0, "skipped": 0, "errors": 0
        }

        # Ensure output folder exists
        self.output_folder.mkdir(parents=True, exist_ok=True)
        log.info("FileOrganizer ready | watch=%s | output=%s | action=%s",
                 self.watch_folder, self.output_folder, self.action)

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Start the watchdog observer in a background thread (non-blocking)."""
        if self._running:
            log.warning("FileOrganizer is already running.")
            return
        if not self.watch_folder.exists():
            log.error("Watch folder does not exist: %s", self.watch_folder)
            return

        handler = _OrganizerEventHandler(self)
        ObserverClass = PollingObserver if self._use_polling else Observer
        self._observer = ObserverClass(timeout=getattr(file_organizer_cfg, "poll_interval", 5))
        self._observer.schedule(handler, str(self.watch_folder), recursive=False)
        self._observer.start()
        self._running = True
        log.info("Watching folder: %s", self.watch_folder)

    def stop(self) -> None:
        """Stop the watchdog observer gracefully."""
        if self._observer and self._running:
            self._observer.stop()
            self._observer.join()
            self._running = False
            log.info("FileOrganizer stopped.")

    def organize_existing(self) -> int:
        """
        One-shot: organise all files currently in the watch folder.
        Returns the number of files processed.
        """
        if not self.watch_folder.exists():
            log.error("Watch folder does not exist: %s", self.watch_folder)
            return 0
        files = [
            f for f in self.watch_folder.iterdir()
            if f.is_file()
            and not f.name.startswith(".")
            and f.name not in IGNORE_NAMES
        ]
        log.info("Organising %d existing files …", len(files))
        for f in files:
            self._process(f, "existing")
        return len(files)

    @property
    def is_running(self) -> bool:
        return self._running

    def get_stats(self) -> dict:
        with self._lock:
            return dict(self._stats)

    def get_activity(self) -> list[dict]:
        with self._lock:
            return [r.to_dict() for r in self._activity]

    # ── Export helpers ────────────────────────────────────────────────────────

    def export_csv(self, output_path: Path | str | None = None) -> Path:
        """Export activity log to CSV. Returns the written file path."""
        if output_path is None:
            output_path = self.output_folder / "organizer_report.csv"
        output_path = Path(output_path)
        records = self.get_activity()
        if not records:
            log.warning("No activity to export.")
            return output_path
        fieldnames = ["timestamp", "event_type", "source", "destination", "category", "status"]
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(records)
        log.info("CSV report exported → %s", output_path)
        return output_path

    def export_json(self, output_path: Path | str | None = None) -> Path:
        """Export activity log to JSON. Returns the written file path."""
        if output_path is None:
            output_path = self.output_folder / "organizer_report.json"
        output_path = Path(output_path)
        records = self.get_activity()
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"stats": self.get_stats(), "activity": records}, f, indent=2)
        log.info("JSON report exported → %s", output_path)
        return output_path

    # ── Internal ──────────────────────────────────────────────────────────────

    def _categorize(self, file: Path) -> str:
        """Return category name based on file extension."""
        return CATEGORY_MAP.get(file.suffix.lower(), "Others")

    def _process(self, src: Path, event_type: str) -> None:
        """Core dispatch: categorise → determine dest → apply action."""
        # Ignore hidden files and known system files
        if src.name.startswith(".") or src.name in IGNORE_NAMES:
            return
        if not src.is_file():
            return

        category = self._categorize(src)
        dest_dir  = self.output_folder / category
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = _resolve_duplicate(dest_dir / src.name)

        try:
            if self.action == "move":
                shutil.move(str(src), str(dest))
                log.info("[MOVE] %s → %s", src.name, dest)
                with self._lock:
                    self._stats["moved"] += 1
                self._record(event_type, src, dest, category, "ok")

            elif self.action == "copy":
                shutil.copy2(str(src), str(dest))
                log.info("[COPY] %s → %s", src.name, dest)
                with self._lock:
                    self._stats["copied"] += 1
                self._record(event_type, src, dest, category, "ok")

            else:  # log_only
                log.info("[LOG_ONLY] %s → would go to %s/%s", src.name, category, dest.name)
                with self._lock:
                    self._stats["skipped"] += 1
                self._record(event_type, src, dest, category, "skipped")

        except PermissionError as exc:
            log.error("[PERM] %s — %s", src.name, exc)
            with self._lock:
                self._stats["errors"] += 1
            self._record(event_type, src, None, category, "error")
        except OSError as exc:
            log.error("[OS] %s — %s", src.name, exc)
            with self._lock:
                self._stats["errors"] += 1
            self._record(event_type, src, None, category, "error")

    def _record(self, event_type: str, src: Path, dest: Path | None,
                category: str, status: str) -> None:
        with self._lock:
            self._activity.append(
                ActivityRecord(event_type, src, dest, category, status)
            )

    # ── Context manager support ───────────────────────────────────────────────

    def __enter__(self) -> "FileOrganizer":
        self.start()
        return self

    def __exit__(self, *_) -> None:
        self.stop()


# ── Standalone entry point ────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="File Organizer — Automation Suite")
    parser.add_argument("--watch",   default=None, help="Folder to watch")
    parser.add_argument("--output",  default=None, help="Output base folder")
    parser.add_argument("--action",  default=None, choices=["move", "copy", "log_only"])
    parser.add_argument("--once",    action="store_true", help="Organise existing files and exit")
    parser.add_argument("--polling", action="store_true", help="Use polling observer")
    args = parser.parse_args()

    organizer = FileOrganizer(
        watch_folder=args.watch,
        output_folder=args.output,
        action=args.action,
        use_polling=args.polling,
    )

    if args.once:
        count = organizer.organize_existing()
        print(f"\nProcessed {count} files.")
        print(f"Stats: {organizer.get_stats()}")
        organizer.export_csv()
        organizer.export_json()
    else:
        print(f"Monitoring: {organizer.watch_folder}")
        print("Press Ctrl+C to stop …\n")
        with organizer:
            try:
                while True:
                    time.sleep(2)
            except KeyboardInterrupt:
                pass
        stats = organizer.get_stats()
        print(f"\nSession stats: {stats}")
        organizer.export_csv()
        organizer.export_json()
