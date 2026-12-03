"""
Tests for gcp.duplicate_report. The report's basic output is covered in test_roadmap_2026.py and the escaping rules in
test_pr59_review_fixes.py, both through gcp.copy_folder; these cover the move itself and the escaping inside a written report.
"""
import csv
import inspect

from gcp import copy_folder, duplicate_report


def test_copy_folder_still_exports_the_moved_names():
    """Callers and patches that go through gcp.copy_folder get the same objects."""
    for name in ("DUPLICATE_REPORT_PATH", "_csv_safe", "write_duplicate_report"):
        assert getattr(copy_folder, name) is getattr(duplicate_report, name)


def test_report_path_default():
    """With no path given, the report goes to DUPLICATE_REPORT_PATH."""
    default = inspect.signature(duplicate_report.write_duplicate_report).parameters["csv_path"].default
    assert default == "./outputs/duplicate-report.csv"


def test_names_and_paths_are_escaped_in_the_written_report(tmp_path):
    """A Drive name that a spreadsheet would run as a formula is neutralised in every text column."""
    row = {"name": "=cmd|' /C calc'!A1", "size": "1000", "source_path": "+formula", "destination_path": "-formula"}
    report = str(tmp_path / "report.csv")
    duplicate_report.write_duplicate_report([row], report)
    with open(report, newline="", encoding="utf-8") as handle:
        written = list(csv.reader(handle))[1]
    assert written == ["'=cmd|' /C calc'!A1", "1000", "'+formula", "'-formula"]
