from pathlib import Path
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_PATH = ROOT / ".github/workflows/ewp61-ingress-bootstrap.yml"
TARGET_PATH = ROOT / ".github/workflows/ewp61-validator-read.yml"


def load_workflow(path):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    triggers = data.get("on", data.get(True))
    return data, triggers


def test_bootstrap_is_manual_fixed_and_least_privilege():
    workflow, triggers = load_workflow(BOOTSTRAP_PATH)
    assert set(triggers) == {"workflow_dispatch"}
    assert workflow["permissions"] == {}
    job = workflow["jobs"]["dispatch"]
    assert job["permissions"] == {"actions": "write", "contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    text = BOOTSTRAP_PATH.read_text(encoding="utf-8")
    script = (ROOT / "scripts/ewp61_dispatch_bootstrap.py").read_text(encoding="utf-8")
    for fixed in (
        "python scripts/ewp61_dispatch_bootstrap.py",
        "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09",
    ):
        assert fixed in text
    for fixed in (
        "feat/issue-61-pre-pr-cas-validator-20261108",
        "ewp61-validator-read.yml",
        '("github-actions[bot]", 41898282)',
        "dispatch_unresolved_no_retry",
        "duplicate_protected_run",
    ):
        assert fixed in script
    for forbidden in ("pull_request:", "push:", "schedule:", "issue_comment:", "repository_dispatch:"):
        assert forbidden not in text


def test_target_checks_bot_before_protected_environment():
    workflow, triggers = load_workflow(TARGET_PATH)
    assert set(triggers) == {"workflow_dispatch"}
    assert workflow["permissions"] == {}
    jobs = workflow["jobs"]
    assert jobs["preflight"]["permissions"] == {}
    protected = jobs["protected_identity"]
    assert protected["needs"] == "preflight"
    assert protected["environment"] == {"name": "ewp61-validator-read-dev"}
    assert protected["permissions"] == {"contents": "read", "id-token": "write"}
    text = TARGET_PATH.read_text(encoding="utf-8")
    for fixed in (
        'BOT_LOGIN = "github-actions[bot]"',
        'BOT_ID = "41898282"',
        'env.get("ATTEMPT") == "1"',
        "PROTECTED_IDENTITY_NOT_QUALIFIED",
        "ewp61:protected-ingress:28785694978",
        "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09",
    ):
        assert fixed in text
    assert "secrets." not in text


def test_oidc_verifier_positive_and_negative_contracts():
    completed = subprocess.run(
        ["node", "--test", "tests/test_ewp61_oidc_verifier.mjs"],
        cwd=ROOT,
        check=False,
        text=True,
        capture_output=True,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
