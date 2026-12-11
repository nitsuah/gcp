"""
gcp_setup.py — GCP Project Provisioning Wrapper

Automates creation and baseline configuration of a new GCP project for
multi-account Google Workspace OAuth integrations (Overseer, Auto-Apply,
AgentBoard). Enables Gmail, Calendar, Drive, and Gemini APIs, configures
budget alerts, and outputs OAuth 2.0 client credentials.
"""

import logging
import subprocess  # nosec B404 - argv lists only, shell=False (see run_command)
import json
import sys
import re
import string
import shutil
from pathlib import Path
from secrets import SystemRandom

logger = logging.getLogger(__name__)

# Non-secret identifier suffix; SystemRandom keeps the same random API.
_rng = SystemRandom()


# GCP project IDs: 6-30 chars, lowercase letters/digits/hyphens, starting with a
# letter and not ending in a hyphen. Billing IDs are hyphenated alphanumerics.
# Both are passed to gcloud as argv elements, so reject anything else up front.
PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
BILLING_ID_RE = re.compile(r"^[A-Za-z0-9-]+$")
# GCP also refuses project IDs containing these words.
RESTRICTED_PROJECT_ID_WORDS = ("google", "ssl")
# Values gcloud receives from outside this script. gcloud runs as a .cmd shim on
# Windows, where cmd.exe parses shell metacharacters even without a shell, so
# only plain shapes are accepted. No &, |, %, ^, !, <, > or quote characters.
ACCOUNT_RE = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BRAND_NAME_RE = re.compile(r"projects/[A-Za-z0-9-]+/brands/[0-9]+")


def is_valid_project_id(project_id: str) -> bool:
    """Return True if project_id is a well-formed, unrestricted GCP project ID."""
    return bool(PROJECT_ID_RE.match(project_id)) and not any(
        word in project_id for word in RESTRICTED_PROJECT_ID_WORDS
    )


def _gcloud_executable() -> str:
    """Return the full path to gcloud, or the bare name if it is not on PATH.

    On Windows gcloud is a .cmd shim, which subprocess only finds when given
    the resolved path, so the lookup is done here rather than at each call site.
    """
    return shutil.which("gcloud") or "gcloud"


def run_command(
    args: list[str],
    check: bool = True,
    input_data: str | None = None,
    *,
    interactive: bool = False,
) -> subprocess.CompletedProcess | None:
    """Run a CLI command given as an argument list and return the result.

    The command is executed directly (shell=False), so each element is passed
    to the program verbatim and is never parsed by a shell. A leading "gcloud"
    is replaced with the resolved executable path.

    interactive=True leaves stdin/stdout/stderr attached to the terminal, for
    commands like `gcloud auth login` that print a URL and wait for a code.
    """
    argv = [_gcloud_executable(), *args[1:]] if args and args[0] == "gcloud" else list(args)
    try:
        if interactive:
            # argv list, no shell; values validated above
            result = subprocess.run(argv, shell=False, check=False, text=True)  # nosec B603
        else:
            result = subprocess.run(  # nosec B603 - argv list, no shell; values validated above
                argv,
                shell=False,
                check=False,
                text=True,
                capture_output=True,
                input=input_data,
            )
        if check and result.returncode != 0:
            logger.error("gcloud command failed (exit %s)", result.returncode)
            if not interactive:
                # Captured command output can contain credentials or provider data.
                # Omit it rather than applying CLI-argument redaction to arbitrary output.
                logger.error(
                    "gcloud command stdout/stderr omitted to avoid logging sensitive output."
                )
            return None
        return result
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("gcloud command raised: %s", type(exc).__name__)
        return None


def generate_project_id():
    """Return a random RFC-compliant GCP project ID."""
    suffix = "".join(_rng.choices(string.ascii_lowercase + string.digits, k=6))
    return f"ws-auth-{suffix}"


def check_gcloud_installed():
    """Return True if gcloud CLI is on PATH."""
    return shutil.which("gcloud") is not None


def get_gcloud_account():
    """Return the active gcloud account, or None if unauthenticated."""
    res = run_command(["gcloud", "config", "get-value", "account"], check=False)
    if res and res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    return None


def list_billing_accounts():
    """Return a list of billing account dicts, or empty list on failure."""
    res = run_command(
        ["gcloud", "billing", "accounts", "list", "--format=json"], check=False
    )
    if res and res.returncode == 0:
        try:
            return json.loads(res.stdout)
        except json.JSONDecodeError:
            pass
    return []


