"""Paginated Drive folder listings."""

from collections.abc import Iterator


def iter_items(service, query: str, **options) -> Iterator[dict]:
    """Yield matching files and folders, including pages after an empty one."""
    while True:
        page = service.files().list(q=query, **options).execute()
        yield from page.get("files", [])
        token = page.get("nextPageToken")
        if not token:
            return
        options["pageToken"] = token
