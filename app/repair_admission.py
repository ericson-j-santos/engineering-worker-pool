"""Typed repair admission with an asymmetrically signed, fresh receipt.

The protected signer on the host holds the private key; verifiers only
ever receive the public key, so verification cannot forge a receipt. Two
algorithms are admitted, declared in the signed receipt body: Ed25519 for
the pilot phase (private key protected by DPAPI on the host, residual
limit declared) and ECDSA P-256 with SHA-256 for the target phase (private
key non-exportable in the host TPM). Unknown algorithms, and any mismatch
between the declared algorithm and the key presented, fail closed.
Reservations live in a durable on-disk store outside the repository, so
replay stays rejected across restarts and processes. Receipts live at most
five minutes. Without a fresh receipt, execution fails closed. No key
material lives in Git, logs or requests; this module does not dispatch
Builder/Validator, merge, or deploy.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)

ALG_ED25519 = "ed25519"
ALG_ECDSA_P256 = "ecdsa-p256-sha256"

OPERATION = "repair.apply.v1"
POLICY = "repair-admission-v2:max_in_flight=1,fencing_required,single_use,cost_zero,ttl_max_300s"
MAX_TTL = timedelta(minutes=5)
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

    def reserve(self, idempotency_key: str, correlation_id: str,
                receipt_id: str) -> bool:
        """Atomically reserve; False means replay or concurrent holder."""
        ...


class FileReceiptStore:
    """Durable store: one atomically created record per idempotency key.

    Records live in a host directory outside any repository. Creation uses
    O_CREAT|O_EXCL, so exactly one process wins a key, and the record is
    fsynced and read back before admission proceeds. A restart therefore
    still rejects replay of the same key.
    """

    def __init__(self, directory: str | Path) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, idempotency_key: str) -> Path:
        name = hashlib.sha256(idempotency_key.encode()).hexdigest()
        return self._dir / f"{name}.json"

    def reserve(self, idempotency_key: str, correlation_id: str,
                receipt_id: str) -> bool:
        record = {"idempotency_key": idempotency_key,
                  "correlation_id": correlation_id, "receipt_id": receipt_id}
        payload = json.dumps(record, sort_keys=True).encode()
        path = self._path(idempotency_key)
        with self._lock:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                return False
            try:
                os.write(fd, payload)
                os.fsync(fd)
            finally:
                os.close(fd)
            dir_fd = os.open(self._dir, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        # Readback: the durable record must match what was reserved.
        try:
            stored = json.loads(path.read_bytes())
        except (OSError, ValueError):
            return False
        return stored == record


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


def _signer_algorithm(private_key: Any) -> str:
    if isinstance(private_key, Ed25519PrivateKey):
        return ALG_ED25519
    if isinstance(private_key, ec.EllipticCurvePrivateKey) \
            and isinstance(private_key.curve, ec.SECP256R1):
        return ALG_ECDSA_P256
    raise AdmissionBlocked("repair_signer_key_unavailable")


def _verifier_algorithm(public_key: Any) -> str:
    if isinstance(public_key, Ed25519PublicKey):
        return ALG_ED25519
    if isinstance(public_key, ec.EllipticCurvePublicKey) \
            and isinstance(public_key.curve, ec.SECP256R1):
        return ALG_ECDSA_P256
    raise AdmissionBlocked("repair_verifier_key_invalid")


def _sign(private_key: Any, algorithm: str, payload: bytes) -> bytes:
    if algorithm == ALG_ED25519:
        return private_key.sign(payload)
    return private_key.sign(payload, ec.ECDSA(hashes.SHA256()))


def _verify(public_key: Any, algorithm: str, signature: bytes,
            payload: bytes) -> None:
    if algorithm == ALG_ED25519:
        public_key.verify(signature, payload)
    else:
        public_key.verify(signature, payload, ec.ECDSA(hashes.SHA256()))


def admit_repair(request: Mapping[str, Any], *, expected_base_sha: str,
                 signer_id: str, private_key: Any,
                 store: ReceiptStore, now: datetime | None = None,
                 ttl: timedelta = MAX_TTL) -> dict[str, Any]:
    """Admit one typed repair and return its signed receipt (no dispatch).

    Only the protected signer calls this, with the private key that never
    leaves the host. A public key cannot sign and is rejected here.
    """
    algorithm = _signer_algorithm(private_key)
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
    _require(store.reserve(req["idempotency_key"], req["correlation_id"],
                           receipt_id),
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
        "signature_algorithm": algorithm,
        "policy": POLICY, "max_in_flight": 1, "fencing_required": True,
        "single_use": True, "cost_zero": True,
        "issued_at": clock.isoformat(),
        "expires_at": (clock + ttl).isoformat(),
        "builder_started": False, "validator_completed": False,
    }
    body["signature"] = base64.b64encode(
        _sign(private_key, algorithm, _canonical(body))).decode()
    return body


def verify_receipt(receipt: Mapping[str, Any], *,
                   public_key: Any,
                   expected_base_sha: str, expected_artifact_sha256: str,
                   now: datetime | None = None) -> dict[str, Any]:
    """Verify with the public key only; fail closed otherwise."""
    key_algorithm = _verifier_algorithm(public_key)
    _require(type(receipt) is dict and type(receipt.get("signature")) is str,
             "repair_receipt_invalid")
    body = {k: v for k, v in receipt.items() if k != "signature"}
    _require(body.get("signature_algorithm") in (ALG_ED25519, ALG_ECDSA_P256),
             "repair_receipt_algorithm_unknown")
    _require(body["signature_algorithm"] == key_algorithm,
             "repair_receipt_algorithm_mismatch")
    try:
        signature = base64.b64decode(receipt["signature"], validate=True)
        _verify(public_key, key_algorithm, signature, _canonical(body))
    except (ValueError, InvalidSignature):
        raise AdmissionBlocked("repair_receipt_signature_invalid") from None
    _require(body.get("operation") == OPERATION
             and body.get("environment") == "DEV"
             and body.get("base_sha") == expected_base_sha
             and body.get("artifact_sha256") == expected_artifact_sha256
             and body.get("fencing_required") is True
             and body.get("single_use") is True,
             "repair_receipt_binding_invalid")
    clock = now or datetime.now(timezone.utc)
    try:
        issued = datetime.fromisoformat(body["issued_at"])
        expires = datetime.fromisoformat(body["expires_at"])
    except (KeyError, TypeError, ValueError):
        raise AdmissionBlocked("repair_receipt_expiry_invalid") from None
    _require(issued.tzinfo is not None and expires.tzinfo is not None
             and timedelta(0) < expires - issued <= MAX_TTL,
             "repair_receipt_ttl_invalid")
    _require(clock < expires, "repair_receipt_expired")
    return body
