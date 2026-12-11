"""
A script using the Google Drive API to create reports and copy contents between folders.

This module is the CLI entry point and the public face of the copier: it holds
authentication, the recursive copy and main(), and re-exports the rest from the
gcp.copier modules.
"""

import argparse  # noqa: F401  # pylint: disable=unused-import
import csv
import datetime
import logging
import os
import sys
import time  # noqa: F401  # pylint: disable=unused-import
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd  # noqa: F401  # pylint: disable=unused-import
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError  # pylint: disable=ungrouped-imports

from gcp.retry import call_with_rate_limit_retry, retry_log_and_sleep  # noqa: F401  # pylint: disable=unused-import
from gcp.mime_filters import MIME_ALIASES, _file_passes_filter, _mime_matches, _resolve_mime_aliases  # noqa: F401  # pylint: disable=unused-import
from gcp.duplicate_report import DUPLICATE_REPORT_PATH, _csv_safe, write_duplicate_report  # noqa: F401  # pylint: disable=unused-import
from gcp.copier.cli_args import build_parser
from gcp.copier.constants import (  # noqa: F401  # pylint: disable=unused-import
    CLIENT_ID_ENV_VAR,
    DEFAULT_MAX_BACKOFF,
    DEFAULT_PROGRESS_LOG_EVERY,
    DEFAULT_WORKERS,
    DESTINATION_FOLDER_ID_ENV_VAR,
    LOG_FILE_FORMAT,
    MIME_FOLDER,
    MISSING_ENVAR_TXT,
    NON_MIRRORABLE_ROLES,
    OUTPUTS_DIRECTORY,
    SCOPES,
    SOURCE_FOLDER_ID_ENV_VAR,
)
from gcp.copier.counting import add_child_folders, count_child_objects, count_files_and_folders  # noqa: F401  # pylint: disable=unused-import
from gcp.copier.destination import _dest_has_file, _dest_has_folder
from gcp.copier.duplicates import _list_files_recursive, find_duplicate_files  # noqa: F401  # pylint: disable=unused-import
from gcp.copier.file_copy import _copy_file_with_backoff, handle_copy_error
from gcp.copier.permissions import _copy_permissions
from gcp.copier.progress import _create_progress_tracker, _log_progress_if_needed, _log_progress_summary
from gcp.copier.validation import compare_csv_files

# Under `python -m gcp.copy_folder` this file runs as __main__. Register it under
# its real name too, so gcp.copier reads this copy (and its `service`), not a second one.
if __name__ == "__main__":
    sys.modules.setdefault("gcp.copy_folder", sys.modules[__name__])

# RCA: logging.basicConfig(filename=...) was previously called at module level, which
# attempted to open ./outputs/<log>.log immediately on import.  When the outputs/
# directory did not exist (e.g. in a fresh CI checkout or test run from a different
# working directory) Python raised FileNotFoundError and the entire module failed to
# import, breaking every test that tried to 'from gcp.copy_folder import ...'.
# Fix: use a stream-based logger at module scope; configure the file handler inside
# main() only after ensuring the outputs directory exists.
logging.basicConfig(level=logging.INFO, format=LOG_FILE_FORMAT)

# Module-level variables will be initialized in main()
# This prevents execution on import
service = None  # pylint: disable=invalid-name


# Create a flow to handle the OAuth2 authentication
def authenticate_and_authorize(client_id_file, api_scopes):
    """
    Handles OAuth2 authentication and authorization.

    Args:
        client_id_file (str): The path to the client ID JSON file.
        api_scopes (list): The list of API scopes.

    Returns:
        credentials (google.oauth2.credentials.Credentials): The authorized credentials.
    """
    flow = InstalledAppFlow.from_client_secrets_file(client_id_file, api_scopes)
    auth_credentials = flow.run_local_server()

    if auth_credentials and auth_credentials.valid:
        return auth_credentials
    return None


def create_drive_service(valid_credentials):
    """
    Creates a Google Drive API service object.

    Args:
        valid_credentials (google.oauth2.credentials.Credentials): The authorized credentials.

    Returns:
        service (googleapiclient.discovery.Resource): The Drive API service object.
    """
    return build("drive", "v3", credentials=valid_credentials)


# MAGIC Constants - to improve readability & linting
# Disable pylint for no-member at the function level
# pylint: disable=no-member


