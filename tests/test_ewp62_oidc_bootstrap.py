from copy import deepcopy
from urllib.error import URLError

import pytest

from scripts.ewp62_oidc_bootstrap import (
    BOT,
    REPOSITORY,
    TARGET,
    TARGET_REF,
    Blocked,
    dispatch_once,
)


SHA = "c09b5f1f5153c0b85c3937ae81c6e688ccba3a15"
KEY = "9b3e01f7d4e29c845c743250629e0096ae74cd73507d7fa6c61ca59fcf641d29"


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
            f"{REPOSITORY}/.github/workflows/ewp62-oidc-bootstrap.yml@refs/heads/main"
        ),
        "CURRENT_ATTEMPT": "1",
        "CURRENT_RUN_ID": "900",
    }
    values.update(overrides)
    return values


def receipt(**overrides):
    value = {
        "id": 123,
        "display_title": f"EWP62 identity {KEY}",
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
        self.bootstrap_runs = [{"id": 900, "run_number": 2, "display_title": f"EWP62 bootstrap {KEY}"}]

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
        return 123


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
    github.bootstrap_runs.append({"id": 899, "run_number": 1, "display_title": f"EWP62 bootstrap {KEY}"})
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


def test_documented_2026_dispatch_response_and_readback():
    from scripts.ewp62_oidc_bootstrap import API, GitHubApi

    class ApiFixture(GitHubApi):
        def __init__(self):
            super().__init__("fixture-token")
            self.calls = []
            self.runs = []

        def request(self, method, url, body=None):
            self.calls.append((method, url, body))
            if method == "POST":
                self.runs.append(receipt())
                return 200, {"workflow_run_id": 123,
                             "run_url": f"{API}/actions/runs/123",
                             "html_url": f"https://github.com/{REPOSITORY}/actions/runs/123"}
            if "/git/ref/" in url:
                return 200, {"object": {"sha": SHA}}
            if "/ewp62-oidc-bootstrap.yml/runs" in url:
                row = {"id": 900, "run_number": 2, "display_title": f"EWP62 bootstrap {KEY}"}
                return 200, {"workflow_runs": [row], "total_count": 1}
            return 200, {"workflow_runs": deepcopy(self.runs), "total_count": len(self.runs)}

    github = ApiFixture()
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("created", 123)
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("reconciled", 123)
    assert [call for call in github.calls if call[0] == "POST"] == [
        ("POST", f"{API}/actions/workflows/{TARGET}/dispatches",
         {"ref": TARGET_REF, "inputs": {"dispatch_key": KEY, "expected_sha": SHA}})
    ]


@pytest.mark.parametrize(("status", "data", "code"), [
    (204, None, "dispatch_not_accepted"),
    (200, None, "dispatch_response_invalid"),
    (200, {}, "dispatch_response_invalid"),
    (200, {"workflow_run_id": True}, "dispatch_response_invalid"),
    (200, {"workflow_run_id": "123"}, "dispatch_response_invalid"),
    (200, {"workflow_run_id": 0}, "dispatch_response_invalid"),
    (200, {"workflow_run_id": -1}, "dispatch_response_invalid"),
])
def test_api_dispatch_rejects_invalid_contract(status, data, code):
    from scripts.ewp62_oidc_bootstrap import GitHubApi
    github = GitHubApi("fixture-token")
    calls = []

    def request(method, url, body=None):
        calls.append((method, url, body))
        return status, data

    github.request = request
    with pytest.raises(Blocked, match=code):
        github.dispatch(key=KEY, expected_sha=SHA)
    assert len(calls) == 1
    assert calls[0][0] == "POST"


def test_response_id_must_match_independent_readback():
    class Mismatched(GitHubFixture):
        def dispatch(self, **kwargs):
            super().dispatch(**kwargs)
            return 456

    github = Mismatched()
    with pytest.raises(Blocked, match="dispatch_run_id_mismatch"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 1


def test_http_200_without_independent_readback_blocks():
    class NoReadback(GitHubFixture):
        def dispatch(self, **kwargs):
            self.dispatches += 1
            return 123

    github = NoReadback()
    with pytest.raises(Blocked, match="dispatch_unresolved_no_retry"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 1


def test_failed_previous_bootstrap_cannot_be_replayed_as_success():
    github = GitHubFixture()
    github.runs = [receipt()]
    github.bootstrap_runs.append({"id": 899, "run_number": 1, "display_title": f"EWP62 bootstrap {KEY}",
                                  "status": "completed", "conclusion": "failure"})
    with pytest.raises(Blocked, match="prior_bootstrap_unresolved_no_retry"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0
    github.bootstrap_runs[-1]["conclusion"] = "success"
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("reconciled", 123)
    assert github.dispatches == 0


@pytest.mark.parametrize("method", ["read_runs", "read_bootstrap_runs"])
@pytest.mark.parametrize("data", [
    {"workflow_runs": [], "total_count": 101},
    {"workflow_runs": []},
    {"workflow_runs": [None], "total_count": 1},
])
def test_incomplete_history_is_not_proof_of_absence(method, data):
    from scripts.ewp62_oidc_bootstrap import GitHubApi
    github = GitHubApi("fixture-token")
    github.request = lambda *args: (200, data)
    with pytest.raises(Blocked, match="run_history_unverified"):
        getattr(github, method)()

def test_newer_queued_invocation_does_not_block_current_dispatch():
    github = GitHubFixture()
    github.bootstrap_runs.append({"id": 901, "run_number": 3, "status": "queued",
                                  "display_title": f"EWP62 bootstrap {KEY}"})
    assert dispatch_once(context(), github, sleep=lambda _: None) == ("created", 123)
    github.bootstrap_runs[0].update(status="completed", conclusion="success")
    assert dispatch_once(context(CURRENT_RUN_ID="901"), github, sleep=lambda _: None) == ("reconciled", 123)
    assert github.dispatches == 1


@pytest.mark.parametrize("number", [None, True, 0, 2])
def test_ambiguous_bootstrap_order_never_dispatches(number):
    github = GitHubFixture()
    github.bootstrap_runs.append({"id": 901, "run_number": number,
                                  "display_title": f"EWP62 bootstrap {KEY}"})
    with pytest.raises(Blocked, match="bootstrap_order_unverified"):
        dispatch_once(context(), github, sleep=lambda _: None)
    assert github.dispatches == 0
