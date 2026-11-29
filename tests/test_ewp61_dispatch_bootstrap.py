from copy import deepcopy
from urllib.error import URLError

import pytest

from scripts.ewp61_dispatch_bootstrap import (
    BOT,
    REPOSITORY,
    TARGET,
    TARGET_REF,
    Blocked,
    dispatch_once,
)


SHA = "a" * 40
KEY = "b" * 64


def context(**overrides):
    values = {
        "DISPATCH_KEY": KEY,
        "EXPECTED_SHA": SHA,
        "CURRENT_REPOSITORY": REPOSITORY,
        "CURRENT_REPOSITORY_ID": "1384155635",
        "CURRENT_OWNER_ID": "60470500",
        "CURRENT_ACTOR": "ericson-j-santos",
        "CURRENT_ACTOR_ID": "60470500",
        "CURRENT_TRIGGERING_ACTOR": "ericson-j-santos",
        "CURRENT_EVENT": "workflow_dispatch",
        "CURRENT_REF": "refs/heads/main",
        "CURRENT_SHA": "c" * 40,
        "CURRENT_WORKFLOW_SHA": "c" * 40,
        "CURRENT_WORKFLOW_REF": (
            f"{REPOSITORY}/.github/workflows/ewp61-ingress-bootstrap.yml@refs/heads/main"
        ),
        "CURRENT_ATTEMPT": "1",
        "CURRENT_RUN_ID": "900",
    }
    values.update(overrides)
    return values


def receipt(**overrides):
    value = {
        "id": 123,
        "display_title": f"EWP61 identity {KEY}",
        "event": "workflow_dispatch",
        "run_attempt": 1,
        "head_sha": SHA,
        "head_branch": TARGET_REF,
        "path": f".github/workflows/{TARGET}",
        "repository": {"id": 1384155635},
        "actor": {"login": BOT[0], "id": BOT[1]},
        "triggering_actor": {"login": BOT[0], "id": BOT[1]},
    }
    value.update(overrides)
    return value


class GitHubFixture:
    def __init__(self):
        self.ref = SHA
        self.runs = []
        self.dispatches = 0
        self.timeout = False
        self.apply_after_timeout = False
        self.bootstrap_runs = [{"id": 900, "display_title": f"EWP61 bootstrap {KEY}"}]

    def read_ref(self):
        return self.ref

    def read_runs(self):
        return deepcopy(self.runs)

    def read_bootstrap_runs(self):
        return deepcopy(self.bootstrap_runs)

    def dispatch(self, *, key, expected_sha):
        assert (key, expected_sha) == (KEY, SHA)
        self.dispatches += 1
        if self.timeout:
            if self.apply_after_timeout:
                self.runs.append(receipt())
            raise URLError("uncertain")
        self.runs.append(receipt())


def test_single_dispatch_then_replay_is_read_only():
    github = GitHubFixture()
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("created", 123)
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("reconciled", 123)
    assert github.dispatches == 1


def test_timeout_with_applied_effect_reconciles_without_retry():
    github = GitHubFixture()
    github.timeout = True
    github.apply_after_timeout = True
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("created", 123)
    assert github.dispatches == 1


def test_timeout_without_receipt_blocks_without_retry():
    github = GitHubFixture()
    github.timeout = True
    with pytest.raises(Blocked, match="dispatch_unresolved_no_retry"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 1


def test_later_bootstrap_after_uncertain_effect_never_dispatches_again():
    github = GitHubFixture()
    github.bootstrap_runs.append({"id": 899, "display_title": f"EWP61 bootstrap {KEY}"})
    with pytest.raises(Blocked, match="prior_bootstrap_unresolved_no_retry"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("CURRENT_ACTOR", "github-actions[bot]"),
        ("CURRENT_ACTOR_ID", "41898282"),
        ("CURRENT_TRIGGERING_ACTOR", "other"),
        ("CURRENT_REF", "refs/heads/other"),
        ("CURRENT_ATTEMPT", "2"),
        ("EXPECTED_SHA", "not-a-sha"),
        ("DISPATCH_KEY", "not-a-key"),
    ],
)
def test_invalid_bootstrap_context_never_dispatches(field, value):
    github = GitHubFixture()
    with pytest.raises(Blocked, match="bootstrap_context_not_qualified"):
        dispatch_once(context(**{field: value}), github, sleep=lambda _: None)
    assert github.dispatches == 0


def test_sha_drift_duplicate_and_wrong_actor_block():
    github = GitHubFixture()
    github.ref = "d" * 40
    with pytest.raises(Blocked, match="authorized_sha_drift"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0

    github.ref = SHA
    github.runs = [receipt(), receipt(id=124)]
    with pytest.raises(Blocked, match="duplicate_protected_run"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0

    github.runs = [receipt(actor={"login": "ericson-j-santos", "id": 60470500})]
    with pytest.raises(Blocked, match="protected_run_context_invalid"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0
