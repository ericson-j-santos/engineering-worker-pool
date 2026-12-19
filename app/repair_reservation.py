"""Reserve a typed repair WITHOUT releasing it to the Builder.

The common queue entry cannot guarantee this block: enqueueing hands the
item to an executor. This operation instead persists the item in state
AGUARDANDO_ASSINATURA with lease and fencing, in an isolated DEV
controller instance (own config, own store, never the common queue).
Nothing is enqueued and the Builder receives nothing.

Release is bound to the CURRENT reservation: the signed receipt must
match the live record field by field (repository, issue, correlation_id,
idempotency_key, base_sha, artifact_sha256, segregated identities), must
have been issued for this reservation generation (not before it was
reserved, so a receipt from a superseded reservation is rejected), and
the lease must still be live. The transition itself is an atomic
compare-and-swap on (state, fencing_token) under a cross-process file
lock, so concurrent processes holding the same valid receipt produce
exactly one release; the others get a replay rejection.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from app.repair_admission import AdmissionBlocked, validate_request, verify_receipt

STATE_WAITING = "AGUARDANDO_ASSINATURA"
STATE_RELEASED = "LIBERADO_PARA_BUILDER"
INSTANCE_DEV_ISOLATED = "dev-isolated"
_LOCK_TIMEOUT = 10.0


def _require(cond: bool, code: str) -> None:
    if not cond:
        raise AdmissionBlocked(code)


def _parse(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise AdmissionBlocked("repair_reservation_time_invalid") from None
    _require(parsed.tzinfo is not None, "repair_reservation_time_invalid")
    return parsed


class ReservationStore:
    """Durable per-item records in the isolated instance directory."""

    def __init__(self, directory: str | Path) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, idempotency_key: str) -> Path:
        name = hashlib.sha256(idempotency_key.encode()).hexdigest()
        return self._dir / f"{name}.json"

    @contextmanager
    def _locked(self, idempotency_key: str) -> Iterator[None]:
        """Cross-process exclusive lock via O_CREAT|O_EXCL lock file.

        Works on POSIX and Windows; a threading.Lock alone cannot stop
        two processes from both releasing the same reservation.
        """
        lock_path = self._path(idempotency_key).with_suffix(".lock")
        deadline = time.monotonic() + _LOCK_TIMEOUT
        fd = None
        while fd is None:
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                _require(time.monotonic() < deadline,
                         "repair_reservation_lock_timeout")
                time.sleep(0.005)
        try:
            yield
        finally:
            os.close(fd)
            lock_path.unlink(missing_ok=True)

    def _write(self, record: dict[str, Any]) -> dict[str, Any]:
        path = self._path(record["idempotency_key"])
        tmp = path.with_name(
            f".{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(record, fh, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return self.read(record["idempotency_key"])

    def create(self, record: dict[str, Any]) -> dict[str, Any]:
        """Atomically create; replay returns the existing record."""
        path = self._path(record["idempotency_key"])
        with self._locked(record["idempotency_key"]):
            if path.exists():
                return self.read(record["idempotency_key"])
            return self._write(record)

    def read(self, idempotency_key: str) -> dict[str, Any]:
        path = self._path(idempotency_key)
        _require(path.exists(), "repair_reservation_not_found")
        return json.loads(path.read_text(encoding="utf-8"))

    def compare_and_swap(self, idempotency_key: str, *,
                         expected_state: str, expected_fencing_token: int,
                         updates: Mapping[str, Any],
                         mismatch_code: str) -> dict[str, Any]:
        """Atomic transition: apply updates only if the live record still
        has the expected state and fencing token, under the file lock."""
        with self._locked(idempotency_key):
            current = self.read(idempotency_key)
            _require(current["state"] == expected_state
                     and current["fencing_token"] == expected_fencing_token,
                     mismatch_code)
            return self._write({**current, **updates})

    def builder_inbox(self) -> list[dict[str, Any]]:
        """What the Builder may pick up: only released items, ever."""
        items = []
        for path in sorted(self._dir.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["state"] == STATE_RELEASED:
                items.append(record)
        return items


def _new_record(req: Mapping[str, Any], clock: datetime,
                lease: timedelta, generation: int) -> dict[str, Any]:
    fencing = int(hashlib.sha256(
        f"{req['idempotency_key']}:{generation}:{clock.isoformat()}".encode()
    ).hexdigest()[:12], 16)
    return {
        **req,
        "state": STATE_WAITING,
        "instance": INSTANCE_DEV_ISOLATED,
        "builder_released": False,
        "job_enqueued": False,
        "generation": generation,
        "reservation_id": hashlib.sha256(
            f"{req['idempotency_key']}:{fencing}:{clock.isoformat()}"
            .encode()).hexdigest(),
        "lease_expires_at": (clock + lease).isoformat(),
        "fencing_token": fencing,
        "reserved_at": clock.isoformat(),
    }


def reserve_without_release(request: Mapping[str, Any], *,
                            expected_base_sha: str,
                            store: ReservationStore,
                            lease: timedelta = timedelta(minutes=30),
                            now: datetime | None = None) -> dict[str, Any]:
    """Reserve TODO item in AGUARDANDO_ASSINATURA; enqueue nothing.

    Replay of a live reservation returns it unchanged. A waiting
    reservation whose lease expired is superseded by a new generation
    with a new fencing token, which invalidates earlier receipts.
    """
    _require(timedelta(0) < lease <= timedelta(hours=2),
             "repair_reservation_lease_invalid")
    clock = now or datetime.now(timezone.utc)
    _require(clock.tzinfo is not None, "repair_clock_invalid")
    req = validate_request(request, expected_base_sha=expected_base_sha)
    existing = store.create(_new_record(req, clock, lease, generation=1))
    _require(existing["correlation_id"] == req["correlation_id"]
             and existing["base_sha"] == req["base_sha"]
             and existing["artifact_sha256"] == req["artifact_sha256"],
             "repair_reservation_replay_conflict")
    if (existing["state"] == STATE_WAITING
            and _parse(existing["lease_expires_at"]) <= clock):
        fresh = _new_record(req, clock, lease,
                            generation=int(existing.get("generation", 1)) + 1)
        return store.compare_and_swap(
            req["idempotency_key"], expected_state=STATE_WAITING,
            expected_fencing_token=existing["fencing_token"],
            updates=fresh, mismatch_code="repair_reservation_replay_conflict")
    return existing


_BINDING_FIELDS = (
    "operation", "repository", "issue", "base_sha", "artifact_sha256",
    "environment", "correlation_id", "idempotency_key",
    "requester_id", "builder_id", "validator_id",
)


def release_with_receipt(idempotency_key: str, receipt: Mapping[str, Any], *,
                         public_key: Any, store: ReservationStore,
                         now: datetime | None = None) -> dict[str, Any]:
    """Explicit transition AGUARDANDO_ASSINATURA -> LIBERADO, once.

    The receipt must be bound to the current reservation generation and
    the transition is an atomic compare-and-swap, so concurrent
    processes cannot both release.
    """
    clock = now or datetime.now(timezone.utc)
    record = store.read(idempotency_key)
    _require(record["state"] == STATE_WAITING,
             "repair_reservation_not_waiting")
    _require(clock < _parse(record["lease_expires_at"]),
             "repair_reservation_expired")
    body = verify_receipt(
        receipt, public_key=public_key,
        expected_base_sha=record["base_sha"],
        expected_artifact_sha256=record["artifact_sha256"], now=clock)
    _require(all(body.get(field) == record[field]
                 for field in _BINDING_FIELDS),
             "repair_reservation_receipt_binding_invalid")
    # Issued for THIS reservation: a receipt predating the current
    # generation belongs to a superseded reservation and is rejected.
    _require(_parse(body["issued_at"]) >= _parse(record["reserved_at"])
             and _parse(body["issued_at"]) < _parse(record["lease_expires_at"]),
             "repair_reservation_receipt_binding_invalid")
    return store.compare_and_swap(
        idempotency_key, expected_state=STATE_WAITING,
        expected_fencing_token=record["fencing_token"],
        updates={"state": STATE_RELEASED, "builder_released": True,
                 "released_at": clock.isoformat(),
                 "receipt_id": body["receipt_id"],
                 "reservation_id": record.get("reservation_id")},
        mismatch_code="repair_reservation_not_waiting")
