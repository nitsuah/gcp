"""
Characterization tests for duplicate report functionality.
Tests exact behavior from gcp.copy_folder.py (will move to gcp.duplicate_report.py).
"""
import csv
import os
import inspect

import pytest

# These imports work before the move (from gcp.copy_folder)
from gcp.copy_folder import DUPLICATE_REPORT_PATH, write_duplicate_report
# After the move, they come from gcp.duplicate_report
from gcp.duplicate_report import _csv_safe


class TestCsvSafe:
    """Test _csv_safe function for CSV formula injection prevention."""

    @pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
    def test_formula_prefixes_are_escaped(self, prefix):
        """Test that a value starting with a formula-trigger character gets a leading apostrophe."""
        value = f"{prefix}cmd|' /C calc'!A1"
        assert _csv_safe(value) == f"'{value}"

    def test_ordinary_value_is_unchanged(self):
        """Test that a normal filename passes through untouched."""
        assert _csv_safe("report.pdf") == "report.pdf"

    def test_empty_value_is_unchanged(self):
        """Test that an empty string doesn't raise (no [0] index error)."""
        assert _csv_safe("") == ""

    def test_value_without_formula_prefix_unchanged(self):
        """Test that values not starting with formula prefix are unchanged."""
        assert _csv_safe("normal.txt") == "normal.txt"
        assert _csv_safe("123file.txt") == "123file.txt"
        assert _csv_safe("_file.txt") == "_file.txt"


class TestWriteDuplicateReport:
    """Test write_duplicate_report function."""

    def test_writes_header_and_rows(self, tmp_path):
        """Test that the CSV file has the expected header and row content."""
        duplicates = [
            {"name": "a.pdf", "size": "1000", "source_path": "a.pdf", "destination_path": "a.pdf"},
        ]
        out_path = str(tmp_path / "duplicate-report.csv")
        result_path = write_duplicate_report(duplicates, out_path)
        assert result_path == out_path

        with open(out_path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert rows[0] == ["File Name", "Size (bytes)", "Source Path", "Destination Path"]
        assert rows[1] == ["a.pdf", "1000", "a.pdf", "a.pdf"]

    def test_empty_duplicates_writes_header_only(self, tmp_path):
        """Test that an empty duplicate list still writes a valid header-only CSV."""
        out_path = str(tmp_path / "duplicate-report.csv")
        write_duplicate_report([], out_path)
        with open(out_path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert len(rows) == 1
        assert rows[0] == ["File Name", "Size (bytes)", "Source Path", "Destination Path"]

    def test_creates_missing_output_directory(self, tmp_path):
        """Test that write_duplicate_report creates the parent directory if missing."""
        out_path = str(tmp_path / "nested" / "dir" / "duplicate-report.csv")
        write_duplicate_report([], out_path)
        assert os.path.isfile(out_path)

    def test_sanitizes_name_source_and_destination_paths(self, tmp_path):
        """Test that name, source_path, and destination_path are CSV-sanitized."""
        duplicates = [
            {
                "name": "=cmd|' /C calc'!A1",
                "size": "1000",
                "source_path": "+formula",
                "destination_path": "-formula",
            },
        ]
        out_path = str(tmp_path / "duplicate-report.csv")
        write_duplicate_report(duplicates, out_path)

        with open(out_path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        # All three string fields should be prefixed with apostrophe
        assert rows[1] == ["'=cmd|' /C calc'!A1", "1000", "'+formula", "'-formula"]

    def test_defaults_to_duplicate_report_path(self):
        """Test that write_duplicate_report defaults to DUPLICATE_REPORT_PATH when no path given."""
        # Call without explicit path - it will write to the module's DUPLICATE_REPORT_PATH
        # which is ./outputs/duplicate-report.csv relative to cwd
        # We'll just verify the function signature has the right default
        sig = inspect.signature(write_duplicate_report)
        assert sig.parameters["csv_path"].default == DUPLICATE_REPORT_PATH
