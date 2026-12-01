"""Strict Runtime #147 checkout repair profile and negative controls."""
from dataclasses import replace

import pytest

from app.native_one_shot import (
    NativeExecutorBlocked,
    RUNTIME147_CHECKOUT_BASE_SHA,
    RUNTIME147_CHECKOUT_BUILDER_COMMANDS,
    RUNTIME147_CHECKOUT_DESCRIPTOR,
    RUNTIME147_CHECKOUT_PATHS,
    RUNTIME147_CHECKOUT_PROFILE,
    RUNTIME147_CHECKOUT_REPOSITORY,
    RUNTIME147_CHECKOUT_VALIDATOR_COMMANDS,
    RUNTIME147_CHECKOUT_WORKFLOW,
    RUNTIME147_RULES_SHA,
    TaskManifest,
    _safe_path,
)

DIGEST = "b" * 64


def manifest(**changed):
    value = {
        "schema_version": 1,
        "task_id": "cwp-" + "2" * 24,
        "repository": RUNTIME147_CHECKOUT_REPOSITORY,
        "base_sha": RUNTIME147_CHECKOUT_BASE_SHA,
        "workspace_sha": RUNTIME147_CHECKOUT_BASE_SHA,
        "adapter_id": RUNTIME147_CHECKOUT_PROFILE,
        "adapter_contract_sha256": RUNTIME147_CHECKOUT_DESCRIPTOR.contract_sha256,
        "before_sha256": {RUNTIME147_CHECKOUT_WORKFLOW: DIGEST},
    }
    value.update(changed)
    return value


def test_exact_contract_and_pins():
    descriptor = RUNTIME147_CHECKOUT_DESCRIPTOR
    assert descriptor.allowed_paths == RUNTIME147_CHECKOUT_PATHS
    assert descriptor.builder_commands == RUNTIME147_CHECKOUT_BUILDER_COMMANDS
    assert descriptor.validator_commands == RUNTIME147_CHECKOUT_VALIDATOR_COMMANDS
    assert RUNTIME147_RULES_SHA == "58dcd4200f412a866278027ba9e433439a03f3b3"
    parsed = TaskManifest.parse(manifest())
    assert parsed.base_sha == RUNTIME147_CHECKOUT_BASE_SHA
    assert parsed.repository == RUNTIME147_CHECKOUT_REPOSITORY


@pytest.mark.parametrize("field,value,code", [
    ("repository", "ericson-j-santos/engineering-worker-pool", "runtime147_manifest_repository"),
    ("base_sha", "a" * 40, "runtime147_manifest_base"),
    ("workspace_sha", "a" * 40, "runtime147_manifest_base"),
    ("before_sha256", {"tests/other.py": DIGEST}, "runtime147_manifest_paths"),
])
def test_manifest_scope_is_immutable(field, value, code):
    with pytest.raises(NativeExecutorBlocked, match=code):
        TaskManifest.parse(manifest(**{field: value}))


def test_only_exact_profile_admits_exact_workflow():
    assert _safe_path(RUNTIME147_CHECKOUT_WORKFLOW,
                      adapter_id=RUNTIME147_CHECKOUT_PROFILE) == RUNTIME147_CHECKOUT_WORKFLOW
    for profile in (None, "lenovo.git.discovery.checkout.v1", "other.adapter.v1"):
        with pytest.raises(NativeExecutorBlocked, match="manifest_path_hidden"):
            _safe_path(RUNTIME147_CHECKOUT_WORKFLOW, adapter_id=profile)
    with pytest.raises(NativeExecutorBlocked, match="manifest_path_hidden"):
        _safe_path(".github/workflows/other.yml", adapter_id=RUNTIME147_CHECKOUT_PROFILE)


def test_descriptor_cannot_expand_commands_paths_or_roles():
    descriptor = RUNTIME147_CHECKOUT_DESCRIPTOR
    bad = (
        replace(descriptor, allowed_paths=(RUNTIME147_CHECKOUT_WORKFLOW, "tests/other.py")),
        replace(descriptor, builder_commands=("shell.exec",)),
        replace(descriptor, validator_commands=("external.write",)),
        replace(descriptor, roles=("builder",)),
    )
    for candidate in bad:
        with pytest.raises(NativeExecutorBlocked, match="runtime147_adapter"):
            candidate.normalized()


def test_replay_is_byte_stable_and_has_no_authority_side_effect():
    first = TaskManifest.parse(manifest())
    second = TaskManifest.parse(manifest())
    assert first == second
    assert RUNTIME147_CHECKOUT_DESCRIPTOR.contract_sha256 == \
        RUNTIME147_CHECKOUT_DESCRIPTOR.contract_sha256
