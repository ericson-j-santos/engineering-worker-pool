from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest

from app import local_code_worker as worker

BASELINE = "def clamp(value, lower, upper):\n    return value\n"
GOOD = '{"expression":"lower if value < lower else upper if value > upper else value"}'


def make_task(base_sha: str = "a" * 40) -> dict:
    return {"task_id": "local-code-e2e", "path": "src/clamp.py", "function": "clamp",
            "parameters": ["value", "lower", "upper"], "instruction":
            "Clamp value between lower and upper, inclusive. Assume lower <= upper.",
            "base_sha": base_sha, "before_sha256": worker.digest(BASELINE.encode()),
            "cases": [{"args": [v, lo, hi], "expected": min(max(v, lo), hi)}
                      for lo, hi in [(-3, 3), (0, 10), (2, 2)]
                      for v in [-10, -3, 0, 2, 3, 10, 20]]}


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src/clamp.py").write_text(BASELINE, encoding="utf-8", newline="")
    worker.git(repo, "init", "-b", "worker/test")
    worker.git(repo, "add", "src/clamp.py")
    worker.git(repo, "-c", "user.name=Test", "-c", "user.email=test@localhost",
               "commit", "-m", "baseline")
    return repo, tmp_path / "state", make_task(worker.git(repo, "rev-parse", "HEAD"))


def test_real_git_repair_independent_process_and_replay(checkout):
    repo, state, task = checkout
    calls = []
    def propose(spec, source):
        assert source == BASELINE
        calls.append(spec["task_id"])
        return GOOD
    first = worker.repair(repo, state, task, propose)
    assert first["result"] == "LOCAL_CODE_REPAIRED"
    assert first["baseline_passed"] < first["passed"] == len(task["cases"])
    assert first["produced_sha"] == worker.git(repo, "rev-parse", "HEAD") != task["base_sha"]
    assert worker.git(repo, "diff", "--name-only", task["base_sha"], first["produced_sha"]) == task["path"]
    assert worker.digest((state / "change.patch").read_bytes()) == first["patch_sha256"]
    second = worker.repair(repo, state, task, propose)
    assert second["replayed"] is True and second["model_calls"] == 0
    assert second["produced_sha"] == first["produced_sha"]
    assert len(calls) == 1
    assert worker.git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("expression", [
    '__import__("os").system("PRIVATE_COMMAND")', "value.__class__", "value[0]",
    "(x for x in [1])", "[value]", "{'x':value}", "'secret'", "True",
    "10 ** 10000000", "(lambda: value)()", "unknown",
    "(x := value)", "value / 0", "1e999", "9" * 1100,
])
def test_model_cannot_escape_numeric_grammar(expression):
    with pytest.raises(worker.WorkerBlocked):
        worker.source_for(make_task(), json.dumps({"expression": expression}))


@pytest.mark.parametrize("reply", ["not json", '{"expression":"value","path":"other.py"}',
                                   '[]', '{"expression":null}', '{"expression":true}'])
def test_reply_schema_is_closed(reply):
    with pytest.raises(worker.WorkerBlocked):
        worker.source_for(make_task(), reply)


@pytest.mark.parametrize(("field", "value"), [
    ("path", "../outside.py"), ("path", ".github/workflows/ci.yml"),
    ("path", "src/../outside.py"), ("base_sha", "main"), ("before_sha256", "bad"),
    ("parameters", ["value", "__builtins__"]), ("parameters", ["v", "v"]),
    ("cases", [{"args": [10**1000, 0, 1], "expected": 1}]),
    ("cases", [{"args": [True, 0, 1], "expected": 1}]),
])
def test_bad_tasks_fail_before_model_call(checkout, field, value):
    repo, state, task = checkout
    task[field] = value
    with pytest.raises(worker.WorkerBlocked):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))


