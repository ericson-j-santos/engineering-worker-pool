"""Contract tests for the segregated-identity provisioning on the 954.

These prove the declared design (identity mapping, ACL matrix, denials,
idempotency, no secret output). Effective ACLs, DPAPI and scheduled
tasks are only proven on the real Windows host; see
docs/runbook-todo75-954.md.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = (ROOT / "scripts/954/install-signer.ps1").read_text()
RUNBOOK = (ROOT / "docs/runbook-todo75-954.md").read_text()
TEMPLATE = json.loads(
    (ROOT / "docs/todo75-receipt-request.template.json").read_text())


def test_approved_identity_mapping_declared():
    for logical, account in [
            ("signer-954", "ReqSysSigner"),
            ("builder-954", "ReqSysBuilder"),
            ("validator-954", "ReqSysValidator")]:
        assert logical in INSTALLER and account in INSTALLER
        assert logical in RUNBOOK and account in RUNBOOK
    assert "requester-todo-global" in INSTALLER
    assert TEMPLATE["requester_id"] == "requester-todo-global"
    assert TEMPLATE["builder_id"] == "builder-954"
    assert TEMPLATE["validator_id"] == "validator-954"
    ids = {TEMPLATE["requester_id"], TEMPLATE["builder_id"],
           TEMPLATE["validator_id"]}
    assert len(ids) == 3 and "signer-954" not in ids


def test_no_broad_group_grants():
    # The previous inbox/outbox/public grant to BUILTIN\Users would let
    # Builder and Validator read what segregation must deny them.
    assert '"BUILTIN\\Users", $' not in INSTALLER
    assert 'Rule "BUILTIN\\Users"' not in INSTALLER
    assert "installer_acl_unexpected_rule" in INSTALLER


def test_acl_matrix_denies_builder_and_validator():
    for path in ("$Root\\keys", "$Root\\store",
                 "$Root\\dev-isolated\\reservations", "$Root\\inbox"):
        block = INSTALLER.split(f'Path = "{path}"', 1)[1].split("},", 1)[0]
        assert 'Rule $BuilderSid "FullControl"' in block
        assert 'Rule $ValidatorSid "FullControl"' in block
    # Builder also denied the public key; validator may read only it.
    public = INSTALLER.split('Path = "$Root\\public"', 1)[1].split("},", 1)[0]
    assert 'Rule $BuilderSid "FullControl"' in public
    assert 'Rule $ValidatorSid "ReadAndExecute"' in public
    # Each segregated root denies the other identities and the runner.
    builder = INSTALLER.split("Path = $BuilderRoot\n", 1)[1].split("},", 1)[0]
    for denied in ("$ValidatorSid", "$SignerSid", "$runnerSid"):
        assert f'Rule {denied} "FullControl"' in builder
    validator = INSTALLER.split("Path = $ValidatorRoot\n", 1)[1].split("},", 1)[0]
    for denied in ("$BuilderSid", "$SignerSid", "$runnerSid"):
        assert f'Rule {denied} "FullControl"' in validator


def test_inbox_written_only_by_runner_read_only_by_signer():
    inbox = INSTALLER.split('Path = "$Root\\inbox"', 1)[1].split("},", 1)[0]
    assert 'Rule $runnerSid "Write" "None"' in inbox
    assert 'Rule $SignerSid "FullControl"' in inbox
    assert "installer_runner_user_required" in INSTALLER
    assert "installer_runner_must_be_segregated" in INSTALLER


def test_accounts_non_interactive_and_non_admin():
    assert "SeDenyInteractiveLogonRight" in INSTALLER
    assert "SeDenyRemoteInteractiveLogonRight" in INSTALLER
    assert "installer_existing_account_privileged" in INSTALLER
    assert "Add-LocalGroupMember" not in INSTALLER


def test_idempotency_guards():
    # Existing account kept, existing key blob never rotated, ACLs
    # rebuilt from the declared matrix, existing task kept.
    assert "Read-VaultPassword $Name" in INSTALLER
    assert "if (-not (Test-Path $blobPath))" in INSTALLER
    assert "SetAccessRuleProtection($true, $false)" in INSTALLER
    assert "DirectorySecurity" in INSTALLER
    assert "if (-not $taskMatches)" in INSTALLER


def test_no_secret_in_output():
    for line in INSTALLER.splitlines():
        if "Write-Host" in line:
            assert "assword" not in line
            assert "blob" not in line.lower() or "public" in line.lower()
    assert "ConvertTo-SecureString $password" in INSTALLER
    assert "RandomNumberGenerator" in INSTALLER


def test_runtime_denial_probes_declared():
    assert "installer_probe_not_denied" in INSTALLER
    assert "verification_mode" in INSTALLER
    # Builder probe covers key blob, store, inbox, public key and the
    # validator root; validator probe covers blob, store, inbox and the
    # builder root while reading the public key.
    assert "$blobPath, \"$Root\\store\", \"$Root\\dev-isolated\"" in INSTALLER
    assert "$publicKeyPath," in INSTALLER
    assert "$ValidatorRoot, $VaultRoot" in INSTALLER
    assert "$BuilderRoot, $VaultRoot" in INSTALLER


def test_receipt_template_exact_identifiers():
    assert TEMPLATE["repository"] == \
        "ericson-j-santos/desktop-pc24x7-runtime"
    assert TEMPLATE["issue"] == 75
    assert TEMPLATE["base_sha"] == \
        "289344c14f6ae8436232d44752b87afffc92736d"
    assert TEMPLATE["artifact_sha256"] == (
        "696b9d649dfe5f00884a1f1e7be03835ae4a157b863bea6de1e6bd93"
        "ffa02f58")
    assert TEMPLATE["ttl_seconds"] == 300
    # Generated at reservation time, never invented in the template.
    assert TEMPLATE["correlation_id"].startswith("<")
    assert TEMPLATE["idempotency_key"].startswith("<")
    assert set(TEMPLATE) == {
        "repository", "issue", "base_sha", "artifact_sha256",
        "correlation_id", "idempotency_key", "requester_id",
        "builder_id", "validator_id", "ttl_seconds"}


def test_runbook_timed_sequence():
    for marker in ("Disparo da instalação", "Readback da instalação",
                   "Criação da reserva", "Prova do Builder vazio",
                   "Solicitação do recibo dentro do lease",
                   "Liberação atômica", "Evidência no TODO",
                   "30 minutos", "autorização nova de Bi"):
        assert marker in RUNBOOK
    order = [RUNBOOK.index(m) for m in (
        "Disparo da instalação", "Criação da reserva",
        "Solicitação do recibo dentro do lease", "Liberação atômica")]
    assert order == sorted(order)
    assert not re.search(r"password\s*[:=]\s*\S+", RUNBOOK, re.IGNORECASE)


def test_runner_sid_validated_unprivileged():
    assert "installer_runner_must_be_unprivileged_account" in INSTALLER
    assert "installer_runner_must_not_be_administrator" in INSTALLER
    assert 'S-1-5-32-*' in INSTALLER
    # ACL rules are declared by SID, never by localized account name.
    assert "SecurityIdentifier]$rule.Sid" in INSTALLER
    assert 'Rule "BUILTIN' not in INSTALLER


def test_password_recovery_without_reset():
    # Passwords persist in the admin-only DPAPI vault immediately, so a
    # partial failure never forces a reset that would destroy the
    # signer DPAPI key blob.
    assert "Save-VaultPassword $Name $password" in INSTALLER
    assert "installer_signer_password_unavailable_do_not_reset" in INSTALLER
    assert "ReqSysProvisioning" in INSTALLER
    # PowerShell 5.1 compatible randomness (no RandomNumberGenerator.Fill).
    assert "RandomNumberGenerator]::Fill" not in INSTALLER
    assert "RandomNumberGenerator]::Create()" in INSTALLER


def test_key_binding_and_honest_verification_mode():
    assert "installer_key_binding_unproven" in INSTALLER
    assert "binding_verified" in INSTALLER
    assert "builder=runtime_probe" in INSTALLER
    assert "builder=acl_inspection" in INSTALLER
    assert "installer_acl_unexpected_rule" in INSTALLER
    assert "SeDenyNetworkLogonRight" in INSTALLER
