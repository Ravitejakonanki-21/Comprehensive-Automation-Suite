"""
tests/test_file_organizer.py — Unit tests for FileOrganizer
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from file_organizer.organizer import (
    FileOrganizer, CATEGORY_MAP, _resolve_duplicate
)


@pytest.fixture
def tmp_dirs(tmp_path):
    watch  = tmp_path / "watch"
    output = tmp_path / "output"
    watch.mkdir()
    output.mkdir()
    return watch, output


class TestCategorization:
    def test_image_ext(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("photo.JPG")) == "Images"

    def test_pdf_is_document(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("report.pdf")) == "Documents"

    def test_zip_is_archive(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("archive.zip")) == "Archives"

    def test_python_is_code(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("script.py")) == "Code"

    def test_unknown_ext_is_others(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("file.xyz123")) == "Others"

    def test_case_insensitive(self):
        org = FileOrganizer(watch_folder="/tmp", output_folder="/tmp")
        assert org._categorize(Path("IMG.PNG")) == "Images"


class TestResolveDuplicate:
    def test_no_conflict(self, tmp_path):
        target = tmp_path / "file.txt"
        result = _resolve_duplicate(target)
        assert result == target

    def test_one_conflict(self, tmp_path):
        target = tmp_path / "file.txt"
        target.touch()
        result = _resolve_duplicate(target)
        assert result.name == "file_(1).txt"

    def test_two_conflicts(self, tmp_path):
        target = tmp_path / "file.txt"
        target.touch()
        (tmp_path / "file_(1).txt").touch()
        result = _resolve_duplicate(target)
        assert result.name == "file_(2).txt"


class TestOrganizeExisting:
    def test_move_action(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / "photo.jpg").write_text("data")
        (watch / "notes.txt").write_text("data")

        org = FileOrganizer(watch_folder=watch, output_folder=output, action="move")
        count = org.organize_existing()

        assert count == 2
        assert (output / "Images" / "photo.jpg").exists()
        assert (output / "Documents" / "notes.txt").exists()
        assert not (watch / "photo.jpg").exists()

    def test_copy_action(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / "photo.jpg").write_text("data")

        org = FileOrganizer(watch_folder=watch, output_folder=output, action="copy")
        org.organize_existing()

        assert (output / "Images" / "photo.jpg").exists()
        assert (watch / "photo.jpg").exists()   # original should remain

    def test_log_only_action(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / "photo.jpg").write_text("data")

        org = FileOrganizer(watch_folder=watch, output_folder=output, action="log_only")
        org.organize_existing()

        assert not (output / "Images" / "photo.jpg").exists()
        assert (watch / "photo.jpg").exists()

    def test_stats_updated(self, tmp_dirs):
        watch, output = tmp_dirs
        for name in ["a.jpg", "b.pdf", "c.zip"]:
            (watch / name).write_text("x")

        org = FileOrganizer(watch_folder=watch, output_folder=output, action="move")
        org.organize_existing()

        stats = org.get_stats()
        assert stats["moved"] == 3
        assert stats["errors"] == 0

    def test_hidden_files_ignored(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / ".DS_Store").write_text("x")
        (watch / ".hidden.txt").write_text("x")

        org = FileOrganizer(watch_folder=watch, output_folder=output, action="move")
        count = org.organize_existing()
        assert count == 0


class TestExport:
    def test_csv_export(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / "img.png").write_text("x")
        org = FileOrganizer(watch_folder=watch, output_folder=output, action="move")
        org.organize_existing()
        csv_path = org.export_csv(output / "report.csv")
        assert csv_path.exists()
        content = csv_path.read_text()
        assert "timestamp" in content
        assert "img.png" in content

    def test_json_export(self, tmp_dirs):
        watch, output = tmp_dirs
        (watch / "doc.pdf").write_text("x")
        org = FileOrganizer(watch_folder=watch, output_folder=output, action="move")
        org.organize_existing()
        import json
        json_path = org.export_json(output / "report.json")
        data = json.loads(json_path.read_text())
        assert "stats" in data
        assert "activity" in data
        assert len(data["activity"]) == 1
