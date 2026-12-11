"""Counting the files and folders under a Drive folder."""

# Names are read through `facade` so that patching gcp.copy_folder keeps working.
# pylint: disable=protected-access,no-member

from gcp.copier._facade import facade
from gcp.copier.constants import MIME_FOLDER


# Define a function to count files and folders
def count_files_and_folders(folder_id, drive_service=None):
    """
    Counts the number of FILES and FOLDERS in a given folder_id.

    Args:
        folder_id (str): The ID of the folder to count files and folders in.
        drive_service: The Google Drive service object (optional, uses global if not provided).

    Returns:
        num_files (int): The total number of files in the folder.
        num_folders (int): The total number of folders in the folder.
    """
    svc = drive_service or facade.service
    # Count Files
    query = (
        f"'{folder_id}' in parents and mimeType != '{MIME_FOLDER}' "
        f"and trashed = false"
    )
    results = svc.files().list(q=query).execute()
    files = results.get("files", [])
    num_files = len(files)
    # Count Folders
    query = (
        f"'{folder_id}' in parents and mimeType = '{MIME_FOLDER}' "
        f"and trashed = false"
    )
    results = svc.files().list(q=query).execute()
    folders = results.get("files", [])
    num_folders = len(folders)

    return num_files, num_folders


# Define a function to count child objects recursively
def count_child_objects(
    folder_id, drive_service=None, *, include_mime=None, exclude_mime=None
):
    """
    Recursively counts the number of files and folders in a given folder and its subfolders.

    Args:
        folder_id (str): The ID of the folder to count files and folders for.
        drive_service: The Google Drive service object (optional, uses global if not provided).
        include_mime (list): If set, only count files whose MIME type matches a pattern.
        exclude_mime (list): If set, skip files whose MIME type matches a pattern.

    Returns:
        num_files (int): The total number of files in the folder and its subfolders.
        num_folders (int): The total number of folders in the folder and its subfolders.
    """
    svc = drive_service or facade.service
    inc = include_mime or []
    exc = exclude_mime or []
    query = f"'{folder_id}' in parents and trashed = false"
    results = svc.files().list(q=query).execute()
    files_and_folders = results.get("files", [])
    num_files = 0
    num_folders = 0

    for item in files_and_folders:
        if item["mimeType"] == MIME_FOLDER:
            child_num_files, child_num_folders = facade.count_child_objects(
                item["id"], svc, include_mime=include_mime, exclude_mime=exclude_mime
            )
            num_files += child_num_files
            num_folders += child_num_folders + 1
        else:
            if facade._file_passes_filter(item["mimeType"], inc, exc):
                num_files += 1

    return num_files, num_folders


# Define a function to recursively add child records to the CSV
def add_child_folders(folder_id, writer, drive_service=None):
    """
    Recursively adds child folders to the CSV file.

    Args:
        folder_id (str): The ID of the folder to add child folders for.
        writer: The CSV writer object.
        drive_service: The Google Drive service object (optional, uses global if not provided).
    """
    svc = drive_service or facade.service
    query = (
        f"'{folder_id}' in parents and "
        f"mimeType = '{MIME_FOLDER}' and "
        f"trashed = false"
    )
    results = svc.files().list(q=query, orderBy="name asc").execute()
    folders = results.get("files", [])
    for folder in folders:
        folder_id = folder["id"]
        num_files, num_folders = facade.count_child_objects(folder_id, svc)
        writer.writerow([folder["name"], num_files, num_folders])
