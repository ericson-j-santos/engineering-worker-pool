"""Typed repair admission with a signed, fresh, single-use receipt.

This is the missing link between an authorized, versioned repair artifact
and the existing fenced Worker Pool: the protected signer is bound to one
typed operation (`repair.apply.v1`) and emits a verifiable receipt. Without
a fresh receipt, execution fails closed. The signing key is injected by the
protected environment at runtime; it never lives in Git, logs or requests.
This module does not dispatch Builder/Validator, merge, or deploy.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Protocol

OPERATION = "repair.apply.v1"
POLICY = "repair-admission-v1:max_in_flight=1,fencing_required,single_use,cost_zero"
MAX_TTL = timedelta(days=7)
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_FIELDS = {"operation", "repository", "issue", "base_sha", "artifact_sha256",
           "environment", "correlation_id", "idempotency_key",
           "requester_id", "builder_id", "validator_id"}


class AdmissionBlocked(Exception):
    """Fail-closed admission rejection; message is a stable error code."""


def _require(cond: bool, code: str) -> None:
    if not cond:
        raise AdmissionBlocked(code)


class ReceiptStore(Protocol):
    """Durable reservation/replay store supplied by the controller host."""

    def reserve(self, idempotency_key: str, receipt_id: str) -> bool:
        """Atomically reserve; False means replay or concurrent holder."""
        ...


class InMemoryReceiptStore:
    """Reference store for tests/local proof; production uses durable CAS."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, str] = {}

    def reserve(self, idempotency_key: str, receipt_id: str) -> bool:
        with self._lock:
            if idempotency_key in self._held:
                return False
            self._held[idempotency_key] = receipt_id
            return True


def validate_request(request: Mapping[str, Any], *, expected_base_sha: str) -> dict[str, Any]:
    """Reject free text, unknown fields, divergent SHA and weak identity."""
    _require(type(request) is dict, "repair_request_not_object")
    _require(set(request) == _FIELDS, "repair_request_fields_invalid")
    _require(request["operation"] == OPERATION, "repair_operation_not_admitted")
    _require(type(request["repository"]) is str
             and bool(_REPO.match(request["repository"])), "repair_repository_invalid")
    _require(type(request["issue"]) is int and request["issue"] > 0, "repair_issue_invalid")
    _require(type(request["base_sha"]) is str
             and bool(_SHA40.match(request["base_sha"])), "repair_base_sha_invalid")
    _require(request["base_sha"] == expected_base_sha, "repair_base_sha_divergent")
    _require(type(request["artifact_sha256"]) is str
             and bool(_SHA256.match(request["artifact_sha256"])), "repair_artifact_hash_invalid")
    _require(request["environment"] == "DEV", "repair_environment_not_dev")
    for field in ("correlation_id", "idempotency_key", "requester_id",
                  "builder_id", "validator_id"):
        _require(type(request[field]) is str and 0 < len(request[field]) <= 128
                 and request[field].strip() == request[field],
                 f"repair_{field}_invalid")
    ids = {request["requester_id"], request["builder_id"], request["validator_id"]}
    _require(len(ids) == 3, "repair_identities_not_segregated")
    return dict(request)


def _canonical(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def admit_repair(request: Mapping[str, Any], *, expected_base_sha: str,
                 signer_id: str, signing_key: bytes, store: ReceiptStore,
                 now: datetime | None = None,
                 ttl: timedelta = timedelta(minutes=15)) -> dict[str, Any]:
    """Admit one typed repair and return its signed receipt (no dispatch)."""
    _require(type(signing_key) is bytes and len(signing_key) >= 32,
             "repair_signer_key_unavailable")
    _require(type(signer_id) is str and bool(signer_id), "repair_signer_invalid")
    _require(timedelta(0) < ttl <= MAX_TTL, "repair_ttl_invalid")
    clock = now or datetime.now(timezone.utc)
    _require(clock.tzinfo is not None, "repair_clock_invalid")
    req = validate_request(request, expected_base_sha=expected_base_sha)
    _require(signer_id not in {req["requester_id"], req["builder_id"],
                               req["validator_id"]},
             "repair_signer_not_segregated")
    receipt_id = hashlib.sha256(
        _canonical({**req, "signer_id": signer_id})).hexdigest()
    _require(store.reserve(req["idempotency_key"], receipt_id),
             "repair_replay_or_concurrent")
    body = {
        "receipt_id": receipt_id, "operation": OPERATION,
        "repository": req["repository"], "issue": req["issue"],
        "base_sha": req["base_sha"], "artifact_sha256": req["artifact_sha256"],
        "environment": req["environment"],
        "correlation_id": req["correlation_id"],
        "idempotency_key": req["idempotency_key"],
        "requester_id": req["requester_id"], "builder_id": req["builder_id"],
        "validator_id": req["validator_id"], "signer_id": signer_id,
        "policy": POLICY, "max_in_flight": 1, "fencing_required": True,
        "single_use": True, "cost_zero": True,
        "issued_at": clock.isoformat(),
        "expires_at": (clock + ttl).isoformat(),
        "builder_started": False, "validator_completed": False,
    }
    body["signature"] = hmac.new(signing_key, _canonical(body),
                                 hashlib.sha256).hexdigest()
    return body


def verify_receipt(receipt: Mapping[str, Any], *, signing_key: bytes,
                   expected_base_sha: str, expected_artifact_sha256: str,
                   now: datetime | None = None) -> dict[str, Any]:
    """Verify signature, binding and freshness; fail closed otherwise."""
    _require(type(receipt) is dict and type(receipt.get("signature")) is str,
             "repair_receipt_invalid")
    body = {k: v for k, v in receipt.items() if k != "signature"}
    expected = hmac.new(signing_key, _canonical(body), hashlib.sha256).hexdigest()
    _require(hmac.compare_digest(expected, receipt["signature"]),
             "repair_receipt_signature_invalid")
    _require(body.get("operation") == OPERATION
             and body.get("environment") == "DEV"
             and body.get("base_sha") == expected_base_sha
             and body.get("artifact_sha256") == expected_artifact_sha256
             and body.get("fencing_required") is True
             and body.get("single_use") is True,
             "repair_receipt_binding_invalid")
    clock = now or datetime.now(timezone.utc)
    try:
        expires = datetime.fromisoformat(body["expires_at"])
    except (KeyError, TypeError, ValueError):
        raise AdmissionBlocked("repair_receipt_expiry_invalid") from None
    _require(expires.tzinfo is not None and clock < expires,
             "repair_receipt_expired")
    return body
