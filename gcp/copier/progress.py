"""Progress counters and periodic progress logging for a copy run."""

import logging
import time


def _create_progress_tracker(progress_log_every):
    return {
        "start_time": time.monotonic(),
        "copied_files": 0,
        "created_folders": 0,
        "failed_files": 0,
        "skipped_files": 0,
        "processed_since_log": 0,
        "progress_log_every": max(1, int(progress_log_every)),
    }


def _log_progress_if_needed(progress_tracker, force=False):
    if (
        not force
        and progress_tracker["processed_since_log"]
        < progress_tracker["progress_log_every"]
    ):
        return

    elapsed = time.monotonic() - progress_tracker["start_time"]
    logging.info(
        "COPY PROGRESS: files=%d folders=%d failed=%d skipped=%d elapsed=%.2fs",
        progress_tracker["copied_files"],
        progress_tracker["created_folders"],
        progress_tracker["failed_files"],
        progress_tracker["skipped_files"],
        elapsed,
    )
    progress_tracker["processed_since_log"] = 0


def _log_progress_summary(progress_tracker):
    elapsed = time.monotonic() - progress_tracker["start_time"]
    logging.info(
        "COPY PROGRESS SUMMARY: files=%d folders=%d failed=%d skipped=%d total_elapsed=%.2fs",
        progress_tracker["copied_files"],
        progress_tracker["created_folders"],
        progress_tracker["failed_files"],
        progress_tracker["skipped_files"],
        elapsed,
    )