@pytest.mark.parametrize("kind", ["dirty", "sha", "hash", "branch", "remote", "hook"])
def test_preconditions_fail_before_model_call(checkout, kind):
    repo, state, task = checkout
    if kind == "dirty":
        (repo / "unexpected.txt").write_text("existing user work")
    elif kind == "sha":
        task["base_sha"] = "b" * 40
    elif kind == "hash":
        task["before_sha256"] = "b" * 64
    elif kind == "branch":
        worker.git(repo, "branch", "-m", "main")
    elif kind == "remote":
        worker.git(repo, "remote", "add", "origin", "https://example.invalid/repo")
    else:
        (repo / ".git/hooks/pre-commit").write_text("PRIVATE_COMMAND")
    with pytest.raises(worker.WorkerBlocked):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))
    assert (repo / task["path"]).read_text() == BASELINE


def test_wrong_candidate_keeps_repository_unchanged(checkout):
    repo, state, task = checkout
    with pytest.raises(worker.WorkerBlocked, match="candidate_tests_failed"):
        worker.repair(repo, state, task, lambda *_: '{"expression":"0"}')
    assert worker.git(repo, "rev-parse", "HEAD") == task["base_sha"]
    assert worker.git(repo, "status", "--porcelain") == ""


def test_no_failure_does_not_spend_inference(checkout):
    repo, state, task = checkout
    for case in task["cases"]:
        case["expected"] = case["args"][0]
    with pytest.raises(worker.WorkerBlocked, match="no_failing_baseline"):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))


def test_worker_lock_blocks_duplicate_execution(checkout):
    repo, state, task = checkout
    state.mkdir()
    lock = state / (worker.digest(str(repo.resolve()).encode()) + ".lock")
    lock.write_text("existing executor")
    with pytest.raises(worker.WorkerBlocked, match="worker_busy"):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))
    assert lock.read_text() == "existing executor"


def test_independent_validator_failure_restores_only_own_change(checkout, monkeypatch):
    repo, state, task = checkout
    def reject(*_):
        raise worker.WorkerBlocked("validator_rejected")
    monkeypatch.setattr(worker, "validate_independently", reject)
    with pytest.raises(worker.WorkerBlocked, match="validator_rejected"):
        worker.repair(repo, state, task, lambda *_: GOOD)
    assert worker.git(repo, "status", "--porcelain") == ""
    assert (repo / task["path"]).read_text() == BASELINE


def test_concurrent_source_change_is_preserved(checkout):
    repo, state, task = checkout
    def competing_writer(*_):
        (repo / task["path"]).write_text("# someone else's work\n" + BASELINE)
        return GOOD
    with pytest.raises(worker.WorkerBlocked, match="concurrent_repo_change"):
        worker.repair(repo, state, task, competing_writer)
    assert (repo / task["path"]).read_text().startswith("# someone else's work")


def test_replay_cannot_change_task(checkout):
    repo, state, task = checkout
    worker.repair(repo, state, task, lambda *_: GOOD)
    task["instruction"] += " new task"
    with pytest.raises(worker.WorkerBlocked, match="replay_task_mismatch"):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))


def test_symlink_target_rejected(checkout, tmp_path):
    repo, state, task = checkout
    target = repo / task["path"]
    target.unlink()
    outside = tmp_path / "outside.py"
    outside.write_text(BASELINE)
    try:
        target.symlink_to(outside)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink privilege is unavailable")
        raise
    with pytest.raises(worker.WorkerBlocked, match="target_not_regular"):
        worker.repair(repo, state, task, lambda *_: pytest.fail("provider called"))


@pytest.mark.parametrize("bad", [
    "import os\n" + BASELINE,
    "@print\ndef clamp(value, lower, upper):\n    return value",
    "def clamp(value, lower, upper):\n    while True: pass\n",
    "def clamp(value, lower, upper):\n    return value.__class__\n",
])
def test_validator_independently_rejects_bad_sources(bad):
    with pytest.raises(worker.WorkerBlocked):
        worker.check_source(bad, make_task())


