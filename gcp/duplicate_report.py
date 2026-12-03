"""
Duplicate report functionality for CSV-injection-safe duplicate detection reports.
"""
import csv
import os
from typing import Iterable, Mapping

# Default path for the duplicate report CSV
DUPLICATE_REPORT_PATH = "./outputs/duplicate-report.csv"

# Characters that spreadsheet software (Excel, Sheets) interprets as formula triggers.
# Prefixing these with an apostrophe neutralizes the formula (CSV injection, CWE-1236).
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _csv_safe(value: str) -> str:
    """
    Prefix a value with a leading apostrophe if it starts with a character
    spreadsheet software (Excel, Sheets) interprets as a formula trigger, so
    a Drive file/folder name a source-folder collaborator controls can't
    execute as a formula when the report is opened (CSV injection, CWE-1236).
    """
    if value and value[0] in _CSV_FORMULA_PREFIXES:
        return f"'{value}"
    return value


def write_duplicate_report(duplicates: Iterable[Mapping[str, str]], csv_path: str = DUPLICATE_REPORT_PATH) -> str:
    """
    Write a duplicate-detection report to csv_path.

    Args:
        duplicates (list): Rows from find_duplicate_files().
        csv_path (str): Destination CSV file path.

    Returns:
        str: The csv_path that was written.
    """
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["File Name", "Size (bytes)", "Source Path", "Destination Path"])
        for dup in duplicates:
            writer.writerow(
                [
                    _csv_safe(dup["name"]),
                    dup["size"],
                    _csv_safe(dup["source_path"]),
                    _csv_safe(dup["destination_path"]),
                ]
            )
    return csv_path
