"""Reserve a typed repair WITHOUT releasing it to the Builder.

The common queue entry cannot guarantee this block: enqueueing hands the
item to an executor. This operation instead persists the item in state
AGUARDANDO_ASSINATURA with lease and fencing, in an isolated DEV
controller instance (own config, own store, never the common queue).
Nothing is enqueued and the Builder receives nothing. Release is an
explicit state transition that only succeeds with a valid, fresh signed
receipt (see repair_admission.verify_receipt) bound to the same item,
and it releases exactly once.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from app.repair_admission import AdmissionBlocked, validate_request, verify_receipt

STATE_WAITING = "AGUARDANDO_ASSINATURA"
STATE_RELEASED = "LIBERADO_PARA_BUILDER"
INSTANCE_DEV_ISOLATED = "dev-isolated"


def _require(cond: bool, code: str) -> None:
    if not cond:
        raise AdmissionBlocked(code)


class ReservationStore:
    """Durable per-item records in the isolated instance directory."""

    def __init__(self, directory: str | Path) -> None:
        self._dir = Path(directory)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, idempotency_key: str) -> Path:
        name = hashlib.sha256(idempotency_key.encode()).hexdigest()
        return self._dir / f"{name}.json"

    def create(self, record: dict[str, Any]) -> dict[str, Any]:
        """Atomically create; replay returns the existing record."""
        path = self._path(record["idempotency_key"])
        with self._lock:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                return self.read(record["idempotency_key"])
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(record, fh, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            return self.read(record["idempotency_key"])

    def read(self, idempotency_key: str) -> dict[str, Any]:
        path = self._path(idempotency_key)
        _require(path.exists(), "repair_reservation_not_found")
        return json.loads(path.read_text(encoding="utf-8"))

    def update(self, record: dict[str, Any]) -> dict[str, Any]:
        path = self._path(record["idempotency_key"])
        with self._lock:
            current = self.read(record["idempotency_key"])
            _require(current["fencing_token"] == record["fencing_token"],
                     "repair_reservation_fencing_stale")
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
            return self.read(record["idempotency_key"])

    def builder_inbox(self) -> list[dict[str, Any]]:
        """What the Builder may pick up: only released items, ever."""
        items = []
        for path in sorted(self._dir.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["state"] == STATE_RELEASED:
                items.append(record)
        return items


def reserve_without_release(request: Mapping[str, Any], *,
                            expected_base_sha: str,
                            store: ReservationStore,
                            lease: timedelta = timedelta(minutes=30),
                            now: datetime | None = None) -> dict[str, Any]:
    """Reserve TODO item in AGUARDANDO_ASSINATURA; enqueue nothing."""
    _require(timedelta(0) < lease <= timedelta(hours=2),
             "repair_reservation_lease_invalid")
    clock = now or datetime.now(timezone.utc)
    _require(clock.tzinfo is not None, "repair_clock_invalid")
    req = validate_request(request, expected_base_sha=expected_base_sha)
    fencing = int(hashlib.sha256(
        f"{req['idempotency_key']}:{clock.isoformat()}".encode()
    ).hexdigest()[:12], 16)
    record = {
        **req,
        "state": STATE_WAITING,
        "instance": INSTANCE_DEV_ISOLATED,
        "builder_released": False,
        "job_enqueued": False,
        "lease_expires_at": (clock + lease).isoformat(),
        "fencing_token": fencing,
        "reserved_at": clock.isoformat(),
    }
    existing = store.create(record)
    # Replay of the same idempotency key returns the same reservation,
    # never a second one and never a released one by side effect.
    _require(existing["correlation_id"] == req["correlation_id"]
             and existing["base_sha"] == req["base_sha"],
             "repair_reservation_replay_conflict")
    return existing


def release_with_receipt(idempotency_key: str, receipt: Mapping[str, Any], *,
                         public_key: Any, store: ReservationStore,
                         now: datetime | None = None) -> dict[str, Any]:
    """Explicit transition AGUARDANDO_ASSINATURA -> LIBERADO, once."""
    record = store.read(idempotency_key)
    _require(record["state"] == STATE_WAITING,
             "repair_reservation_not_waiting")
    body = verify_receipt(
        receipt, public_key=public_key,
        expected_base_sha=record["base_sha"],
        expected_artifact_sha256=record["artifact_sha256"], now=now)
    _require(body["idempotency_key"] == record["idempotency_key"]
             and body["correlation_id"] == record["correlation_id"]
             and body["issue"] == record["issue"]
             and body["repository"] == record["repository"],
             "repair_reservation_receipt_binding_invalid")
    record = {**record, "state": STATE_RELEASED, "builder_released": True,
              "released_at": (now or datetime.now(timezone.utc)).isoformat(),
              "receipt_id": body["receipt_id"]}
    return store.update(record)