@pytest.fixture
def native_runtime(tmp_path, monkeypatch):
    root = tmp_path / "worker-pool-ollama-123-1"
    binary = root / "dist/bin/ollama"
    binary.parent.mkdir(parents=True)
    binary.touch()
    proc = tmp_path / "proc"
    live = proc / "456"
    (live / "fd").mkdir(parents=True)
    (proc / "net").mkdir()
    (live / "exe").symlink_to(binary)
    (live / "cmdline").write_bytes(os.fsencode(binary) + b"\0serve\0")
    (live / "stat").write_text("456 (ollama) " + " ".join(["S", *(["0"] * 18), "987"]))
    (live / "environ").write_bytes(b"\0".join((
        b"OLLAMA_NO_CLOUD=1", b"OLLAMA_HOST=127.0.0.1:11434",
        b"OLLAMA_MODELS=" + os.fsencode(root / "models"),
        b"HOME=" + os.fsencode(root / "home"), b"")))
    (root / "pid").write_text("456\n")
    (root / "start").write_text("987\n")
    (proc / "net/tcp").write_text(
        "sl local_address rem_address st tx_queue rx_queue tr uid timeout inode\n"
        "0: 0100007F:2CAA 00000000:0000 0A 0:0 0:0 0 0 0 54321\n")
    (proc / "net/tcp6").write_text("sl local_address rem_address st\n")
    (live / "fd/7").symlink_to("socket:[54321]")
    monkeypatch.setattr(worker, "PROC_ROOT", proc)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("CI_NATIVE_OLLAMA_ROOT", str(root))
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    return root, proc, live


def test_no_cloud_positive_runtime_readback(native_runtime):
    worker.LocalOllama.no_cloud()


@pytest.mark.parametrize("fault", [
    "missing_root", "reused_pid", "wrong_binary", "wrong_command", "cloud_on",
    "cloud_duplicate", "wrong_model_dir", "other_listener", "wildcard_listener",
    "ipv6_listener", "process_gone", "forged_receipt",
])
def test_native_provider_fails_closed(native_runtime, monkeypatch, fault):
    root, proc, live = native_runtime
    if fault == "missing_root":
        monkeypatch.delenv("CI_NATIVE_OLLAMA_ROOT")
    elif fault == "reused_pid":
        (root / "start").write_text("988\n")
    elif fault == "wrong_binary":
        (live / "exe").unlink()
        (live / "exe").symlink_to("/usr/bin/true")
    elif fault == "wrong_command":
        (live / "cmdline").write_bytes(b"ollama\0pull\0")
    elif fault in {"cloud_on", "cloud_duplicate", "wrong_model_dir"}:
        path = live / "environ"
        env = path.read_bytes()
        if fault == "cloud_on":
            env = env.replace(b"OLLAMA_NO_CLOUD=1", b"OLLAMA_NO_CLOUD=0")
        elif fault == "cloud_duplicate":
            env += b"OLLAMA_NO_CLOUD=0\0"
        else:
            env = env.replace(b"/models\0", b"/other\0")
        path.write_bytes(env)
    elif fault == "other_listener":
        (live / "fd/7").unlink()
    elif fault == "wildcard_listener":
        path = proc / "net/tcp"
        path.write_text(path.read_text().replace("0100007F", "00000000"))
    elif fault == "ipv6_listener":
        with (proc / "net/tcp6").open("a") as out:
            out.write("0: 00000000000000000000000000000000:2CAA 0:0 0A 0:0 0:0 0 0 0 9123\n")
    elif fault == "forged_receipt":
        (root / "start").rename(root / "copied")
        (root / "start").symlink_to(root / "copied")
    else:
        (live / "stat").unlink()
    with pytest.raises(worker.WorkerBlocked):
        worker.LocalOllama.no_cloud()