# Define a function to copy child objects recursively
def copy_child_objects(
    src_folder_id: str,
    dest_folder_id: str,
    drive_service=None,
    *,
    max_retries: int = 1,
    max_backoff: float = DEFAULT_MAX_BACKOFF,
    workers: int = DEFAULT_WORKERS,
    include_mime: list | None = None,
    exclude_mime: list | None = None,
    skip_existing: bool = False,
    mirror_permissions: bool = False,
    progress_tracker: dict | None = None,
    progress_log_every: int = DEFAULT_PROGRESS_LOG_EVERY,
) -> None:
    """
    Copies all child objects (files and folders) from source folder to a destination folder.

    Args:
        src_folder_id (str): The id for the source folder.
        dest_folder_id (str): The id for the destination folder.
        drive_service: The Google Drive service object (optional, uses global if not provided).
        max_retries (int): Maximum retry attempts per file (with exponential backoff).
        max_backoff (float): Maximum backoff delay in seconds between retries.
        workers (int): Number of parallel copy workers (1 = sequential).
        include_mime (list): If set, only copy files whose MIME type matches a pattern.
        exclude_mime (list): If set, skip files whose MIME type matches a pattern.
        skip_existing (bool): If True, skip files/folders already present in destination.
        mirror_permissions (bool): If True, copy sharing/ACL permissions from each source
            file/folder onto its newly created destination counterpart (applies only to
            objects copied/created during this run, not ones reused via skip_existing).
    """
    svc = drive_service or service
    root_call = progress_tracker is None
    tracker = progress_tracker or _create_progress_tracker(progress_log_every)
    inc = include_mime or []
    exc = exclude_mime or []

    # List all items in the source folder (files + subfolders handled separately below)
    query = f"'{src_folder_id}' in parents"
    results = svc.files().list(q=query).execute()
    all_items = results.get("files", [])

    # Partition into files-to-copy and skipped
    files_to_copy = []
    for item in all_items:
        mime = item.get("mimeType", "")
        if mime == MIME_FOLDER:
            continue  # folders are handled in the second pass
        if skip_existing and _dest_has_file(svc, dest_folder_id, item["name"]):
            logging.debug("Skipping existing file: %s", item["name"])
            tracker["skipped_files"] += 1
            tracker["processed_since_log"] += 1
            _log_progress_if_needed(tracker)
            continue
        if _file_passes_filter(mime, inc, exc):
            files_to_copy.append(item)
        else:
            tracker["skipped_files"] += 1
            tracker["processed_since_log"] += 1
            _log_progress_if_needed(tracker)

    def _copy_one(file):
        success = _copy_file_with_backoff(
            svc, file, dest_folder_id, max_retries, max_backoff, mirror_permissions
        )
        return file, success

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(_copy_one, f): f for f in files_to_copy}
            for future in as_completed(futures):
                file, success = future.result()
                if success:
                    tracker["copied_files"] += 1
                else:
                    tracker["failed_files"] += 1
                    handle_copy_error(
                        file["name"], RuntimeError("Max retries exceeded"), svc
                    )
                tracker["processed_since_log"] += 1
                _log_progress_if_needed(tracker)
    else:
        for file in files_to_copy:
            success = _copy_file_with_backoff(
                svc, file, dest_folder_id, max_retries, max_backoff, mirror_permissions
            )
            if success:
                tracker["copied_files"] += 1
            else:
                tracker["failed_files"] += 1
                handle_copy_error(
                    file["name"], RuntimeError("Max retries exceeded"), svc
                )
            tracker["processed_since_log"] += 1
            _log_progress_if_needed(tracker)

    # List folders in the source folder and recurse
    query = f"'{src_folder_id}' in parents and mimeType = '{MIME_FOLDER}'"
    results = svc.files().list(q=query).execute()
    folders = results.get("files", [])

    for folder in folders:
        existing_folder_id = _dest_has_folder(svc, dest_folder_id, folder["name"]) if skip_existing else None
        if existing_folder_id:
            logging.debug("Reusing existing folder: %s", folder["name"])
            child_dest_id = existing_folder_id
        else:
            new_folder_metadata = {
                "name": folder["name"],
                "parents": [dest_folder_id],
                "mimeType": MIME_FOLDER,
            }
            new_folder = svc.files().create(body=new_folder_metadata, fields="id").execute()
            child_dest_id = new_folder["id"]
            tracker["created_folders"] += 1
            if mirror_permissions:
                _copy_permissions(
                    svc, folder["id"], child_dest_id, max_retries=max_retries, max_backoff=max_backoff
                )
        tracker["processed_since_log"] += 1
        _log_progress_if_needed(tracker)
        copy_child_objects(
            folder["id"],
            child_dest_id,
            svc,
            max_retries=max_retries,
            max_backoff=max_backoff,
            workers=workers,
            include_mime=include_mime,
            exclude_mime=exclude_mime,
            skip_existing=skip_existing,
            mirror_permissions=mirror_permissions,
            progress_tracker=tracker,
            progress_log_every=progress_log_every,
        )

    if root_call:
        _log_progress_if_needed(tracker, force=True)
        _log_progress_summary(tracker)


