"""Unit tests for main() in gcp/gcp_setup.py, with every collaborator mocked."""

# pylint: disable=redefined-outer-name
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from gcp import gcp_setup as gs


# ── main() ───────────────────────────────────────────────────────────────


@pytest.fixture
def main_env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Patch every side-effecting collaborator of main() and yield the mocks.

    __file__ is redirected into tmp_path so main() writes client_secrets.json
    under tmp_path/apps instead of the real repo.
    """
    fake_file = tmp_path / "gcp" / "gcp_setup.py"
    names = [
        "check_gcloud_installed",
        "get_gcloud_account",
        "run_command",
        "list_billing_accounts",
        "select_billing_account",
        "generate_project_id",
        "create_project",
        "link_billing",
        "enable_apis",
        "create_budget",
        "try_create_oauth_client",
        "write_client_secrets",
        "print_manual_oauth_steps",
    ]
    patchers = [patch(f"gcp.gcp_setup.{n}") for n in names]
    patchers.append(patch("gcp.gcp_setup.__file__", str(fake_file)))
    patchers.append(patch("builtins.input", return_value=""))
    with ExitStack() as stack:
        mocks: dict[str, Any] = {}
        for name, patcher in zip(names + ["__file__", "input"], patchers):
            mocks[name] = stack.enter_context(patcher)
        mocks["check_gcloud_installed"].return_value = True
        mocks["get_gcloud_account"].return_value = "me@x.com"
        mocks["select_billing_account"].return_value = "BILL"
        mocks["generate_project_id"].return_value = "ws-auth-abc123"
        mocks["create_project"].return_value = True
        mocks["try_create_oauth_client"].return_value = {
            "client_id": "cid",
            "client_secret": "csec",
        }
        mocks["out_path"] = tmp_path / "apps" / "client_secrets.json"
        yield mocks


class TestMain:
    """End-to-end orchestration of main() with all collaborators mocked."""

    def test_happy_path_writes_real_credentials(self, main_env):
        """Full run provisions the project and writes real credentials."""
        gs.main()
        main_env["create_project"].assert_called_once_with("ws-auth-abc123")
        main_env["link_billing"].assert_called_once_with("ws-auth-abc123", "BILL")
        main_env["enable_apis"].assert_called_once_with("ws-auth-abc123")
        main_env["create_budget"].assert_called_once_with("ws-auth-abc123", "BILL")
        main_env["write_client_secrets"].assert_called_once_with(
            "ws-auth-abc123", "cid", "csec", main_env["out_path"]
        )
        main_env["print_manual_oauth_steps"].assert_not_called()
        assert main_env["out_path"].parent.is_dir()

    def test_custom_project_id_from_input(self, main_env):
        """A typed project ID overrides the generated default."""
        main_env["input"].return_value = "  my-proj  "
        gs.main()
        main_env["create_project"].assert_called_once_with("my-proj")

    @pytest.mark.parametrize(
        "creds", [None, {"client_id": "cid", "client_secret": None}]
    )
    def test_oauth_fallback_writes_placeholder(self, main_env, creds):
        """Missing OAuth creds print manual steps and write a placeholder."""
        main_env["try_create_oauth_client"].return_value = creds
        gs.main()
        main_env["print_manual_oauth_steps"].assert_called_once_with(
            "ws-auth-abc123", "me@x.com"
        )
        args = main_env["write_client_secrets"].call_args[0]
        assert args[1] == "YOUR_CLIENT_ID.apps.googleusercontent.com"
        assert args[2] == "YOUR_CLIENT_SECRET"

    def test_login_when_no_session(self, main_env):
        """With no session, gcloud auth login is run and the account re-read."""
        main_env["get_gcloud_account"].side_effect = [None, "me@x.com"]
        gs.main()
        main_env["run_command"].assert_called_once_with(
            ["gcloud", "auth", "login"], interactive=True
        )
        main_env["create_project"].assert_called_once()

    def test_gcloud_missing_exits(self, main_env):
        """Missing gcloud exits before any other work."""
        main_env["check_gcloud_installed"].return_value = False
        with pytest.raises(SystemExit):
            gs.main()
        main_env["get_gcloud_account"].assert_not_called()

    def test_auth_failure_exits(self, main_env):
        """Failed authentication exits before billing lookup."""
        main_env["get_gcloud_account"].return_value = None
        with pytest.raises(SystemExit):
            gs.main()
        main_env["list_billing_accounts"].assert_not_called()

    def test_missing_billing_exits(self, main_env):
        """An empty billing ID exits before project creation."""
        main_env["select_billing_account"].return_value = ""
        with pytest.raises(SystemExit):
            gs.main()
        main_env["create_project"].assert_not_called()

    @pytest.mark.parametrize("bad", ["BILL; rm -rf ~", "0123 ABCD", "$(id)"])
    def test_invalid_billing_id_exits(self, main_env: dict[str, Any], bad: str) -> None:
        """Billing IDs with shell metacharacters are rejected before any gcloud call."""
        main_env["select_billing_account"].return_value = bad
        with pytest.raises(SystemExit):
            gs.main()
        main_env["create_project"].assert_not_called()

    @pytest.mark.parametrize(
        "bad",
        [
            "My-Proj",
            "abc",
            "proj-",
            "1project",
            "p; rm -rf ~",
            "a" * 31,
            "google1",
            "abcssl1",
        ],
    )
    def test_invalid_project_id_exits(self, main_env: dict[str, Any], bad: str) -> None:
        """Project IDs outside GCP's format are rejected before creation."""
        main_env["input"].return_value = bad
        with pytest.raises(SystemExit):
            gs.main()
        main_env["create_project"].assert_not_called()

    def test_project_creation_failure_exits(self, main_env):
        """Failed project creation exits before billing is linked."""
        main_env["create_project"].return_value = False
        with pytest.raises(SystemExit):
            gs.main()
        main_env["link_billing"].assert_not_called()