def test_provider_real_contract_with_synthetic_http(monkeypatch):
    monkeypatch.setattr(worker.LocalOllama, "no_cloud", staticmethod(lambda: None))
    calls = []
    def handler(request):
        calls.append(request.url.path)
        assert request.url.host == "127.0.0.1"
        values = {
            "/api/tags": {"models": [{"name": worker.MODEL, "digest": "d" * 64}]},
            "/api/show": {"details": {"format": "gguf"}},
            "/api/chat": {"model": worker.MODEL, "done": True, "eval_count": 20,
                          "message": {"content": GOOD}},
            "/api/ps": {"models": [{"name": worker.MODEL, "digest": "d" * 64, "size": 100}]},
        }
        if request.url.path == "/api/chat":
            payload = json.loads(request.content)
            assert payload["stream"] is False
            assert "tools" not in payload and payload["format"]["additionalProperties"] is False
        return httpx.Response(200, json=values[request.url.path])
    client = httpx.Client
    def factory(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(worker.httpx, "Client", factory)
    model = worker.LocalOllama()
    assert model(make_task(), BASELINE) == GOOD
    assert model.process_verified and model.model_digest == "d" * 64
    assert calls.count("/api/chat") == 1


@pytest.mark.parametrize("status", [302, 401, 503])
def test_http_failure_sanitized(status):
    with httpx.Client(base_url=worker.OLLAMA_URL, transport=httpx.MockTransport(
        lambda _: httpx.Response(status, text="PRIVATE_VALUE"))) as client:
        with pytest.raises(worker.WorkerBlocked) as error:
            worker.LocalOllama.request(client, "GET", "/api/tags")
        assert "PRIVATE_VALUE" not in str(error.value)


def test_workflow_preserves_guards_and_uses_real_e2e():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/ci.yml").read_text()
    assert "scripts/local_worker_e2e.py" in workflow
    native = (root / "scripts/ci_native_ollama.sh").read_text()
    assert "bash scripts/ci_native_ollama.sh start" in workflow
    assert "OLLAMA_NO_CLOUD=1" in native
    assert "OLLAMA_HOST=127.0.0.1:11434" in native
    assert "version=0.34.3" in native
    assert "docker run" not in workflow and "docker exec" not in workflow
    assert "contents: write" not in workflow and "secrets." not in workflow
    assert "self-hosted" not in workflow and "schedule:" not in workflow
    script = (root / "scripts/local_worker_e2e.py").read_text()
    assert "session_launcher.py" in script and "command_gateway.py" in script
    assert "SESSION_LAUNCH_OK" in script and '["state_validated"] is True' in script
    assert 'vclaim["task"]["task_id"] == task_id' in script
    assert 'validation_sha": "f" * 40' in script
    assert '"git", "clone", "--no-hardlinks"' in script
    assert "LocalOllama()" in script
    assert "MockTransport" not in script
    assert " min(max(v, lo), hi)" in script  # trusted test oracle, not a model fallback
    assert 'merge_performed": False' in script


def test_independent_validator_rejects_invalid_code_on_disk(checkout):
    repo, state, task = checkout
    state.mkdir()
    (repo / task["path"]).write_text(BASELINE)
    with pytest.raises(worker.WorkerBlocked):
        worker.validate_independently(repo, task, state)


def test_pure_min_max_are_validated_numeric_primitives():
    task = make_task()
    source = worker.source_for(task, '{"expression":"min(max(value, lower), upper)"}')
    assert worker.check_source(source, task) == len(task["cases"])


@pytest.mark.parametrize("expression", [
    "sum(value, lower)", "eval(value)", "open(value)", "max", "min",
    "max(value)", "max(value, lower, upper)", "max(value, key=lower)",
    "max(*value)", "max(value, lower).__class__", "getattr(value, lower)",
    "min([value, lower])", "(lambda a: a)(value)", "abs(value)", "float(value)",
])
def test_only_exact_two_argument_min_max_calls_are_allowed(expression):
    with pytest.raises(worker.WorkerBlocked):
        worker.source_for(make_task(), json.dumps({"expression": expression}))


@pytest.mark.parametrize(("field", "value"), [
    ("function", "min"), ("function", "max"),
    ("parameters", ["min", "lower", "upper"]), ("parameters", ["max", "lower", "upper"]),
])
def test_math_primitives_cannot_be_shadowed(field, value):
    task = make_task()
    task[field] = value
    with pytest.raises(worker.WorkerBlocked):
        worker.task_spec(task)
