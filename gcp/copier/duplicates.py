"""Finding files that exist, with the same name and size, in two folder trees."""

# Names are read through `facade` so that patching gcp.copy_folder keeps working.
# pylint: disable=protected-access,no-member

from gcp.copier._facade import facade
from gcp.copier.constants import MIME_FOLDER


def _list_files_recursive(folder_id: str, drive_service=None, path_prefix: str = "") -> list:
    """
    Recursively list every non-folder file under folder_id.

    Returns a list of dicts: {"name", "size", "mimeType", "path"}. "size" is the
    string byte-size Drive reports for binary files/uploads; Google-native files
    (Docs, Sheets, Slides, Forms, Drawings) have no size and are reported as None
    since they have no meaningful byte size to compare for duplicate detection.
    """
    svc = drive_service or facade.service
    query = f"'{folder_id}' in parents and trashed = false"
    items = []
    page_token = None
    while True:
        results = (
            svc.files()
            .list(
                q=query,
                fields="nextPageToken,files(id,name,mimeType,size)",
                pageToken=page_token,
            )
            .execute()
        )
        items.extend(results.get("files", []))
        page_token = results.get("nextPageToken")
        if not page_token:
            break

    files = []
    for item in items:
        item_path = f"{path_prefix}{item.get('name', '')}"
        if item.get("mimeType") == MIME_FOLDER:
            files.extend(
                facade._list_files_recursive(item["id"], svc, path_prefix=f"{item_path}/")
            )
        else:
            files.append(
                {
                    "name": item.get("name"),
                    "size": item.get("size"),
                    "mimeType": item.get("mimeType"),
                    "path": item_path,
                }
            )
    return files


def find_duplicate_files(src_folder_id, dest_folder_id, drive_service=None):
    """
    Find files with an identical name and byte size present in both the source
    and destination folder trees.

    Google-native files (Docs, Sheets, Slides, ...) have no byte size and are
    excluded from comparison -- matching on name alone would produce false
    positives for any two documents that happen to share a name.

    Returns a list of dicts sorted by name: {"name", "size", "source_path",
    "destination_path"}. A source file matching multiple destination files
    (or vice versa) produces one row per matching pair.
    """
    svc = drive_service or facade.service
    src_files = facade._list_files_recursive(src_folder_id, svc)
    dest_files = facade._list_files_recursive(dest_folder_id, svc)

    dest_index = {}
    for dest_file in dest_files:
        if not dest_file["size"]:
            continue
        key = (dest_file["name"], dest_file["size"])
        dest_index.setdefault(key, []).append(dest_file)

    duplicates = []
    for src_file in src_files:
        if not src_file["size"]:
            continue
        key = (src_file["name"], src_file["size"])
        for match in dest_index.get(key, []):
            duplicates.append(
                {
                    "name": src_file["name"],
                    "size": src_file["size"],
                    "source_path": src_file["path"],
                    "destination_path": match["path"],
                }
            )

    duplicates.sort(key=lambda d: (d["name"], d["source_path"]))
    return duplicates
