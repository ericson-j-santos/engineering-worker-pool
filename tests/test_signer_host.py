import json
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import signer_host  # noqa: E402
from app.repair_admission import AdmissionBlocked  # noqa: E402

BASE = "a" * 40
INPUTS = {
    "repository": "ericson-j-santos/desktop-pc24x7-runtime",
    "issue": 75,
    "base_sha": BASE,
    "artifact_sha256": "b" * 64,
    "correlation_id": "corr-1",
    "idempotency_key": "todo75-1",
    "requester_id": "requester",
    "builder_id": "builder",
    "validator_id": "validator",
}


def _host(tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    for d in ("keys", "store", "public"):
        (tmp_path / d).mkdir()
    (tmp_path / "keys" / "signer.dpapi").write_bytes(b"blob")
    (tmp_path / "public" / "signer.pub.pem").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setattr(signer_host, "_dpapi_unprotect",
                        lambda blob: key.private_bytes(
                            serialization.Encoding.Raw,
                            serialization.PrivateFormat.Raw,
                            serialization.NoEncryption()))
    return key


def test_sign_once_publishes_only_public_evidence(tmp_path, monkeypatch):
    _host(tmp_path, monkeypatch)
    evidence = signer_host.sign_once(INPUTS, root=tmp_path,
                                     signer_id="signer-954")
    assert evidence["verification"] == "verified_with_public_key"
    assert evidence["correlation_id"] == "corr-1"
    assert len(evidence["receipt_sha256"]) == 64
    blob = json.dumps(evidence)
    assert "private" not in blob and "dpapi" not in blob


def test_replay_rejected(tmp_path, monkeypatch):
    _host(tmp_path, monkeypatch)
    signer_host.sign_once(INPUTS, root=tmp_path, signer_id="signer-954")
    with pytest.raises(AdmissionBlocked):
        signer_host.sign_once(INPUTS, root=tmp_path, signer_id="signer-954")


@pytest.mark.parametrize("mutate", [
    lambda i: {**i, "command": "rm -rf"},
    lambda i: {k: v for k, v in i.items() if k != "issue"},
    lambda i: {**i, "base_sha": "xyz"},
    lambda i: {**i, "builder_id": "validator"},
    lambda i: {**i, "issue": "75; drop"},
])
def test_out_of_contract_inputs_rejected(mutate):
    with pytest.raises(AdmissionBlocked):
        signer_host.build_request(mutate(INPUTS))


def test_ttl_above_five_minutes_rejected(tmp_path, monkeypatch):
    _host(tmp_path, monkeypatch)
    with pytest.raises(AdmissionBlocked):
        signer_host.sign_once(INPUTS, root=tmp_path,
                              signer_id="signer-954", ttl_seconds=301)


def test_missing_store_fails_closed(tmp_path, monkeypatch):
    _host(tmp_path, monkeypatch)
    (tmp_path / "store").rmdir()
    with pytest.raises(signer_host.SignerUnavailable):
        signer_host.sign_once(INPUTS, root=tmp_path, signer_id="signer-954")


def test_missing_key_fails_closed(tmp_path, monkeypatch):
    _host(tmp_path, monkeypatch)
    (tmp_path / "keys" / "signer.dpapi").unlink()
    with pytest.raises(signer_host.SignerUnavailable):
        signer_host.sign_once(INPUTS, root=tmp_path, signer_id="signer-954")


@pytest.mark.skipif(sys.platform == "win32", reason="DPAPI exists on host")
def test_dpapi_unavailable_off_host_fails_closed():
    with pytest.raises(signer_host.SignerUnavailable):
        signer_host._dpapi_unprotect(b"blob")
