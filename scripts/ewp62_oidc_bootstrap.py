"""Fail-closed bootstrap for the EWP62 protected identity workflow.

The only write is one workflow_dispatch with fixed repository, workflow and ref.
Readback is mandatory; an uncertain POST is never repeated in the same run.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request


REPOSITORY = "ericson-j-santos/engineering-worker-pool"
REPOSITORY_ID = "1384155635"
OWNER_ID = "60470500"
OWNER_LOGIN = "ericson-j-santos"
BOOTSTRAP = "ewp62-oidc-bootstrap.yml"
TARGET = "ewp62-oidc-probe.yml"
TARGET_REF = "review/issue62-dev-admission-disabled-20261211"
BOT = ("github-actions[bot]", 41898282)
API = f"https://api.github.com/repos/{REPOSITORY}"


class Blocked(RuntimeError):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise Blocked(reason)


def validate_context(env: dict[str, str]) -> tuple[str, str, int]:
    key = "9b3e01f7d4e29c845c743250629e0096ae74cd73507d7fa6c61ca59fcf641d29"
    expected_sha = "c09b5f1f5153c0b85c3937ae81c6e688ccba3a15"
    checks = (
        bool(re.fullmatch(r"[0-9a-f]{64}", key)),
        bool(re.fullmatch(r"[0-9a-f]{40}", env.get("CURRENT_SHA", ""))),
        env.get("CURRENT_REPOSITORY") == REPOSITORY,
        env.get("CURRENT_REPOSITORY_ID") == REPOSITORY_ID,
        env.get("CURRENT_OWNER_ID") == OWNER_ID,
        env.get("CURRENT_ACTOR") == OWNER_LOGIN,
        env.get("CURRENT_ACTOR_ID") == OWNER_ID,
        env.get("CURRENT_TRIGGERING_ACTOR") == OWNER_LOGIN,
        env.get("CURRENT_EVENT") == "workflow_dispatch",
        env.get("CURRENT_REF") == "refs/heads/main",
        env.get("CURRENT_SHA") == env.get("CURRENT_WORKFLOW_SHA"),
        env.get("CURRENT_WORKFLOW_REF")
        == f"{REPOSITORY}/.github/workflows/{BOOTSTRAP}@refs/heads/main",
        env.get("CURRENT_ATTEMPT") == "1",
        bool(re.fullmatch(r"[1-9][0-9]*", env.get("CURRENT_RUN_ID", ""))),
    )
    require(all(checks), "bootstrap_context_not_qualified")
    return key, expected_sha, int(env["CURRENT_RUN_ID"])


def validate_run(run: dict, *, key: str, expected_sha: str) -> int:
    actor = run.get("actor") or {}
    triggering_actor = run.get("triggering_actor") or {}
    valid = (
        run.get("display_title") == f"EWP62 identity {key}"
        and run.get("event") == "workflow_dispatch"
        and run.get("run_attempt") == 1
        and run.get("head_sha") == expected_sha
        and run.get("head_branch") == TARGET_REF
        and run.get("path") == f".github/workflows/{TARGET}"
        and (run.get("repository") or {}).get("id") == int(REPOSITORY_ID)
        and (actor.get("login"), actor.get("id")) == BOT
        and (triggering_actor.get("login"), triggering_actor.get("id")) == BOT
        and type(run.get("id")) is int
        and run["id"] > 0
    )
    require(valid, "protected_run_context_invalid")
    return run["id"]


def matching_runs(github, key: str) -> list[dict]:
    title = f"EWP62 identity {key}"
    return [run for run in github.read_runs() if run.get("display_title") == title]


def reconcile(github, *, key: str, expected_sha: str) -> int | None:
    observed = matching_runs(github, key)
    require(len(observed) <= 1, "duplicate_protected_run")
    if not observed:
        return None
    return validate_run(observed[0], key=key, expected_sha=expected_sha)


def dispatch_once(env: dict[str, str], github, *, sleep=time.sleep) -> tuple[str, int]:
    key, expected_sha, current_run_id = validate_context(env)
    require(github.read_ref() == expected_sha, "authorized_sha_drift")
    existing = reconcile(github, key=key, expected_sha=expected_sha)
    lineage = [
        run for run in github.read_bootstrap_runs()
        if run.get("display_title") == f"EWP62 bootstrap {key}"
    ]
    current = [run for run in lineage if run.get("id") == current_run_id]
    numbers = [run.get("run_number") for run in lineage]
    require(len(current) == 1 and all(type(n) is int and n > 0 for n in numbers)
            and len(set(numbers)) == len(numbers), "bootstrap_order_unverified")
    current_number = current[0]["run_number"]
    prior_bootstraps = [run for run in lineage if run["run_number"] < current_number]
    require(len(prior_bootstraps) <= 1, "duplicate_bootstrap_run")
    if prior_bootstraps:
        require(existing is not None, "prior_bootstrap_unresolved_no_retry")
        # A failed/ambiguous prior POST (including a mismatched run ID)
        # cannot silently become a successful replay on another invocation.
        require(prior_bootstraps[0].get("status") == "completed"
                and prior_bootstraps[0].get("conclusion") == "success",
                "prior_bootstrap_unresolved_no_retry")
        return "reconciled", existing
    if existing is not None:
        return "reconciled", existing
    require(github.read_ref() == expected_sha, "authorized_sha_drift")
    dispatched_id = None
    try:
        dispatched_id = github.dispatch(key=key, expected_sha=expected_sha)
    except (TimeoutError, urllib.error.URLError):
        pass
    for _ in range(10):
        observed = reconcile(github, key=key, expected_sha=expected_sha)
        if observed is not None:
            require(dispatched_id is None or observed == dispatched_id,
                    "dispatch_run_id_mismatch")
            return "created", observed
        sleep(2)
    raise Blocked("dispatch_unresolved_no_retry")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubApi:
    def __init__(self, token: str):
        require(bool(token), "github_token_missing")
        self.token = token

    def request(self, method: str, url: str, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "ewp61-protected-ingress",
                "X-GitHub-Api-Version": "2026-03-10",
            },
        )
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=10) as response:
                raw = response.read(2_000_001)
                require(len(raw) <= 2_000_000, "github_response_too_large")
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raise Blocked(f"github_api_rejected_{error.code}") from error

    def read_ref(self) -> str | None:
        encoded_ref = urllib.parse.quote(f"heads/{TARGET_REF}", safe="")
        _, data = self.request("GET", f"{API}/git/ref/{encoded_ref}")
        return ((data or {}).get("object") or {}).get("sha")

    def read_complete_runs(self, url: str) -> list[dict]:
        status, data = self.request("GET", url)
        require(status == 200 and isinstance(data, dict), "run_history_unverified")
        runs = data.get("workflow_runs")
        count = data.get("total_count")
        # This one-shot ingress deliberately does not guess from a partial page.
        require(isinstance(runs, list) and type(count) is int
                and count == len(runs) and all(isinstance(run, dict) for run in runs),
                "run_history_unverified")
        return runs

    def read_runs(self) -> list[dict]:
        url = (
            f"{API}/actions/workflows/{TARGET}/runs?event=workflow_dispatch"
            f"&branch={urllib.parse.quote(TARGET_REF, safe='')}&per_page=100"
        )
        return self.read_complete_runs(url)

    def read_bootstrap_runs(self) -> list[dict]:
        url = (
            f"{API}/actions/workflows/{BOOTSTRAP}/runs?event=workflow_dispatch"
            "&branch=main&per_page=100"
        )
        return self.read_complete_runs(url)

    def dispatch(self, *, key: str, expected_sha: str) -> int:
        status, data = self.request(
            "POST",
            f"{API}/actions/workflows/{TARGET}/dispatches",
            {
                "ref": TARGET_REF,
                "inputs": {"dispatch_key": key, "expected_sha": expected_sha},
            },
        )
        # REST API 2026-03-10 returns the created run ID (HTTP 200).
        # A response is not completion: reconcile by independent GET.
        require(status == 200, "dispatch_not_accepted")
        require(isinstance(data, dict), "dispatch_response_invalid")
        run_id = data.get("workflow_run_id")
        require(type(run_id) is int and run_id > 0, "dispatch_response_invalid")
        return run_id


def main() -> int:
    state, run_id = dispatch_once(os.environ, GitHubApi(os.environ.get("GITHUB_TOKEN", "")))
    print(f"PROTECTED_RUN_{state.upper()} run_id={run_id}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Blocked as error:
        raise SystemExit(str(error).upper()) from error
