"""Paginated Drive folder listings."""

from collections.abc import Iterator


def iter_files(svc, query: str, **options) -> Iterator[dict]:
    """Yield every item, including results after an empty page with a token."""
    while True:
        page = svc.files().list(q=query, **options).execute()
        yield from page.get("files", [])
        token = page.get("nextPageToken")
        if not token:
            return
        options["pageToken"] = token
