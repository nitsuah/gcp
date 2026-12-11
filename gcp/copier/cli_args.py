"""Command-line arguments of the drive-copy CLI."""

import argparse

from gcp.copier.constants import DEFAULT_MAX_BACKOFF, DEFAULT_WORKERS
from gcp.duplicate_report import DUPLICATE_REPORT_PATH


def build_parser() -> argparse.ArgumentParser:
    """Build the drive-copy argument parser."""
    parser = argparse.ArgumentParser(
        prog="drive-copy",
        description="Google Drive report and copy utility",
    )
    parser.add_argument(
        "--help-env",
        action="store_true",
        help="Show required environment variables and exit",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview source counts and planned copy target without writing outputs or copying files",
    )
    parser.add_argument(
        "--include-mime",
        metavar="MIME",
        help=(
            "Comma-separated MIME type patterns to include "
            "(aliases: docs, sheets, slides, forms, drawings, pdf, images, text, video, audio, zip). "
            "Prefix patterns ending in '/' match all subtypes (e.g. 'image/')."
        ),
    )
    parser.add_argument(
        "--exclude-mime",
        metavar="MIME",
        help="Comma-separated MIME type patterns to exclude (same aliases as --include-mime).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        metavar="N",
        help=f"Number of parallel copy workers (default: {DEFAULT_WORKERS}; 1 = sequential).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=1,
        metavar="N",
        help="Maximum retry attempts per file copy with exponential backoff (default: 1).",
    )
    parser.add_argument(
        "--max-backoff",
        type=float,
        default=DEFAULT_MAX_BACKOFF,
        metavar="SECONDS",
        help=f"Maximum exponential backoff delay in seconds (default: {DEFAULT_MAX_BACKOFF}).",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help=(
            "Skip files and folders that already exist in the destination "
            "(enables safe re-runs after partial failures)."
        ),
    )
    parser.add_argument(
        "--mirror-permissions",
        action="store_true",
        help=(
            "Copy sharing/ACL permissions from each source file and folder onto its "
            "destination counterpart as it is copied/created (ownership is never "
            "transferred). Requires the drive scope's write access to permissions."
        ),
    )
    parser.add_argument(
        "--duplicate-report",
        action="store_true",
        help=(
            "Scan the source and destination folders for files with identical name "
            f"and size, write {DUPLICATE_REPORT_PATH}, then exit without copying. "
            "Can be run before a copy (to spot pre-existing overlap) or after one "
            "(to spot redundant copies)."
        ),
    )
    return parser
