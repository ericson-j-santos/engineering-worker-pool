"""The review PR must not introduce an operational physical trigger."""
from pathlib import Path

import yaml


def test_dispatch_review_does_not_admit_resource_access_or_execution():
    workflow = Path(".github/workflows/issue62-dev-admission-review.yml")
    doc = yaml.load(workflow.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert doc["on"] == {"workflow_dispatch": ""}
    assert doc["permissions"] == {}
    assert doc["jobs"] == {
        "disabled": {
            "if": "${{ false }}",
            "environment": "ewp62-cas-read-dev",
            "runs-on": "ubuntu-24.04",
            "timeout-minutes": "1",
            "steps": [{"name": "Refuse execution", "run": "exit 1"}],
        },
    }
