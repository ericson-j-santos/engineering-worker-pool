"""Host-side signer entrypoint for the 954 runner (phase 1, Ed25519+DPAPI).

Runs only on the host, under the dedicated signer service account. The
private key exists solely as a DPAPI blob (CurrentUser scope of that
account) outside the repository; it is decrypted in memory, used once to
admit one typed repair request, and never printed, logged or written.
Only public evidence leaves the process: the signed receipt, its hash,
the correlation_id and the public-key verification result.

Fail closed: no DPAPI, no key blob, no durable store, TTL above five
minutes or any request outside the typed contract stops the process
without emitting a receipt. Phase 2 migrates signing to ECDSA P-256 in
the TPM; this entrypoint then swaps the key loader, not the contract.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

from app.repair_admission import (
    AdmissionBlocked, FileReceiptStore, MAX_TTL, OPERATION,
    admit_repair, validate_request, verify_receipt,
)

# Additional entropy bound to the DPAPI blob; not a secret by itself, the
# protection is the signer account's logon credential on this machine.
DPAPI_ENTROPY = b"reqsys-repair-signer-954:v1"
DEFAULT_ROOT = Path(r"C:\ProgramData\ReqSysSigner")


class SignerUnavailable(Exception):
    """Stable fail-closed error code; never carries key material."""


def _dpapi_unprotect(blob: bytes) -> bytes:
    """Decrypt a DPAPI CurrentUser blob; Windows host only."""
    if sys.platform != "win32":
        raise SignerUnavailable("signer_dpapi_unavailable")
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_byte))]

    def _blob(data: bytes) -> DataBlob:
        buf = ctypes.create_string_buffer(data, len(data))
        return DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))

    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    src, entropy, out = _blob(blob), _blob(DPAPI_ENTROPY), DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(src), None, ctypes.byref(entropy), None, None, 0,
        ctypes.byref(out))
    if not ok:
        raise SignerUnavailable("signer_key_unprotect_failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def load_private_key(root: Path) -> Ed25519PrivateKey:
    blob_path = root / "keys" / "signer.dpapi"
    try:
        blob = blob_path.read_bytes()
    except OSError:
        raise SignerUnavailable("signer_key_unavailable") from None
    raw = _dpapi_unprotect(blob)
    if len(raw) != 32:
        raise SignerUnavailable("signer_key_invalid")
    return Ed25519PrivateKey.from_private_bytes(raw)


def load_public_key(root: Path) -> Ed25519PublicKey:
    pem_path = root / "public" / "signer.pub.pem"
    try:
        key = serialization.load_pem_public_key(pem_path.read_bytes())
    except (OSError, ValueError):
        raise SignerUnavailable("signer_public_key_unavailable") from None
    if not isinstance(key, Ed25519PublicKey):
        raise SignerUnavailable("signer_public_key_invalid")
    return key


def build_request(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Typed dispatch inputs only; free text and extra fields rejected."""
    fields = {"repository", "issue", "base_sha", "artifact_sha256",
              "correlation_id", "idempotency_key", "requester_id",
              "builder_id", "validator_id"}
    if set(inputs) != fields:
        raise AdmissionBlocked("repair_request_fields_invalid")
    request = {"operation": OPERATION, "environment": "DEV", **inputs}
    return validate_request(request, expected_base_sha=inputs["base_sha"])


def public_evidence(receipt: Mapping[str, Any], *, verified: bool) -> dict[str, Any]:
    """Everything published; contains no key material by construction."""
    canonical = json.dumps(receipt, sort_keys=True,
                           separators=(",", ":")).encode()
    return {
        "receipt": dict(receipt),
        "receipt_sha256": hashlib.sha256(canonical).hexdigest(),
        "correlation_id": receipt["correlation_id"],
        "verification": "verified_with_public_key" if verified else "failed",
    }


def sign_once(inputs: Mapping[str, Any], *, root: Path, signer_id: str,
              ttl_seconds: int = 300) -> dict[str, Any]:
    if not (0 < ttl_seconds <= MAX_TTL.total_seconds()):
        raise AdmissionBlocked("repair_ttl_invalid")
    request = build_request(inputs)
    store_dir = root / "store"
    if not store_dir.is_dir():
        raise SignerUnavailable("signer_store_unavailable")
    private_key = load_private_key(root)
    receipt = admit_repair(
        request, expected_base_sha=request["base_sha"],
        signer_id=signer_id, private_key=private_key,
        store=FileReceiptStore(store_dir),
        ttl=timedelta(seconds=ttl_seconds))
    verify_receipt(
        receipt, public_key=load_public_key(root),
        expected_base_sha=request["base_sha"],
        expected_artifact_sha256=request["artifact_sha256"])
    return public_evidence(receipt, verified=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request-json", required=True,
                        help="path to typed request inputs (JSON object)")
    parser.add_argument("--evidence-out", required=True)
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--signer-id", default="signer-954")
    parser.add_argument("--ttl-seconds", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        inputs = json.loads(Path(args.request_json).read_text())
        if not isinstance(inputs, dict):
            raise AdmissionBlocked("repair_request_not_object")
        evidence = sign_once(inputs, root=Path(args.root),
                             signer_id=args.signer_id,
                             ttl_seconds=args.ttl_seconds)
    except (AdmissionBlocked, SignerUnavailable) as exc:
        print(f"signer_blocked:{exc}", file=sys.stderr)
        return 2
    Path(args.evidence_out).write_text(
        json.dumps(evidence, indent=2, sort_keys=True))
    print(f"receipt_issued:{evidence['correlation_id']}:"
          f"{evidence['receipt_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