# Enable pylint for no-member again
# pylint: enable=no-member


def main(argv=None):
    """Main entry point for CLI."""
    global service  # pylint: disable=global-statement

    args, _ = build_parser().parse_known_args(argv)

    if args.help_env:
        print("Required environment variables:")
        print(f"- {CLIENT_ID_ENV_VAR}")
        print(f"- {SOURCE_FOLDER_ID_ENV_VAR}")
        print(f"- {DESTINATION_FOLDER_ID_ENV_VAR}")
        return

    include_mime = (
        _resolve_mime_aliases(
            [t.strip() for t in args.include_mime.split(",") if t.strip()]
        )
        if args.include_mime
        else []
    )
    exclude_mime = (
        _resolve_mime_aliases(
            [t.strip() for t in args.exclude_mime.split(",") if t.strip()]
        )
        if args.exclude_mime
        else []
    )

    if not args.dry_run:
        # Ensure the outputs directory exists and attach the file log handler.
        # This is done here (not at module level) to avoid FileNotFoundError on import
        # when the directory does not yet exist (the original RCA for CI failures).
        os.makedirs(OUTPUTS_DIRECTORY, exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M")
        log_file_path = os.path.join(OUTPUTS_DIRECTORY, f"gcp-{timestamp}.log")
        file_handler = logging.FileHandler(log_file_path)
        file_handler.setFormatter(logging.Formatter(LOG_FILE_FORMAT))
        logging.getLogger().addHandler(file_handler)

    print("Google Drive Report & Copy Tool")
    print("Running copy_folder script...")

    # Read environment variables
    client_id_file = os.environ.get(CLIENT_ID_ENV_VAR)
    source_folder_id = os.environ.get(SOURCE_FOLDER_ID_ENV_VAR)
    destination_folder_id = os.environ.get(DESTINATION_FOLDER_ID_ENV_VAR)

    # Check if the environment variables are set
    if not client_id_file:
        raise ValueError(
            f"{MISSING_ENVAR_TXT} Google Drive API Client ID JSON: {CLIENT_ID_ENV_VAR}"
        )
    if not source_folder_id:
        raise ValueError(
            f"{MISSING_ENVAR_TXT} Source folder ID: {SOURCE_FOLDER_ID_ENV_VAR}"
        )
    if not destination_folder_id:
        raise ValueError(
            f"{MISSING_ENVAR_TXT} Destination folder ID: {DESTINATION_FOLDER_ID_ENV_VAR}"
        )

    # Authenticate and authorize the user
    authed_credentials = authenticate_and_authorize(client_id_file, SCOPES)

    # Check if credentials are valid
    if authed_credentials:
        service = create_drive_service(authed_credentials)
    else:
        logging.error("Authorization failed.")
        raise RuntimeError("Failed to authenticate with Google Drive API")

    # Get folder names
    # pylint: disable=no-member
    source_folder_name = (
        service.files().get(fileId=source_folder_id, fields="name").execute()
    )
    destination_folder_name = (
        service.files().get(fileId=destination_folder_id, fields="name").execute()
    )
    # pylint: enable=no-member

    if args.duplicate_report:
        print(
            f"Scanning for duplicate files between '{source_folder_name['name']}'"
            f" and '{destination_folder_name['name']}'..."
        )
        try:
            duplicates = find_duplicate_files(source_folder_id, destination_folder_id, service)
        except HttpError as err:
            logging.exception("Duplicate scan failed: %s", err)
            print(f"ERROR: duplicate scan failed: {err}")
            sys.exit(1)
        report_path = write_duplicate_report(duplicates)
        print(
            f"Duplicate report written to {report_path}"
            f" ({len(duplicates)} matching file(s) found)."
        )
        logging.info(
            "DUPLICATE REPORT: %d matching file(s) written to %s",
            len(duplicates),
            report_path,
        )
        return

    total_num_files, total_num_folders = count_child_objects(
        source_folder_id, service, include_mime=include_mime, exclude_mime=exclude_mime
    )

    if args.dry_run:
        filter_note = ""
        if include_mime:
            filter_note += f" [include: {', '.join(include_mime)}]"
        if exclude_mime:
            filter_note += f" [exclude: {', '.join(exclude_mime)}]"
        print(
            "DRY RUN: no files will be copied and no output artifacts will be written."
        )
        print(
            f"Source '{source_folder_name['name']}'"
            f" -> Destination '{destination_folder_name['name']}'"
        )
        print(
            f"Planned object scan: files={total_num_files},"
            f" folders={total_num_folders}{filter_note}"
        )
        if args.workers > 1:
            print(f"Parallel copy enabled: {args.workers} workers")
        if args.mirror_permissions:
            print("Permission mirroring enabled: ACL/sharing settings will be copied")
        logging.info(
            "DRY RUN: source=%s destination=%s files=%d folders=%d",
            source_folder_name["name"],
            destination_folder_name["name"],
            total_num_files,
            total_num_folders,
        )
        return

    logging.info("STARTING ASSESSMENTS...")
    if include_mime:
        logging.info("MIME include filter: %s", include_mime)
    if exclude_mime:
        logging.info("MIME exclude filter: %s", exclude_mime)
    if args.workers > 1:
        logging.info("Parallel copy: %d workers", args.workers)
    if args.skip_existing:
        logging.info("Skip-existing mode: files/folders already in destination will be skipped")
    if args.mirror_permissions:
        logging.info("Mirror-permissions mode: source ACL/sharing settings will be copied to destination")

    # ASSESSMENT 1 - Write the results to a CSV file
    csv_file = "./outputs/assessment-1.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["Folder Name", "Number of Files", "Number of Folders"])
        writer.writerow(
            [source_folder_name["name"], total_num_files, total_num_folders]
        )

    # ASSESSMENT 2 - Write the results to a CSV file
    csv_file = "./outputs/assessment-2.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["Folder Name", "Number of Files", "Number of Child Folders"])
        # Write the Total at the top of the CSV
        total_num_files, total_num_folders = count_child_objects(
            source_folder_id, service, include_mime=include_mime, exclude_mime=exclude_mime
        )
        writer.writerow(["TOTAL", total_num_files, total_num_folders])
        add_child_folders(source_folder_id, writer, service)

    # Copy all child objects (including nested folders and files) to the new top-level folder
    logging.info("STARTING COPY TO %s...", destination_folder_name["name"])
    copy_child_objects(
        source_folder_id,
        destination_folder_id,
        service,
        max_retries=args.max_retries,
        max_backoff=args.max_backoff,
        workers=args.workers,
        include_mime=include_mime,
        exclude_mime=exclude_mime,
        skip_existing=args.skip_existing,
        mirror_permissions=args.mirror_permissions,
    )
    logging.info("COPY COMPLETED!")

    # ASSESSMENT 3 - Write the results to a CSV file
    csv_file = "./outputs/assessment-3.csv"
    with open(csv_file, "w", newline="", encoding="utf-8") as output_file:
        writer = csv.writer(output_file)
        writer.writerow(["Folder Name", "Number of Files", "Number of Child Folders"])
        # Write the Total at the top of the CSV
        total_num_files, total_num_folders = count_child_objects(
            destination_folder_id, service
        )
        writer.writerow(["TOTAL", total_num_files, total_num_folders])
        add_child_folders(destination_folder_id, writer, service)

    logging.info("ASSESSMENTS COMPLETED!")

    logging.info("STARTING VALIDATION...")
    # Load source and destination file count CSV reports
    output_2 = "./outputs/assessment-2.csv"
    output_3 = "./outputs/assessment-3.csv"

    compare_csv_files(output_2, output_3)

    # FINISH SCRIPT
    logging.info(
        "COPIED: %s to %s", source_folder_name["name"], destination_folder_name["name"]
    )
    print("SCRIPT COMPLETED!")


if __name__ == "__main__":
    main()
