"""Validate the protected, temporary CAS read grant for EWP #62.

This gate never reads or prints a bearer/token value. The broker must write a
sanitized grant receipt to the protected host path before the job starts.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

SHA40 = re.compile(r"^[0-9a-f]{40}$")
TASK = re.compile(r"^cwp-[0-9a-f]{24}$")
HOST = "DESKTOP-PDQK954"
CAS_REPOSITORY = "ericson-j-santos/engineering-artifacts-cas"
ALLOWED_OPERATION = "GET"


def fail(code: str) -> int:
    print(json.dumps({"result": "CAS_READ_BLOCKED", "code": code, "executed": False}))
    return 2


def main() -> int:
    path_value = os.environ.get("EWP_CAS_GRANT_FILE", "")
    if not path_value or not Path(path_value).is_absolute():
        return fail("cas_grant_file_missing")
    path = Path(path_value)
    try:
        raw = path.read_text(encoding="utf-8")
        receipt = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return fail("cas_grant_receipt_unreadable")
    if type(receipt) is not dict:
        return fail("cas_grant_receipt_invalid")

    # The receipt is metadata only. A token/private key must never be in it.
    forbidden = {"token", "access_token", "private_key", "jwt", "bearer"}
    if any(key in receipt for key in forbidden):
        return fail("cas_grant_secret_in_receipt")

    task_id = os.environ.get("EWP_TASK_ID", "")
    expected_sha = os.environ.get("EWP_EXPECTED_BASE_SHA", "")
    expected_host = os.environ.get("EWP_CAS_EXPECTED_HOST", HOST)
    expected_task = receipt.get("task_id")
    if (
        expected_host != HOST
        or receipt.get("host") != HOST
        or receipt.get("repository") != CAS_REPOSITORY
        or receipt.get("operation") != ALLOWED_OPERATION
        or receipt.get("environment") != "DEV"
        or receipt.get("task_id") != task_id
        or not TASK.fullmatch(task_id)
        or receipt.get("base_sha") != expected_sha
        or not SHA40.fullmatch(expected_sha)
        or receipt.get("credential_source") not in {"github_app", "oidc_broker"}
        or type(receipt.get("authorization_id")) is not str
        or not receipt.get("authorization_id")
        or receipt.get("issued_at") is not int
        or receipt.get("expires_at") is not int
        or receipt["expires_at"] <= receipt["issued_at"]
        or receipt["expires_at"] - receipt["issued_at"] > 300
        or receipt["expires_at"] <= int(time.time())
        or receipt.get("signature_verified") is not True
    ):
        return fail("cas_grant_binding_or_expiry_invalid")

    # The actual temporary credential remains in the protected broker/session;
    # this job receives only the broker's verified admission receipt.
    print(json.dumps({
        "result": "CAS_READ_ADMITTED",
        "authorization_id": receipt["authorization_id"],
        "repository": CAS_REPOSITORY,
        "operation": ALLOWED_OPERATION,
        "host": HOST,
        "task_id": expected_task,
        "expires_at": receipt["expires_at"],
        "executed": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