def select_billing_account(billing_accounts):
    """Interactively select or manually enter a billing account ID."""
    if billing_accounts:
        print("\nAvailable billing accounts:")
        for idx, account in enumerate(billing_accounts):
            name = account.get("displayName", "Unnamed")
            ba_id = account.get("name", "").split("/")[-1]
            print(f"  [{idx + 1}] {name}  ({ba_id})")

        choice = input(
            f"\nSelect billing account (1–{len(billing_accounts)}) "
            "or paste a Billing ID manually: "
        ).strip()

        if choice.isdigit() and 1 <= int(choice) <= len(billing_accounts):
            return billing_accounts[int(choice) - 1].get("name", "").split("/")[-1]
        return choice

    print("[WARNING] No billing accounts found automatically.")
    return input("Enter your GCP Billing Account ID (e.g. 012345-ABCDEF-123456): ").strip()


def create_project(project_id):
    """Create a new GCP project and return True on success."""
    print(f"\n[INFO] Creating GCP project '{project_id}'…")
    res = run_command(
        ["gcloud", "projects", "create", project_id, "--name=Workspace Automation Hub"]
    )
    return res is not None


def link_billing(project_id, billing_id):
    """Link billing account to the project."""
    print(f"[INFO] Linking billing account [REDACTED] to {project_id}…")
    res = run_command(
        [
            "gcloud",
            "billing",
            "projects",
            "link",
            project_id,
            f"--billing-account={billing_id}",
        ],
        check=False,
    )
    if res is None or res.returncode != 0:
        print("[WARNING] Could not link billing automatically — link it manually in the Console.")


def enable_apis(project_id):
    """Enable all required GCP service APIs."""
    apis = [
        "gmail.googleapis.com",
        "calendar-json.googleapis.com",
        "drive.googleapis.com",
        "generativelanguage.googleapis.com",
        "billingbudgets.googleapis.com",
    ]
    print(f"\n[INFO] Enabling APIs: {', '.join(apis)}")
    res = run_command(
        ["gcloud", "services", "enable", *apis, f"--project={project_id}"]
    )
    if res is None:
        print("[ERROR] Failed to enable APIs. Verify billing is linked.")
        sys.exit(1)
    print("[INFO] APIs enabled successfully.")


def create_budget(project_id, billing_id):
    """Create a $50 budget alert with 50 % and 90 % thresholds."""
    print("\n[INFO] Creating budget alert ($50 USD / month)…")
    cmd = [
        "gcloud",
        "billing",
        "budgets",
        "create",
        f"--billing-account={billing_id}",
        "--display-name=Workspace Integration Budget",
        "--budget-amount=50.00USD",
        "--threshold-rule=percent=0.5",
        "--threshold-rule=percent=0.9",
        f"--filter-projects=projects/{project_id}",
    ]
    res = run_command(cmd, check=False)
    if res and res.returncode == 0:
        print("[INFO] Budget alert created: 50 % and 90 % notifications active.")
    else:
        print("[WARNING] Budget creation failed — configure manually in the GCP Console.")


def try_create_oauth_client(project_id, account):
    """
    Attempt to create OAuth consent screen brand and web client via gcloud alpha.
    Returns a dict with {client_id, client_secret} on success, or None on failure.
    """
    # Refuse values that do not match a plain email shape before any gcloud call.
    if not isinstance(account, str) or not ACCOUNT_RE.fullmatch(account):
        logger.error("Support account is not a plain email address; skipping OAuth client creation.")
        return None

    # Step 1 — create or locate OAuth brand
    brand_name = None
    brand_cmd = [
        "gcloud",
        "alpha",
        "apis",
        "oauth-brands",
        "create",
        "--application-title=Workspace Hub",
        f"--support-email={account}",
        f"--project={project_id}",
        "--format=json",
    ]
    res = run_command(brand_cmd, check=False)
    if res and res.returncode == 0:
        try:
            brand_name = json.loads(res.stdout).get("name")
        except json.JSONDecodeError:
            pass

    if not brand_name:
        # Brand may already exist — list it
        list_res = run_command(
            [
                "gcloud",
                "alpha",
                "apis",
                "oauth-brands",
                "list",
                f"--project={project_id}",
                "--format=json",
            ],
            check=False,
        )
        if list_res and list_res.returncode == 0:
            try:
                brands = json.loads(list_res.stdout)
                if brands:
                    brand_name = brands[0].get("name")
            except json.JSONDecodeError:
                pass

    if not brand_name:
        return None
    if not isinstance(brand_name, str) or not BRAND_NAME_RE.fullmatch(brand_name):
        logger.error("OAuth brand name has an unexpected format; skipping OAuth client creation.")
        return None

    print(f"[INFO] OAuth brand: {brand_name}")

    # Step 2 — create the Web application client
    client_cmd = [
        "gcloud",
        "alpha",
        "apis",
        "oauth-clients",
        "create",
        "--display-name=Overseer Automation Client",
        f"--brand={brand_name}",
        f"--project={project_id}",
        "--redirect-uris=http://localhost:3000/oauth2callback",
        "--format=json",
    ]
    res = run_command(client_cmd, check=False)
    if res and res.returncode == 0:
        try:
            info = json.loads(res.stdout)
            return {
                "client_id": info.get("clientId"),
                "client_secret": info.get("clientSecret"),
            }
        except json.JSONDecodeError:
            pass

    return None


