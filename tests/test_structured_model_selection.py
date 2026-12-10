"""Regression of the real blocked response and sequential model selection."""
import json
from pathlib import Path

import pytest

from app import structured_code_worker as worker
from test_structured_code_worker import BEFORE, task


def test_observed_model_response_missing_def_is_rejected_without_repair():
    malformed = {"function": "_property(properties, name):\n    return ''\n"}
    with pytest.raises(worker.StructuredBlocked, match="^candidate_syntax$"):
        worker.render(BEFORE, task(), json.dumps(malformed))


def test_structured_model_is_separate_and_workflow_is_sequential():
    base = Path(__file__).resolve().parents[1]
    provider = (base / "app/structured_ollama.py").read_text()
    pipeline = (base / ".github/workflows/ci.yml").read_text()
    assert 'MODEL = "qwen2.5-coder:7b"' in provider
    assert "must include def" in provider
    assert "Do not output tests or Markdown" in provider
    native = (base / "scripts/ci_native_ollama.sh").read_text()
    switch = "bash scripts/ci_native_ollama.sh select-structured"
    assert pipeline.index("run: python scripts/local_worker_e2e.py") < pipeline.index(switch)
    assert pipeline.index(switch) < pipeline.index("run: python scripts/structured_worker_e2e.py")
    assert native.index('"$bin" stop qwen2.5-coder:1.5b') < native.index('"$bin" rm qwen2.5-coder:1.5b')
    assert native.index('"$bin" rm qwen2.5-coder:1.5b') < native.index('"$bin" pull qwen2.5-coder:7b')
    assert "runs-on: ubuntu-latest" in pipeline


def test_generation_request_does_not_retranscribe_defective_source():
    import ast
    source = (Path(__file__).resolve().parents[1] / "app/structured_ollama.py").read_text()
    tree = ast.parse(source)
    assignment = next(node for node in ast.walk(tree)
                      if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == "prompt" for t in node.targets))
    assert not any(isinstance(n, ast.Name) and n.id == "before"
                   for n in ast.walk(assignment.value))
    expression = ast.Expression(body=assignment.value)
    request = eval(compile(expression, "<prompt-contract-test>", "eval"),
                   {"task": task(), "json": json})
    assert request.endswith(task()["instruction"])
    assert "\\n" not in request.split("Trusted input/output examples:", 1)[0]
    assert "\n" in request
    assert "must include def" in request and "no imports" in request
    source_cases = task()["cases"]
    assert len(source_cases) == 42
    prompt_cases = source_cases[:8] + source_cases[-2:]
    assert len(prompt_cases) == 10
    assert json.dumps(prompt_cases, ensure_ascii=False, separators=(",", ":")) in request
    assert json.dumps(source_cases, ensure_ascii=False, separators=(",", ":")) not in request
    assert prompt_cases == [source_cases[i] for i in (*range(8), 40, 41)]
    # Small tasks still include every trusted example without sampling.
    small_task = {**task(), "cases": source_cases[:4]}
    compact = eval(compile(expression, "<short-contract-test>", "eval"),
                   {"task": small_task, "json": json})
    assert json.dumps(small_task["cases"], ensure_ascii=False, separators=(",", ":")) in compact
    assert "return str(" not in request
    for mandatory in (
        "MANDATORY DECISION PROCEDURE",
        "For select: fetch select, require dict",
        "If plain_text has any other type, return ''",
        "ONLY AFTER the entire loop succeeds",
        "Never chain two .get calls",
    ):
        assert mandatory in request
    assert "    if not isinstance(properties, dict)" not in request


def test_output_pattern_blocks_observed_subscripts_not_valid_get_code():
    import ast
    import re
    from test_structured_code_worker import FIXED
    source = (Path(__file__).resolve().parents[1] / "app/structured_ollama.py").read_text()
    tree = ast.parse(source)
    pattern_node = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "FUNCTION_PATTERN"
                                for t in n.targets))
    pattern = ast.literal_eval(pattern_node)
    correct = FIXED.replace("parts = []", "parts = list()")
    assert re.fullmatch(pattern, correct)
    assert not re.fullmatch(pattern, "def _property(properties, name):\\n    return properties[name]\\n")
    assert not re.fullmatch(pattern, "_property(properties, name):\\n    return ''\\n")
    # Existing execution guards still reject prohibited code even if a format constraint misses it.
    with pytest.raises(worker.StructuredBlocked):
        worker.render(BEFORE, task(), json.dumps({"function": "def _property(properties, name):\\n    import os\\n    return ''\\n"}))
    assert worker.validate(correct, task())["passed"] == len(task()["cases"])

    assert not re.fullmatch(pattern, "def _property(properties, name):\n    result = ''\n    result += name\n    return result\n")
