"""Fail-closed admission regressions; all signing keys are test-only."""
import base64
import copy
import hashlib
import json

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import issue62_cas_read_admission as gate

NOW = 1800000000


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def raw_public(private):
    return private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def sign(payload, private, domain=gate.DOMAIN):
    return gate.canonical({
        "payload": payload, "signature": b64(private.sign(domain + gate.canonical(payload)))
    })


@pytest.fixture
def sample():
    private = Ed25519PrivateKey.generate()
    public = raw_public(private)
    facts = {
        **gate.FIXED, "base_sha": "a"*40, "source_sha": "b"*40, "rules_sha": "c"*40,
        "authorization_sha256": "a"*64, "grants_sha256": "b"*64, "cost_sha256": "c"*64,
        "challenge": "d"*64, "public_key_sha256": hashlib.sha256(public).hexdigest(),
        "authorization_id": "fixture-auth", "grant_principal_id": "fixture-app",
        "actor_id": "12345", "environment_name": "fixture-dev", "environment_id": "54321",
        "run_id": "100", "run_attempt": "1", "session_id": "fixture-session",
        "signer_id": "fixture-signer", "reader_id": "fixture-reader",
        "validator_id": "fixture-validator", "lease_fence": 1,
        "lease_expires_at": NOW+200, "not_after": NOW+250, "grant_expires_at": NOW+250,
        "actor": "fixture-bot", "subject": f"repo:{gate.REPOSITORY}:environment:fixture-dev",
        "credential_source": "github_app",
    }
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch", "EWP_TASK_ID": "cwp-7adbaece489e11c02ac7b657",
        "EWP_EXPECTED_BASE_SHA": "a"*40, "EWP_CHECKED_OUT_SHA": "b"*40,
        "GITHUB_RUN_ID": "100", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_ACTOR": "fixture-bot",
        "GITHUB_ACTOR_ID": "12345", "EWP_CAS_EXPECTED_HOST": "DESKTOP-PDQK954",
    }
    return private, public, {"facts": facts, "issued_at": NOW, "expires_at": NOW+200}, env


def test_accepts_signature_and_preserves_result_shape(sample):
    private, public, payload, env = sample
    assert gate.validate(sign(payload, private), public, env, NOW) == {
        "result": "CAS_READ_ADMITTED", "authorization_id": "fixture-auth",
        "repository": "ericson-j-santos/engineering-artifacts-cas", "operation": "GET",
        "task_id": "cwp-7adbaece489e11c02ac7b657", "host": "DESKTOP-PDQK954",
        "expires_at": NOW+200, "executed": False,
    }


@pytest.mark.parametrize(("field", "value"), [
    ("method", "PUT"), ("contents_permission", "write"), ("metadata_permission", "write"),
    ("repository", "other/repo"), ("issue", 63), ("environment", "PROD"),
    ("host", "OTHER-HOST"), ("source_sha", "d"*40), ("base_sha", "d"*40),
    ("run_id", "101"), ("run_attempt", "2"), ("actor_id", "60470500"),
    ("validator_id", "fixture-signer"), ("credential_source", "bearer"), ("lease_fence", True),
    ("lease_expires_at", NOW+20), ("grant_expires_at", NOW+20), ("not_after", NOW+20),
    ("cost_incremental_brl", 1), ("subject", "repo:other/repo:environment:fixture-dev"),
    ("public_key_sha256", "f"*64), ("token", "never-print"),
])
def test_refuses_wrong_scope_even_if_signed(sample, field, value):
    private, public, payload, env = sample
    payload["facts"][field] = value
    with pytest.raises(ValueError):
        gate.validate(sign(payload, private), public, env, NOW)


@pytest.mark.parametrize(("issued", "expiry"), [
    (NOW+1, NOW+200), (NOW-100, NOW), (NOW-200, NOW+200), (True, NOW+200),
])
def test_refuses_invalid_lifetime(sample, issued, expiry):
    private, public, payload, env = sample
    payload.update(issued_at=issued, expires_at=expiry)
    with pytest.raises(ValueError):
        gate.validate(sign(payload, private), public, env, NOW)


def test_refuses_forged_receipt_or_self_assertion(sample):
    private, public, payload, env = sample
    with pytest.raises(InvalidSignature):
        gate.validate(sign(payload, Ed25519PrivateKey.generate()), public, env, NOW)
    with pytest.raises(InvalidSignature):
        gate.validate(sign(payload, private, b"other-domain"), public, env, NOW)
    with pytest.raises(ValueError):
        gate.validate(sign(payload, private), raw_public(Ed25519PrivateKey.generate()), env, NOW)
    with pytest.raises(ValueError):
        gate.validate(b'{"signature_verified":true}', public, env, NOW)
    receipt = json.loads(sign(payload, private))
    receipt["payload"]["facts"]["challenge"] = "e"*64
    with pytest.raises(InvalidSignature):
        gate.validate(gate.canonical(receipt), public, env, NOW)


def test_refuses_duplicate_fields_and_oversized_input(sample):
    private, public, payload, env = sample
    raw = sign(payload, private)
    with pytest.raises(ValueError):
        gate.validate(raw.replace(b'"method":"GET"', b'"method":"PUT","method":"GET"'),
                      public, env, NOW)
    with pytest.raises(ValueError):
        gate.validate(b" " * gate.LIMIT + raw, public, env, NOW)


@pytest.mark.parametrize(("variable", "value"), [
    ("GITHUB_RUN_ID", "101"), ("GITHUB_RUN_ATTEMPT", "2"), ("EWP_CHECKED_OUT_SHA", "e"*40),
    ("GITHUB_EVENT_NAME", "repository_dispatch"), ("EWP_CAS_EXPECTED_HOST", ""),
])
def test_receipt_cannot_admit_a_different_run(sample, variable, value):
    private, public, payload, env = sample
    with pytest.raises(ValueError):
        gate.validate(sign(payload, private), public, {**env, variable: value}, NOW)


def test_cli_fails_closed_without_independent_trust_key(sample, tmp_path, monkeypatch, capsys):
    private, public, payload, env = sample
    path = tmp_path / "receipt.json"
    path.write_bytes(sign(payload, private))
    for variable, value in env.items():
        monkeypatch.setenv(variable, value)
    monkeypatch.setenv("EWP_CAS_GRANT_FILE", str(path))
    monkeypatch.delenv("EWP_CAS_SIGNER_PUBLIC_KEY_B64", raising=False)
    assert gate.main() == 2
    assert json.loads(capsys.readouterr().out)["code"] == "cas_grant_trust_key_invalid"
    monkeypatch.setenv("EWP_CAS_SIGNER_PUBLIC_KEY_B64", b64(public))
    monkeypatch.setattr(gate.time, "time", lambda: NOW)
    assert gate.main() == 0
    assert json.loads(capsys.readouterr().out)["executed"] is False
    altered = copy.deepcopy(payload)
    altered["facts"]["private_key"] = "fixture-never-log"
    path.write_bytes(sign(altered, private))
    assert gate.main() == 2
    assert "fixture-never-log" not in capsys.readouterr().out