def write_client_secrets(project_id, client_id, client_secret, out_path):
    """Write a standard Google client_secrets.json to out_path."""
    secrets = {
        "web": {
            "client_id": client_id,
            "project_id": project_id,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "client_secret": client_secret,
            "redirect_uris": ["http://localhost:3000/oauth2callback"],
        }
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(secrets, fh, indent=2)
    print(f"[SUCCESS] client_secrets.json written to: {out_path}")


def print_manual_oauth_steps(project_id, account):
    """Print step-by-step manual OAuth setup instructions."""
    console_url = f"https://console.cloud.google.com/apis/credentials?project={project_id}"
    print("\n" + "─" * 66)
    print("  MANUAL STEP REQUIRED — OAuth Consent Screen & Client ID")
    print("─" * 66)
    print(f"\n  GCP Console URL:\n    {console_url}\n")
    print("  1. Click 'Configure Consent Screen' → choose 'External'.")
    print(f"     App name: Workspace Hub | Support email: {account}")
    print("     Scopes to add:")
    print("       • openid  • email")
    print("       • https://www.googleapis.com/auth/gmail.modify")
    print("       • https://www.googleapis.com/auth/calendar")
    print("       • https://www.googleapis.com/auth/drive.file")
    print("     Test users: add the emails you will connect.")
    print("\n  2. Go to 'Credentials' → '+ Create Credentials' →")
    print("     'OAuth Client ID' → Application type: 'Web application'.")
    print("     Authorized redirect URI: http://localhost:3000/oauth2callback")
    print("\n  3. Download the JSON → rename to 'client_secrets.json'")
    print("     → place it at:  apps/client_secrets.json")
    print("─" * 66 + "\n")


def main():
    """Entry point for the GCP project provisioning wrapper."""
    print("=" * 66)
    print("   Google Workspace — GCP Project Provisioning Wrapper")
    print("=" * 66)

    # ── Pre-flight ────────────────────────────────────────────────
    if not check_gcloud_installed():
        print("[ERROR] gcloud CLI not found on PATH.")
        print("  Install via:  winget install Google.CloudSDK")
        print("  Or via Docker: docker compose run --rm gcp-setup")
        sys.exit(1)

    account = get_gcloud_account()
    if not account:
        print("[INFO] No active gcloud session. Launching login…")
        run_command(["gcloud", "auth", "login"], interactive=True)
        account = get_gcloud_account()
        if not account:
            print("[ERROR] Authentication failed.")
            sys.exit(1)
    print(f"[INFO] Authenticated as: {account}")

    # ── Billing ───────────────────────────────────────────────────
    billing_accounts = list_billing_accounts()
    billing_id = select_billing_account(billing_accounts)
    if not billing_id:
        print("[ERROR] Billing Account ID is required.")
        sys.exit(1)
    if not BILLING_ID_RE.match(billing_id):
        print("[ERROR] Billing Account ID may only contain letters, digits and hyphens.")
        sys.exit(1)

    # ── Project ───────────────────────────────────────────────────
    default_id = generate_project_id()
    project_id = input(
        f"\nProject ID [Enter to accept '{default_id}']: "
    ).strip() or default_id
    if not is_valid_project_id(project_id):
        print(
            f"[ERROR] Invalid project ID '{project_id}': use 6-30 lowercase letters, "
            "digits or hyphens, starting with a letter and not ending in a hyphen "
            "(and not containing 'google' or 'ssl')."
        )
        sys.exit(1)

    if not create_project(project_id):
        print("[ERROR] Project creation failed.")
        sys.exit(1)

    link_billing(project_id, billing_id)
    enable_apis(project_id)
    create_budget(project_id, billing_id)

    # ── OAuth Credentials ─────────────────────────────────────────
    print("\n[INFO] Attempting automated OAuth client creation…")
    out_path = Path(__file__).parent.parent / "apps" / "client_secrets.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    creds = try_create_oauth_client(project_id, account)
    if creds and creds.get("client_id") and creds.get("client_secret"):
        write_client_secrets(project_id, creds["client_id"], creds["client_secret"], out_path)
    else:
        print("[WARNING] Automated OAuth client creation not available for this account type.")
        print_manual_oauth_steps(project_id, account)
        # Write placeholder so apps/lib/credentials.js can detect the missing file
        write_client_secrets(
            project_id,
            "YOUR_CLIENT_ID.apps.googleusercontent.com",
            "YOUR_CLIENT_SECRET",
            out_path,
        )
        print("[INFO] Placeholder client_secrets.json written — replace after manual setup.")

    # ── Summary ───────────────────────────────────────────────────
    print("\n" + "=" * 66)
    print(f"  Setup complete for project: {project_id}")
    print(f"  client_secrets.json location: {out_path}")
    print("=" * 66)


if __name__ == "__main__":
    main()
