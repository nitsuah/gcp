"""Lookups for files and folders that already exist in the destination."""

from gcp.copier.constants import MIME_FOLDER


def _dest_has_file(svc, dest_folder_id, filename):
    """Return True if a non-trashed file with filename exists in dest_folder_id."""
    safe_name = filename.replace("'", "\\'")
    query = (
        f"'{dest_folder_id}' in parents and name = '{safe_name}' "
        f"and mimeType != '{MIME_FOLDER}' and trashed = false"
    )
    results = svc.files().list(q=query, fields="files(id)", pageSize=1).execute()
    return bool(results.get("files"))


def _dest_has_folder(svc, dest_folder_id, folder_name):
    """Return the ID of an existing non-trashed subfolder named folder_name, or None."""
    safe_name = folder_name.replace("'", "\\'")
    query = (
        f"'{dest_folder_id}' in parents and name = '{safe_name}' "
        f"and mimeType = '{MIME_FOLDER}' and trashed = false"
    )
    results = svc.files().list(q=query, fields="files(id)", pageSize=1).execute()
    files = results.get("files", [])
    return files[0]["id"] if files else None
