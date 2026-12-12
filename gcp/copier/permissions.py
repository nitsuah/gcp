"""Mirroring sharing/ACL permissions from a source object onto its copy."""

# Names are read through `facade` so that patching gcp.copy_folder keeps working.
# pylint: disable=protected-access,no-member

import datetime
import logging

from googleapiclient.errors import HttpError

from gcp.copier._facade import facade
from gcp.copier.constants import DEFAULT_MAX_BACKOFF, NON_MIRRORABLE_ROLES


def _copy_permissions(
    svc, src_id: str, dest_id: str, max_retries: int = 3, max_backoff: float = DEFAULT_MAX_BACKOFF
) -> None:
    """
    Copy sharing/ACL permissions from src_id (file or folder) onto dest_id.

    Ownership ("owner" role) is never mirrored -- Drive requires a separate
    ownership-transfer flow, and the destination owner is whoever authenticated
    the copy. Individual permission failures (e.g. a domain permission that
    does not exist in the destination's organization) are logged and skipped
    rather than aborting the whole copy. A rate-limited list/create is retried
    with backoff first; only a failure that survives retries is skipped.
    """
    permissions = []
    page_token = None
    while True:
        try:
            results = facade.call_with_rate_limit_retry(
                lambda pt=page_token: svc.permissions().list(
                    fileId=src_id,
                    fields="nextPageToken,permissions(id,role,type,emailAddress,domain,"
                    "allowFileDiscovery,expirationTime)",
                    pageToken=pt,
                ),
                max_retries=max_retries,
                max_backoff=max_backoff,
            )
        except HttpError as err:
            logging.exception("Failed to list permissions for %s: %s", src_id, err)
            return
        permissions.extend(results.get("permissions", []))
        page_token = results.get("nextPageToken")
        if not page_token:
            break

    for perm in permissions:
        role = perm.get("role")
        perm_type = perm.get("type")
        if role in NON_MIRRORABLE_ROLES:
            continue

        body = {"role": role, "type": perm_type}
        if perm_type in ("user", "group") and perm.get("emailAddress"):
            body["emailAddress"] = perm["emailAddress"]
        elif perm_type == "domain" and perm.get("domain"):
            body["domain"] = perm["domain"]
        elif perm_type == "anyone":
            if "allowFileDiscovery" in perm:
                body["allowFileDiscovery"] = perm["allowFileDiscovery"]
        else:
            # Missing the identifying field this permission type requires
            # (e.g. a "user" entry with no emailAddress) -- skip rather than
            # send a request Drive will reject.
            continue

        if perm.get("expirationTime") and perm_type in ("user", "group"):
            # expirationTime is only valid to set for user/group grants, and
            # only future timestamps -- Drive rejects a past expirationTime,
            # so a permission that already lapsed on the source is mirrored
            # without one rather than sent as a guaranteed-invalid request.
            expiry = perm["expirationTime"]
            if expiry > datetime.datetime.now(datetime.timezone.utc).isoformat():
                body["expirationTime"] = expiry

        create_kwargs = {"fileId": dest_id, "body": body, "fields": "id"}
        if perm_type in ("user", "group"):
            # sendNotificationEmail is only accepted for user/group grants;
            # Drive rejects the request if it's present for domain/anyone.
            create_kwargs["sendNotificationEmail"] = False

        try:
            facade.call_with_rate_limit_retry(
                lambda kwargs=create_kwargs: svc.permissions().create(**kwargs),
                max_retries=max_retries,
                max_backoff=max_backoff,
            )
        except HttpError as err:
            logging.exception(
                "Failed to mirror permission (role=%s type=%s) onto %s: %s",
                role,
                perm_type,
                dest_id,
                err,
            )
