"""
Characterization tests for gcp.copy_folder, recorded before it was split into
gcp/copier/ (nitsuah/gcp#124).

The expected values in fixtures/copy_folder_golden.json were produced by the
unsplit module. Running with RECORD_GOLDEN=1 rewrites that file; only do that
for an intentional behaviour change.

Everything runs against the in-memory FakeDrive below; no Google API is called.
"""

# pylint: disable=redefined-outer-name,protected-access
import inspect
import json
import logging
import os
import re
from unittest.mock import MagicMock, Mock, patch

import pytest
from googleapiclient.errors import HttpError

import gcp.copy_folder as cf

GOLDEN_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "copy_folder_golden.json")
FOLDER = "application/vnd.google-apps.folder"
DOC = "application/vnd.google-apps.document"


def check_golden(key, actual):
    """Compare actual with the recorded value for key (or record it)."""
    actual = json.loads(json.dumps(actual))
    data = {}
    if os.path.exists(GOLDEN_PATH):
        with open(GOLDEN_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    if os.environ.get("RECORD_GOLDEN"):
        data[key] = actual
        os.makedirs(os.path.dirname(GOLDEN_PATH), exist_ok=True)
        with open(GOLDEN_PATH, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=1, sort_keys=True)
            handle.write("\n")
    assert actual == data[key]


def http_error(status):
    """Build an HttpError with a fixed reason and body."""
    return HttpError(resp=Mock(status=status, reason="fake"), content=b"boom")


class _Request:
    def __init__(self, func):
        self._func = func

    def execute(self):
        """Run the deferred fake call."""
        return self._func()


class FakeDrive:
    """In-memory stand-in for the parts of the Drive v3 service the CLI uses."""

    def __init__(self):
        self.items = {}
        self.acl = {}
        self.calls = []
        self.next_id = 0
        self.fail_copy = set()
        self.fail_permission_roles = set()
        self.add("src", "Source", FOLDER, None)
        self.add("dst", "Destination", FOLDER, None)
        self.add("f1", "report.pdf", "application/pdf", "src", size="100")
        self.add("f2", "photo.jpg", "image/jpeg", "src", size="200")
        self.add("f3", "notes", DOC, "src")
        self.add("f4", "=bad.txt", "text/plain", "src", size="5")
        self.add("d1", "Bravo", FOLDER, "src")
        self.add("d2", "Alpha's", FOLDER, "src")
        self.add("f5", "deep.txt", "text/plain", "d1", size="7")
        self.add("d3", "Inner", FOLDER, "d1")
        self.add("f6", "inner.pdf", "application/pdf", "d3", size="9")
        # Already present in the destination (for --skip-existing / duplicates).
        self.add("x1", "report.pdf", "application/pdf", "dst", size="100")
        self.add("x2", "Bravo", FOLDER, "dst")
        self.acl["f1"] = [
            {"role": "owner", "type": "user", "emailAddress": "o@example.com"},
            {"role": "writer", "type": "user", "emailAddress": "w@example.com",
             "expirationTime": "2999-01-01T00:00:00Z"},
            {"role": "reader", "type": "group", "emailAddress": "g@example.com",
             "expirationTime": "2000-01-01T00:00:00Z"},
            {"role": "reader", "type": "domain", "domain": "example.com"},
            {"role": "commenter", "type": "anyone", "allowFileDiscovery": False},
            {"role": "reader", "type": "user"},
        ]
        self.acl["d2"] = [{"role": "writer", "type": "user", "emailAddress": "d@example.com"}]

    def add(self, item_id, name, mime, parent, size=None):
        """Add a file or folder."""
        item = {"id": item_id, "name": name, "mimeType": mime, "parent": parent}
        if size:
            item["size"] = size
        self.items[item_id] = item

    def files(self):
        """files() resource."""
        return _Files(self)

    def permissions(self):
        """permissions() resource."""
        return _Permissions(self)


class _Files:
    def __init__(self, drive):
        self.drive = drive

    def list(self, q, **kwargs):
        """files.list with the query forms the CLI builds."""

        def run():
            self.drive.calls.append(["list", q, sorted(kwargs)])
            parent = re.match(r"'([^']*)' in parents", q).group(1)
            found = [i for i in self.drive.items.values() if i["parent"] == parent]
            if f"mimeType != '{FOLDER}'" in q:
                found = [i for i in found if i["mimeType"] != FOLDER]
            elif f"mimeType = '{FOLDER}'" in q:
                found = [i for i in found if i["mimeType"] == FOLDER]
            name = re.search(r"name = '(.*?)(?<!\\)' ", q)
            if name:
                wanted = name.group(1).replace("\\'", "'")
                found = [i for i in found if i["name"] == wanted]
            if kwargs.get("orderBy") == "name asc":
                found = sorted(found, key=lambda i: i["name"])
            return {"files": [{k: v for k, v in i.items() if k != "parent"} for i in found]}

        return _Request(run)

    def get(self, fileId, fields):  # pylint: disable=invalid-name
        """files.get (name only)."""
        return _Request(lambda: {fields: self.drive.items[fileId][fields]})

    def copy(self, fileId, body, fields):  # pylint: disable=invalid-name
        """files.copy."""

        def run():
            self.drive.calls.append(["copy", fileId, body, fields])
            if fileId in self.drive.fail_copy:
                raise http_error(500)
            self.drive.next_id += 1
            new_id = f"new{self.drive.next_id}"
            source = self.drive.items[fileId]
            self.drive.add(new_id, body["name"], source["mimeType"], body["parents"][0], source.get("size"))
            return {"id": new_id}

        return _Request(run)

    def create(self, body, fields):
        """files.create (folders)."""

        def run():
            self.drive.calls.append(["create", body, fields])
            self.drive.next_id += 1
            new_id = f"new{self.drive.next_id}"
            self.drive.add(new_id, body["name"], body["mimeType"], body["parents"][0])
            return {"id": new_id}

        return _Request(run)


class _Permissions:
    def __init__(self, drive):
        self.drive = drive

    def list(self, fileId, fields, pageToken):  # pylint: disable=invalid-name
        """permissions.list (single page)."""

        def run():
            self.drive.calls.append(["perm-list", fileId, fields, pageToken])
            return {"permissions": self.drive.acl.get(fileId, [])}

        return _Request(run)

    def create(self, **kwargs):
        """permissions.create."""

        def run():
            self.drive.calls.append(["perm-create", kwargs])
            if kwargs["body"]["role"] in self.drive.fail_permission_roles:
                raise http_error(403)
            return {"id": "p"}

        return _Request(run)


def _normalize(message):
    message = re.sub(r"elapsed=[0-9.]+s", "elapsed=Xs", message)
    return re.sub(r"retry in [0-9.]+s", "retry in Xs", message)


def run_cli(argv, drive, tmp_path, monkeypatch, capsys, caplog):
    """Run main() in tmp_path against drive and return everything observable."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GOOGLE_DRIVE_CLIENT_ID_FILE", "fake-client.json")
    monkeypatch.setenv("GOOGLE_DRIVE_SOURCE_FOLDER_ID", "src")
    monkeypatch.setenv("GOOGLE_DRIVE_DESTINATION_FOLDER_ID", "dst")
    monkeypatch.setattr(cf, "service", None)
    caplog.set_level(logging.DEBUG)
    root_logger = logging.getLogger()
    before = list(root_logger.handlers)
    outcome = None
    flow = MagicMock()
    flow.from_client_secrets_file.return_value.run_local_server.return_value = Mock(valid=True)
    try:
        with patch("gcp.copy_folder.InstalledAppFlow", flow), \
             patch("gcp.copy_folder.build", return_value=drive) as build, \
             patch("time.sleep"):
            try:
                cf.main(argv)
            except SystemExit as exc:
                outcome = f"SystemExit({exc.code})"
        assert build.call_args.args == ("drive", "v3")
    finally:
        for handler in list(root_logger.handlers):
            if handler not in before:
                root_logger.removeHandler(handler)
                handler.close()
    assert cf.service is drive
    flow_args = list(flow.from_client_secrets_file.call_args.args)
    outputs = {}
    out_dir = tmp_path / "outputs"
    if out_dir.is_dir():
        for path in sorted(out_dir.iterdir()):
            if path.suffix == ".csv":
                outputs[path.name] = path.read_text(encoding="utf-8").splitlines()
    return {
        "outcome": outcome,
        "auth": flow_args,
        "stdout": capsys.readouterr().out.splitlines(),
        "logs": [[r.levelname, r.funcName, _normalize(r.getMessage())] for r in caplog.records],
        "calls": drive.calls,
        "outputs": outputs,
    }


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys, caplog):
    """Bind run_cli to this test's fixtures (cwd gets an outputs/ directory)."""
    (tmp_path / "outputs").mkdir()
    return lambda argv, drive: run_cli(argv, drive, tmp_path, monkeypatch, capsys, caplog)


def test_full_copy_default_flags(cli):
    """A plain run: assessments, recursive copy, validation."""
    check_golden("full_default", cli([], FakeDrive()))


def test_paginated_folder_listing(monkeypatch):
    """Copy, count and report the same tree across an empty intermediate page."""
    original_list = _Files.list

    def paginated_list(self, q, **kwargs):
        token = kwargs.pop("pageToken", None)
        items = original_list(self, q, **kwargs).execute()["files"]
        if len(items) < 2:
            return _Request(lambda: {"files": items})
        if not token:
            return _Request(lambda: {"files": items[:1], "nextPageToken": "middle"})
        if token == "middle":
            return _Request(lambda: {"files": [], "nextPageToken": "last"})
        assert token == "last"
        return _Request(lambda: {"files": items[1:]})

    monkeypatch.setattr(_Files, "list", paginated_list)
    drive = FakeDrive()
    assert cf.count_files_and_folders("src", drive) == (4, 2)
    assert cf.count_child_objects("src", drive) == (6, 3)

    writer = MagicMock()
    cf.add_child_folders("src", writer, drive)
    assert [c.args[0] for c in writer.writerow.call_args_list] == [
        ["Alpha's", 0, 0], ["Bravo", 2, 1]
    ]

    cf.copy_child_objects("src", "dst", drive)
    assert [c[1] for c in drive.calls if c[0] == "copy"] == [
        "f1", "f2", "f3", "f4", "f5", "f6"
    ]
    assert [c[1]["name"] for c in drive.calls if c[0] == "create"] == [
        "Bravo", "Inner", "Alpha's"
    ]


def test_full_copy_all_flags_with_failures(cli):
    """Filters, skip-existing, permission mirroring, a failing copy and a failing ACL."""
    drive = FakeDrive()
    drive.fail_copy = {"f5"}
    drive.fail_permission_roles = {"commenter"}
    # f3 is copied in this run (f1 is skipped as existing), so its ACL is mirrored:
    # one grant that fails followed by one that succeeds.
    drive.acl["f3"] = [
        {"role": "commenter", "type": "user", "emailAddress": "c@example.com"},
        {"role": "writer", "type": "user", "emailAddress": "e@example.com"},
    ]
    argv = ["--skip-existing", "--mirror-permissions", "--include-mime", "pdf,text,docs",
            "--exclude-mime", "images", "--max-retries", "2", "--max-backoff", "3"]
    check_golden("full_flags", cli(argv, drive))


def test_parallel_copy(cli):
    """--workers > 1: same set of calls and results (order is not deterministic)."""
    result = cli(["--workers", "4"], FakeDrive())
    copied = sorted([c[1], c[2]["name"]] for c in result["calls"] if c[0] == "copy")
    check_golden("parallel", {
        "copied": copied,
        "outputs_names": sorted(result["outputs"]),
        "stdout": result["stdout"],
        "summary": [m for _, _, m in result["logs"] if m.startswith(("COPY PROGRESS SUMMARY", "Parallel"))],
    })


def test_dry_run(cli):
    """--dry-run reports counts and writes nothing."""
    argv = ["--dry-run", "--workers", "3", "--mirror-permissions", "--include-mime", "pdf",
            "--exclude-mime", "images"]
    check_golden("dry_run", cli(argv, FakeDrive()))


def test_duplicate_report(cli):
    """--duplicate-report writes the CSV and exits without copying."""
    drive = FakeDrive()
    drive.add("x3", "=bad.txt", "text/plain", "x2", size="5")
    check_golden("duplicate_report", cli(["--duplicate-report"], drive))


def test_duplicate_report_scan_error(cli):
    """A Drive error during the duplicate scan exits 1."""
    with patch("gcp.copy_folder.find_duplicate_files", side_effect=http_error(500)):
        check_golden("duplicate_error", cli(["--duplicate-report"], FakeDrive()))


def test_help_text(capsys, monkeypatch):
    """The full --help output."""
    monkeypatch.setenv("COLUMNS", "100")
    with pytest.raises(SystemExit) as exit_info:
        cf.main(["--help"])
    assert exit_info.value.code == 0
    check_golden("help", capsys.readouterr().out.splitlines())


def test_help_env_and_unknown_args(capsys):
    """--help-env prints the variable names; unknown arguments are ignored."""
    cf.main(["--help-env", "--no-such-flag"])
    check_golden("help_env", capsys.readouterr().out.splitlines())


def test_missing_environment_and_failed_auth(monkeypatch, capsys):
    """Error types and messages for each missing variable and for bad credentials."""
    errors = []
    names = ["GOOGLE_DRIVE_CLIENT_ID_FILE", "GOOGLE_DRIVE_SOURCE_FOLDER_ID",
             "GOOGLE_DRIVE_DESTINATION_FOLDER_ID"]
    for name in names:
        monkeypatch.delenv(name, raising=False)
    for name in names:
        with pytest.raises(ValueError) as error:
            cf.main(["--dry-run"])
        errors.append(str(error.value))
        monkeypatch.setenv(name, "x")
    with patch("gcp.copy_folder.authenticate_and_authorize", return_value=None):
        with pytest.raises(RuntimeError) as error:
            cf.main(["--dry-run"])
    errors.append(str(error.value))
    capsys.readouterr()
    check_golden("errors", errors)


def test_module_surface():
    """Every name the unsplit module exposed is still there, with the same signature and docstring."""
    with open(GOLDEN_PATH, encoding="utf-8") as handle:
        recorded = json.load(handle) if not os.environ.get("RECORD_GOLDEN") else None
    names = sorted(n for n in vars(cf) if not n.startswith("__"))
    if recorded is not None:
        names = recorded["surface"]["names"]
    missing = [n for n in names if not hasattr(cf, n)]
    assert not missing
    functions = {}
    for name in names:
        value = getattr(cf, name)
        if inspect.isfunction(value) and value.__module__.startswith("gcp"):
            functions[name] = [str(inspect.signature(value)), inspect.getdoc(value)]
    constants = {
        n: sorted(v) if isinstance(v, set) else v
        for n in names
        if n.isupper() and isinstance(v := getattr(cf, n), (str, int, float, list, set, dict, tuple))
    }
    check_golden("surface", {"names": names, "functions": functions, "constants": constants})


# ---------------------------------------------------------------------------
# Patch seams: replacing a name on gcp.copy_folder must affect its callers.
# ---------------------------------------------------------------------------


def test_module_service_is_the_default_for_every_function(monkeypatch):
    """Functions called without drive_service use gcp.copy_folder.service."""
    drive = FakeDrive()
    monkeypatch.setattr(cf, "service", drive)
    writer = MagicMock()
    assert cf.count_files_and_folders("src") == (4, 2)
    assert cf.count_child_objects("src") == (6, 3)
    assert len(cf._list_files_recursive("src")) == 6
    assert [d["name"] for d in cf.find_duplicate_files("src", "dst")] == ["report.pdf"]
    cf.add_child_folders("src", writer)
    assert [c.args[0] for c in writer.writerow.call_args_list] == [["Alpha's", 0, 0], ["Bravo", 2, 1]]
    error = http_error(404)
    error.__dict__["fileId"] = "f1"
    spy = MagicMock()
    monkeypatch.setattr(cf, "service", spy)
    cf.handle_copy_error("report.pdf", error)
    spy.files().get.assert_called_with(fileId="f1", fields="parents")
    monkeypatch.setattr(cf, "service", drive)
    cf.copy_child_objects("d3", "dst")
    assert ["copy", "f6", {"name": "inner.pdf", "parents": ["dst"]}, "id"] in drive.calls


def test_patched_count_child_objects_reaches_callers_and_recursion():
    """add_child_folders and the recursive step both look the name up on gcp.copy_folder."""
    original = cf.count_child_objects
    writer = MagicMock()
    with patch("gcp.copy_folder.count_child_objects", return_value=(10, 20)):
        cf.add_child_folders("src", writer, FakeDrive())
        assert original("d1", FakeDrive()) == (11, 21)
    assert writer.writerow.call_args_list[0].args[0] == ["Alpha's", 10, 20]


def test_patched_list_files_recursive_reaches_callers_and_recursion():
    """find_duplicate_files and the recursive step use the patched name."""
    original = cf._list_files_recursive
    row = {"name": "n", "size": "1", "mimeType": "text/plain", "path": "p"}
    with patch("gcp.copy_folder._list_files_recursive", return_value=[row]) as listing:
        assert cf.find_duplicate_files("a", "b", FakeDrive())[0]["source_path"] == "p"
        assert listing.call_count == 2
        assert row in original("src", FakeDrive())
        assert listing.call_count == 4


def test_patched_copy_helpers_reach_callers():
    """Helpers used by the copy path are looked up on gcp.copy_folder."""
    drive = FakeDrive()
    with patch("gcp.copy_folder._copy_permissions") as mirror:
        assert cf._copy_file_with_backoff(drive, drive.items["f1"], "dst", 1, 1, True)
    mirror.assert_called_once()
    drive.fail_copy = {"f1"}
    with patch("gcp.copy_folder.retry_log_and_sleep", return_value=1.0) as retry:
        assert not cf._copy_file_with_backoff(drive, drive.items["f1"], "dst", 3, 1)
    assert retry.call_count == 2
    with patch("gcp.copy_folder.call_with_rate_limit_retry", return_value={}) as call:
        cf._copy_permissions(drive, "f1", "dst")
    call.assert_called_once()
    with patch("gcp.copy_folder._file_passes_filter", return_value=False):
        assert cf.count_child_objects("src", FakeDrive()) == (0, 3)


def test_patched_names_reach_copy_child_objects():
    """Everything copy_child_objects calls can be replaced on gcp.copy_folder."""
    tracker = dict.fromkeys(
        ["copied_files", "created_folders", "failed_files", "skipped_files", "processed_since_log"], 0
    )
    with patch("gcp.copy_folder._create_progress_tracker", return_value=tracker) as create, \
         patch("gcp.copy_folder._log_progress_if_needed") as progress, \
         patch("gcp.copy_folder._log_progress_summary") as summary, \
         patch("gcp.copy_folder._dest_has_file", return_value=False) as has_file, \
         patch("gcp.copy_folder._dest_has_folder", return_value=None) as has_folder, \
         patch("gcp.copy_folder._copy_file_with_backoff", return_value=False) as copy_one, \
         patch("gcp.copy_folder.handle_copy_error") as on_error:
        cf.copy_child_objects("src", "dst", FakeDrive(), skip_existing=True)
    for mock in (create, progress, summary, has_file, has_folder, copy_one, on_error):
        assert mock.called
    assert tracker["failed_files"] == 6
