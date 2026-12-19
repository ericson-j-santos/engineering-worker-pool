"""Contrato estático da instalação do agente pessoal no 954.

Verificável fora do host: lê o instalador, a memória inicial e a spec
versionados e confere as garantias que não dependem da máquina.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "954" / "install-agent.ps1").read_text(encoding="utf-8")
MEMORY = (ROOT / "agent" / "memoria-inicial.md").read_text(encoding="utf-8")
SPEC = (ROOT / ".sdd" / "specs" / "agent-954-install.requirements.md").read_text(
    encoding="utf-8"
)

SECRET_PATTERNS = [
    r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"sk-[A-Za-z0-9]{20,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)(password|senha|token|api[_-]?key)\s*=\s*['\"][^'\"]+['\"]",
]


def test_installer_checks_prerequisites_and_fails_clearly():
    for tool in ("node", "npm", "ollama"):
        assert f"Get-Command {tool}" in SCRIPT
    assert "Fail" in SCRIPT


def test_installer_is_idempotent():
    assert "já instalado, mantendo" in SCRIPT
    assert "ollama list" in SCRIPT


def test_sandbox_is_enabled_and_failure_aborts():
    assert "config set sandbox.enabled true" in SCRIPT
    assert "Não consegui ligar o sandbox" in SCRIPT


def test_local_model_only():
    assert "config set model.provider ollama" in SCRIPT
    assert "api.openai.com" not in SCRIPT
    assert "api.anthropic.com" not in SCRIPT


def test_no_secrets_anywhere():
    for content in (SCRIPT, MEMORY, SPEC):
        for pattern in SECRET_PATTERNS:
            assert not re.search(pattern, content), pattern


def test_installer_does_not_pair_channel_or_generate_keys():
    lowered = SCRIPT.lower()
    for forbidden in ("channels login", "pairing", "ssh-keygen", "private key"):
        assert forbidden not in lowered


def test_memory_is_draft_awaiting_review():
    assert "RASCUNHO" in MEMORY
    assert "aguardando revisão" in MEMORY


def test_spec_records_workflow_and_dispatch_limits():
    assert ".github/workflows/" in SPEC
    assert "disparo do workflow é decisão da proprietária" in SPEC
