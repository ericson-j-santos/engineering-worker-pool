"""Verify the original Issue 62 broker receipt; never load a CAS credential."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
RUN = re.compile(r"[1-9][0-9]{0,19}")
ACTOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,99}(?:\[bot\])?")
REPOSITORY = "ericson-j-santos/engineering-worker-pool"
DOMAIN = b"EWP62-CAS-READ-V1\x00"
LIMIT = 16384

# Field set and fixed scope from the original continuity-identity broker.
FIXED = {
    "schema": "ewp62-cas-read-v1",
    "action": "issue62-cas-read-admission",
    "role": "ewp62_cas_read_authorization",
    "repository": "ericson-j-santos/engineering-artifacts-cas",
    "method": "GET",
    "contents_permission": "read",
    "metadata_permission": "read",
    "environment": "DEV",
    "issue": 62,
    "todo": "TODO-69",
    "correlation_id": "issue62-next-action-20261115",
    "idempotency_key": "cbbedb99a05e6f4757bcca1a0e4dd7b4d88b46b1b8e693d71a2854e9fc3b5035",
    "host": "DESKTOP-PDQK954",
    "task_id": "cwp-7adbaece489e11c02ac7b657",
    "cost_incremental_brl": 0,
}
SHAS = ("base_sha", "source_sha", "rules_sha")
HASHES = ("authorization_sha256", "grants_sha256", "cost_sha256", "challenge", "public_key_sha256")
IDS = ("authorization_id", "grant_principal_id", "actor_id", "environment_name",
       "environment_id", "run_id", "run_attempt", "session_id", "signer_id", "reader_id",
       "validator_id")
TIMES = ("lease_fence", "lease_expires_at", "not_after", "grant_expires_at")
FIELDS = set(FIXED) | set(SHAS + HASHES + IDS + TIMES + ("actor", "subject", "credential_source"))


def matches(pattern: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def exact(value: object, fields: set[str]) -> bool:
    return type(value) is dict and value.keys() == fields


def positive_int(value: object) -> bool:
    return type(value) is int and 0 < value <= (1 << 53) - 1


def require(condition: bool) -> None:
    if not condition:
        raise ValueError("invalid receipt")


def unique_object(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def decode_b64(value: object, length: int) -> bytes:
    require(isinstance(value, str) and len(value) == 4 * ((length + 2) // 3))
    decoded = base64.b64decode(value, validate=True)
    require(len(decoded) == length and base64.b64encode(decoded).decode("ascii") == value)
    return decoded


def validate(raw: bytes, public_key: bytes, env: os._Environ, now: int) -> dict:
    require(0 < len(raw) <= LIMIT)
    envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    require(exact(envelope, {"payload", "signature"}))
    payload = envelope["payload"]
    require(exact(payload, {"facts", "issued_at", "expires_at"}))
    facts = payload["facts"]
    require(exact(facts, FIELDS))
    require(all(type(facts[k]) is type(v) and facts[k] == v for k, v in FIXED.items()))
    require(all(matches(SHA, facts[k]) for k in SHAS))
    require(all(matches(DIGEST, facts[k]) for k in HASHES))
    require(all(matches(IDENTITY, facts[k]) for k in IDS))
    require(all(positive_int(facts[k]) for k in TIMES))
    require(matches(ACTOR, facts["actor"]))
    require(facts["credential_source"] in ("github_app", "oidc_broker"))
    require(all(matches(RUN, facts[k]) for k in ("actor_id", "environment_id", "run_id")))
    require(facts["run_attempt"] == "1")
    identities = {facts[k].lower() for k in ("actor", "actor_id", "grant_principal_id",
                                             "signer_id", "reader_id", "validator_id")}
    require(len(identities) == 6 and not identities & {"ericson-j-santos", "60470500"})
    name = facts["environment_name"]
    require(re.search(r"(?:^|-)dev$", name, re.IGNORECASE) is not None)
    require(facts["subject"] in (
        f"repo:{REPOSITORY}:environment:{name}",
        f"repo:ericson-j-santos@60470500/engineering-worker-pool@1384155635:environment:{name}",
    ))
    require(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch")
    for field, variable in (
        ("task_id", "EWP_TASK_ID"), ("base_sha", "EWP_EXPECTED_BASE_SHA"),
        ("source_sha", "EWP_CHECKED_OUT_SHA"), ("run_id", "GITHUB_RUN_ID"),
        ("run_attempt", "GITHUB_RUN_ATTEMPT"), ("actor", "GITHUB_ACTOR"),
        ("actor_id", "GITHUB_ACTOR_ID"), ("host", "EWP_CAS_EXPECTED_HOST"),
    ):
        require(facts[field] == env.get(variable))
    issued, expiry = payload["issued_at"], payload["expires_at"]
    require(positive_int(issued) and positive_int(expiry))
    require(issued <= now < expiry <= min(
        issued + 300, facts["lease_expires_at"], facts["not_after"], facts["grant_expires_at"]
    ))
    require(facts["public_key_sha256"] == hashlib.sha256(public_key).hexdigest())
    Ed25519PublicKey.from_public_bytes(public_key).verify(
        decode_b64(envelope["signature"], 64), DOMAIN + canonical(payload)
    )
    return {
        "result": "CAS_READ_ADMITTED", "authorization_id": facts["authorization_id"],
        "repository": facts["repository"], "operation": facts["method"],
        "host": facts["host"], "task_id": facts["task_id"], "expires_at": expiry,
        "executed": False,
    }


def fail(code: str) -> int:
    print(json.dumps({"result": "CAS_READ_BLOCKED", "code": code, "executed": False}))
    return 2


def main() -> int:
    path = Path(os.environ.get("EWP_CAS_GRANT_FILE", ""))
    if not path.is_absolute():
        return fail("cas_grant_file_missing")
    try:
        # Independently provisioned public key; never taken from the receipt.
        key = decode_b64(os.environ.get("EWP_CAS_SIGNER_PUBLIC_KEY_B64"), 32)
    except (ValueError, binascii.Error):
        return fail("cas_grant_trust_key_invalid")
    try:
        with path.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
        result = validate(raw, key, os.environ, int(time.time()))
    except (OSError, ValueError, InvalidSignature, RecursionError):
        return fail("cas_grant_receipt_unverified")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
