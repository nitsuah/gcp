"""MIME type filtering utilities tests for Google Drive operations."""

import unittest

# Import from the newly created module
from gcp.mime_filters import MIME_ALIASES, _resolve_mime_aliases, _mime_matches, _file_passes_filter  # noqa: F401  # pylint: disable=unused-import
# pylint: disable=protected-access

# Import the original objects from copy_folder to verify identity
import gcp.copy_folder


class TestMIMEFilters(unittest.TestCase):
    """Test MIME type filter helpers."""

    def test_resolve_mime_aliases_same_object(self) -> None:
        """Characterize that the functions are the same objects."""
        self.assertIs(gcp.copy_folder._resolve_mime_aliases, gcp.mime_filters._resolve_mime_aliases)
        self.assertIs(gcp.copy_folder._file_passes_filter, gcp.mime_filters._file_passes_filter)

    def test_mime_matches_same_object(self) -> None:
        """Characterize that the functions are the same objects."""
        self.assertIs(gcp.copy_folder._mime_matches, gcp.mime_filters._mime_matches)

    def test_file_passes_filter_same_object(self) -> None:
        """Characterize that the functions are the same objects."""
        self.assertIs(gcp.copy_folder._file_passes_filter, gcp.mime_filters._file_passes_filter)

    def test_resolve_mime_aliases_characterization(self) -> None:
        """Exact result from unmoved code."""
        result = _resolve_mime_aliases(['docs', 'PDF', 'image/png'])
        expected = ['application/vnd.google-apps.document', 'application/pdf', 'image/png']
        self.assertEqual(result, expected)

    def test_mime_matches_characterization(self) -> None:
        """Test exact match, prefix match, and non-match."""
        # Test exact match
        self.assertTrue(_mime_matches('image/png', ['image/png']))
        # Test prefix match (ending with /)
        self.assertTrue(_mime_matches('image/png', ['image/']))
        # Test non-match
        self.assertFalse(_mime_matches('image/png', ['document/']))

    def test_file_passes_filter_characterization(self) -> None:
        """Test exclude-wins-over-include, include allowlist, and no filters."""
        # Test exclude-wins-over-include
        self.assertFalse(_file_passes_filter('image/png', include_mime=['text/plain'], exclude_mime=['image/']))
        # Test include allowlist
        self.assertTrue(_file_passes_filter('text/plain', include_mime=['text/plain']))
        self.assertFalse(_file_passes_filter('text/plain', include_mime=['application/pdf']))
        # Test no filters (True)
        self.assertTrue(_file_passes_filter('any/mime', include_mime=None, exclude_mime=None))


if __name__ == '__main__':
    unittest.main()
