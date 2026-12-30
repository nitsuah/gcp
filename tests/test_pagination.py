"""Regression tests for paginated Drive folder listings."""

from unittest.mock import Mock, call

import pytest

from gcp import copy_folder as cf


@pytest.fixture(name="drive")
def paginated_drive():
    """Return an empty page between the two results of each top-level query."""
    service = Mock()

    def list_page(q, **kwargs):
        token = kwargs.get("pageToken")
        request = Mock()
        if "'src'" not in q:
            request.execute.return_value = {"files": []}
            return request
        if token == "empty":
            request.execute.return_value = {"files": [], "nextPageToken": "last"}
            return request
        assert token in (None, "last")
        suffix = "1" if token is None else "2"
        items = []
        if "mimeType =" not in q:
            items.append({"id": "f" + suffix, "name": "file" + suffix, "mimeType": "text/plain"})
        if "mimeType !=" not in q:
            items.append({"id": "d" + suffix, "name": "dir" + suffix, "mimeType": cf.MIME_FOLDER})
        result = {"files": items}
        if token is None:
            result["nextPageToken"] = "empty"
        request.execute.return_value = result
        return request

    service.files().list.side_effect = list_page
    service.files().create.return_value.execute.return_value = {"id": "new"}
    return service


def test_copy_all_pages(drive):
    """The file and subfolder passes should each start with a fresh cursor."""
    tracker = cf._create_progress_tracker(100)  # pylint: disable=protected-access
    cf.copy_child_objects("src", "dst", drive, progress_tracker=tracker)
    assert [c.kwargs["fileId"] for c in drive.files().copy.call_args_list] == ["f1", "f2"]
    assert [c.kwargs["body"]["name"] for c in drive.files().create.call_args_list] == [
        "dir1", "dir2"
    ]
    assert tracker["copied_files"] == tracker["created_folders"] == 2


def test_count_all_pages(drive):
    """Count both pages of each separate listing."""
    assert cf.count_files_and_folders("src", drive) == (2, 2)


def test_recursive_count_all_pages(drive):
    """Apply MIME filters to later pages without dropping directories."""
    assert cf.count_child_objects("src", drive) == (2, 2)
    assert cf.count_child_objects("src", drive, exclude_mime=["text/plain"]) == (0, 2)


def test_report_keeps_sort_order_across_pages(drive):
    """Keep the same ordering for every page of the CSV report."""
    writer = Mock()
    cf.add_child_folders("src", writer, drive)
    assert writer.writerow.call_args_list == [call(["dir1", 0, 0]), call(["dir2", 0, 0])]
    for request in drive.files().list.call_args_list:
        if "'src'" in request.kwargs["q"]:
            assert request.kwargs["orderBy"] == "name asc"
