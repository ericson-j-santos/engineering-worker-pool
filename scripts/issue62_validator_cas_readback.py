"""Issue #62: DEV Validator readback contract, not a transport or grant issuer."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from typing import Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CAS = "ericson-j-santos/engineering-artifacts-cas"
DOMAIN = b"EWP62-VALIDATOR-CAS-READBACK-V1\0"
MAX_BYTES = 16 * 1024 * 1024
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
IDENTITY = re.compile(r"[a-z0-9][a-z0-9._:-]{0,127}")
OWNER = {"ericson-j-santos", "60470500"}


class ReadbackBlocked(ValueError):
    pass


def need(ok: bool) -> None:
    if not ok:
        raise ReadbackBlocked("EWP62_INDEPENDENT_CAS_READBACK_BLOCKED")


@dataclass(frozen=True)
class Binding:
    source_sha: str
    cas_commit: str
    digest: str
    size: int
    task_id: str
    run_id: str
    fence: int
    challenge: str
    builder_id: str
    validator_id: str


@dataclass(frozen=True)
class ReadResult:
    """Returned by the trusted CAS adapter; identity is not supplied by the object."""
    principal: str
    commit: str
    data: bytes


def contract(b: Binding) -> bytes:
    need(type(b) is Binding)
    need(all(isinstance(v, str) and HEX40.fullmatch(v) for v in (b.source_sha, b.cas_commit)))
    need(all(isinstance(v, str) and HEX64.fullmatch(v) for v in (b.digest, b.challenge)))
    ids = (b.task_id, b.run_id, b.builder_id, b.validator_id)
    need(all(isinstance(v, str) and IDENTITY.fullmatch(v) for v in ids))
    need(b.builder_id != b.validator_id and not ({b.builder_id, b.validator_id} & OWNER))
    need(type(b.size) is int and 0 < b.size <= MAX_BYTES and type(b.fence) is int and 0 < b.fence < 2**53)
    data = dict(asdict(b), repository=CAS, environment="DEV", issue=62, operation="GET")
    return DOMAIN + json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")


def read_and_sign(
    b: Binding, *,
    get_exact: Callable[[str, str, str, int], ReadResult],
    assert_current: Callable[[Binding], None],
    sign: Callable[[bytes], bytes],
) -> bytes:
    """Ports must be supplied by the protected DEV composition, not by callers."""
    message = contract(b)
    assert_current(b)
    result = get_exact(CAS, b.cas_commit, b.digest, b.size)
    need(type(result) is ReadResult and result.principal == b.validator_id
         and result.commit == b.cas_commit and type(result.data) is bytes
         and len(result.data) == b.size and sha256(result.data).hexdigest() == b.digest)
    assert_current(b)
    signature = sign(message)
    need(type(signature) is bytes and len(signature) == 64)
    return signature


def verify_receipt(
    expected: Binding, signature: bytes, *, trusted_key: Ed25519PublicKey,
    assert_current: Callable[[Binding], None],
) -> None:
    """Expected binding and key come from independent control, not the envelope."""
    message = contract(expected)
    need(type(signature) is bytes and len(signature) == 64)
    assert_current(expected)
    try:
        trusted_key.verify(signature, message)
    except InvalidSignature:
        raise ReadbackBlocked("EWP62_INDEPENDENT_CAS_READBACK_BLOCKED") from None
