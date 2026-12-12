"""Copying a single file, and reporting a copy that failed."""

# Names are read through `facade` so that patching gcp.copy_folder keeps working.
# pylint: disable=protected-access,no-member

import logging

from googleapiclient.errors import HttpError

from gcp.copier._facade import facade


def _copy_file_with_backoff(
    svc,
    file: dict,
    dest_folder_id: str,
    max_retries: int,
    max_backoff: float,
    mirror_permissions: bool = False,
) -> bool:
    """
    Copy a single file with exponential backoff for transient and rate-limit errors.

    When mirror_permissions is True, sharing/ACL permissions are copied from the
    source file onto the newly created destination file after a successful copy.

    Returns True on success, False if all retries are exhausted.
    """
    file_metadata = {"name": file["name"], "parents": [dest_folder_id]}
    delay = 1.0
    for attempt in range(max_retries):
        try:
            new_file = (
                svc.files()
                .copy(fileId=file["id"], body=file_metadata, fields="id")
                .execute()
            )
            if mirror_permissions:
                facade._copy_permissions(
                    svc, file["id"], new_file["id"], max_retries=max_retries, max_backoff=max_backoff
                )
            return True
        except HttpError as err:
            is_rate_limit = err.resp.status in (429, 503)
            if attempt < max_retries - 1:
                log_level = logging.WARNING if is_rate_limit else logging.ERROR
                delay = facade.retry_log_and_sleep(
                    log_level,
                    f"Error copying {file['name']}",
                    attempt,
                    max_retries,
                    err,
                    delay,
                    max_backoff,
                )
            else:
                logging.error(
                    "Error copying file %s after %d retries: %s",
                    file["name"],
                    max_retries,
                    err,
                )
    return False


# Define a function to handle copy errors
def handle_copy_error(file_or_folder_name, error, drive_service=None):
    """
    Logs the error message and retrieves the parent folder(s) of the file if possible.

    Args:
        file_or_folder_name (str): The name of the file or folder that failed to copy.
        error (Exception): The error that occurred while copying the file or folder.
        drive_service: The Google Drive service object (optional, uses global if not provided).
    """
    svc = drive_service or facade.service
    # If the error is related to copying a file, try to retrieve its parent folder(s)
    if isinstance(error, HttpError) and "fileId" in error.__dict__:
        file_id = error.__dict__["fileId"]
        try:
            # Retrieve the file's metadata to get parent folder(s)
            file_metadata = svc.files().get(fileId=file_id, fields="parents").execute()
            parent_folder_ids = file_metadata.get("parents", [])
            # Construct URLs to the parent folders based on their IDs
            for folder_id in parent_folder_ids:
                folder_url = f"https://drive.google.com/drive/folders/{folder_id}"
                logging.error("Folder URL: %s", folder_url)
        except HttpError as error_msg:
            logging.error("ERROR-PARENT: %s", error_msg)

    # Write the error to the log file
    logging.error("COPY FAILED: %s: %s", file_or_folder_name, error)
