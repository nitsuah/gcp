"""MIME type filter helpers for Google Drive copy operations."""

from typing import Iterable

# Convenience aliases for --include-mime / --exclude-mime CLI args
MIME_ALIASES: dict[str, str] = {
    "docs": "application/vnd.google-apps.document",
    "sheets": "application/vnd.google-apps.spreadsheet",
    "slides": "application/vnd.google-apps.presentation",
    "forms": "application/vnd.google-apps.form",
    "drawings": "application/vnd.google-apps.drawing",
    "pdf": "application/pdf",
    "images": "image/",
    "text": "text/",
    "video": "video/",
    "audio": "audio/",
    "zip": "application/zip",
}


def _resolve_mime_aliases(mime_list: Iterable[str]) -> list[str]:
    """Expand short alias tokens (e.g. 'docs', 'pdf') to full MIME type strings."""
    return [MIME_ALIASES.get(token.lower(), token) for token in mime_list]


def _mime_matches(mime_type: str, patterns: Iterable[str]) -> bool:
    """Return True if mime_type matches any pattern (prefix match for patterns ending with /)."""
    for pattern in patterns:
        if pattern.endswith("/"):
            if mime_type.startswith(pattern):
                return True
        elif mime_type == pattern:
            return True
    return False


def _file_passes_filter(
    file_mime_type: str, include_mime: Iterable[str] | None = None, exclude_mime: Iterable[str] | None = None
) -> bool:
    """
    Return True if a file should be processed given the MIME filters.
    exclude_mime takes priority; include_mime acts as an allowlist when non-empty.
    """
    if exclude_mime and _mime_matches(file_mime_type, exclude_mime):
        return False
    if include_mime and not _mime_matches(file_mime_type, include_mime):
        return False
    return True
