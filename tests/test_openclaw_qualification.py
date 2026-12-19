"""Qualificação DEV do OpenClaw: prova fora do host.

Cobre o validador tipado do Gateway (incluindo o bloqueio de operação
não autorizada) e o contrato estático do instalador, do manifesto e do
contrato de isolamento do OpenHands.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.openclaw_gateway_request import (  # noqa: E402
    REQUESTER_IDENTITY,
    BlockedRequest,
    validate_gateway_request,
)

SCRIPT = (ROOT / "scripts" / "954" / "install-agent.ps1").read_text(encoding="utf-8")
MANIFEST = json.loads(
    (ROOT / "agent" / "openclaw-qualification.json").read_text(encoding="utf-8")
)
OPENHANDS = (ROOT / "docs" / "openhands-hyperv-isolation.md").read_text(encoding="utf-8")
SPEC = (ROOT / ".sdd" / "specs" / "openclaw-qualification.requirements.md").read_text(
    encoding="utf-8"
)


def valid_payload(**overrides):
    payload = {
        "operation": "repair.request.v1",
        "repository": "ericson-j-santos/engineering-worker-pool",
        "issue": 75,
        "base_sha": "a" * 40,
        "artifact_sha256": "b" * 64,
        "environment": "DEV",
        "correlation_id": "corr-1",
        "idempotency_key": "idem-1",
        "requester_id": REQUESTER_IDENTITY,
        "builder_id": "builder-dev",
        "validator_id": "validator-dev",
        "cost_brl": 0,
    }
    payload.update(overrides)
    return payload


def test_valid_request_waits_for_authorization_and_never_executes():
    result = validate_gateway_request(valid_payload())
    assert result["status"] == "AGUARDANDO_AUTORIZACAO"
    assert result["execution_authorized"] is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"operation": "shell.exec.v1"},
        {"operation": "repair.apply.v1"},
        {"environment": "PROD"},
        {"cost_brl": 10},
        {"requester_id": "admin"},
        {"builder_id": REQUESTER_IDENTITY},
        {"validator_id": "builder-dev"},
        {"base_sha": "curto"},
        {"artifact_sha256": "xyz"},
        {"issue": 0},
    ],
)
def test_unauthorized_or_invalid_request_is_blocked(overrides):
    with pytest.raises(BlockedRequest):
        validate_gateway_request(valid_payload(**overrides))


def test_free_text_command_and_unknown_fields_are_blocked():
    with pytest.raises(BlockedRequest):
        validate_gateway_request(valid_payload(command="rm -rf /"))
    payload = valid_payload()
    payload["extra"] = True
    with pytest.raises(BlockedRequest):
        validate_gateway_request(payload)
    payload = valid_payload()
    del payload["correlation_id"]
    with pytest.raises(BlockedRequest):
        validate_gateway_request(payload)


def test_installer_pins_version_and_aborts_on_divergence():
    assert '"2026.12.15"' in SCRIPT
    assert 'npm install -g "openclaw@$VersaoOpenClaw"' in SCRIPT
    assert "npm install -g openclaw\n" not in SCRIPT
    assert "difere da fixada" in SCRIPT


def test_installer_disables_execution_and_fixes_identity():
    assert "config set tools.execution.enabled false" in SCRIPT
    assert "config set sandbox.enabled true" in SCRIPT
    assert "config set model.provider ollama" in SCRIPT
    assert "openclaw-requester-dev" in SCRIPT
    assert "api.openai.com" not in SCRIPT
    assert "api.anthropic.com" not in SCRIPT


def test_manifest_records_qualification_limits():
    assert MANIFEST["version_pinned"] == "2026.12.15"
    assert MANIFEST["execution_tools_enabled"] is False
    assert MANIFEST["sandbox_enabled"] is True
    assert MANIFEST["docker"] is False
    assert MANIFEST["cost_brl"] == 0
    assert MANIFEST["model"]["local_only"] is True
    assert MANIFEST["gateway"]["new_control_plane"] is False
    assert MANIFEST["gateway"]["new_queue"] is False
    assert MANIFEST["acceptance"]["operational_proven"] == "0/10"


def test_openhands_is_specified_not_implemented():
    assert "não implementado" in OPENHANDS
    assert "Hyper-V" in OPENHANDS
    assert "Sem Docker" in OPENHANDS
    assert "0/10" in SPEC
