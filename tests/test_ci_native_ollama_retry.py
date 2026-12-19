"""Contrato do retry limitado no bootstrap do Ollama nativo do CI.

O passo "Start local-only coding model" do job test falhou no PR #76 por
falha transitória de rede no download/pull, com o pytest verde. O script
precisa tentar de novo um número limitado de vezes, verificando o checksum
fixado em toda tentativa e falhando fechado ao esgotar as tentativas.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "ci_native_ollama.sh").read_text(encoding="utf-8")


def test_download_retries_bounded_with_checksum_each_attempt():
    assert "for attempt in 1 2 3; do" in SCRIPT
    assert "sha256sum --check --status" in SCRIPT
    assert '[[ "$downloaded" == 1 ]]' in SCRIPT


def test_model_pull_retries_bounded_and_fails_closed():
    assert 'if "$bin" pull qwen2.5-coder:1.5b; then' in SCRIPT
    assert '[[ "$pulled" == 1 ]]' in SCRIPT


def test_retry_never_bypasses_failure():
    assert "|| true" not in SCRIPT
    assert "set -euo pipefail" in SCRIPT
