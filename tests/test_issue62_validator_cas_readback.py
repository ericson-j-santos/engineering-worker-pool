from dataclasses import replace
from hashlib import sha256

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts.issue62_validator_cas_readback import (
    Binding, CAS, ReadbackBlocked, ReadResult, read_and_sign, verify_receipt,
)

PAYLOAD = b"exact bytes from CAS"
B = Binding("1"*40, "2"*40, sha256(PAYLOAD).hexdigest(), len(PAYLOAD),
            "task-62", "run-300", 7, "a"*64, "builder-app", "validator-app")
R = ReadResult(B.validator_id, B.cas_commit, PAYLOAD)


def current(_):
    pass


def test_one_exact_get_then_receipt():
    key = Ed25519PrivateKey.generate()
    calls = []
    def get(*args):
        calls.append(args)
        return R
    receipt = read_and_sign(B, get_exact=get, assert_current=current, sign=key.sign)
    verify_receipt(B, receipt, trusted_key=key.public_key(), assert_current=current)
    assert calls == [(CAS, B.cas_commit, B.digest, B.size)]


@pytest.mark.parametrize("result", [
    replace(R, principal=B.builder_id), replace(R, principal="ericson-j-santos"),
    replace(R, commit="3"*40), replace(R, data=b"x"*B.size), replace(R, data=b""),
])
def test_invalid_read_never_signed(result):
    with pytest.raises(ReadbackBlocked):
        read_and_sign(B, get_exact=lambda *_: result, assert_current=current,
                      sign=lambda _: pytest.fail("must not sign"))


@pytest.mark.parametrize("change", [
    {"source_sha":"3"*40}, {"cas_commit":"3"*40}, {"digest":"b"*64},
    {"challenge":"b"*64}, {"fence":8}, {"run_id":"run-301"}, {"task_id":"task-63"},
    {"validator_id":"another-reader"}, {"builder_id":"another-builder"}, {"size":14},
])
def test_receipt_cannot_bind_other_run_or_object(change):
    key = Ed25519PrivateKey.generate()
    receipt = read_and_sign(B, get_exact=lambda *_: R, assert_current=current, sign=key.sign)
    with pytest.raises(ReadbackBlocked):
        verify_receipt(replace(B, **change), receipt, trusted_key=key.public_key(), assert_current=current)


@pytest.mark.parametrize("invalid", [
    replace(B, validator_id=B.builder_id), replace(B, validator_id="Validator-App"),
    replace(B, validator_id="60470500"), replace(B, cas_commit="main"),
    replace(B, fence=True), replace(B, size=16*1024*1024+1),
])
def test_invalid_binding_fails_before_read(invalid):
    with pytest.raises(ReadbackBlocked):
        read_and_sign(invalid, get_exact=lambda *_: pytest.fail("must not read"),
                      assert_current=current, sign=lambda _: pytest.fail("must not sign"))


def test_lease_loss_before_signature():
    def stale_after_read(_):
        if seen:
            raise ReadbackBlocked("lease lost")
    def get(*_):
        seen.append(True)
        return R
    seen = []
    with pytest.raises(ReadbackBlocked):
        read_and_sign(B, get_exact=get, assert_current=stale_after_read,
                      sign=lambda _: pytest.fail("must not sign"))


def test_different_key_cannot_validate():
    key = Ed25519PrivateKey.generate()
    receipt = read_and_sign(B, get_exact=lambda *_: R, assert_current=current, sign=key.sign)
    with pytest.raises(ReadbackBlocked):
        verify_receipt(B, receipt, trusted_key=Ed25519PrivateKey.generate().public_key(), assert_current=current)
