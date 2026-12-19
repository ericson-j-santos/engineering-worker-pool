"""First proof: reserve TODO-75, reread AGUARDANDO_ASSINATURA, Builder empty."""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.repair_admission import AdmissionBlocked, FileReceiptStore, admit_repair
from app.repair_reservation import (
    STATE_RELEASED, STATE_WAITING, ReservationStore,
    release_with_receipt, reserve_without_release,
)

BASE = "289344c14f6ae8436232d44752b87afffc92736d"
NOW = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)
REQ = {
    "operation": "repair.apply.v1",
    "repository": "ericson-j-santos/desktop-pc24x7-runtime",
    "issue": 75,
    "base_sha": BASE,
    "artifact_sha256": "a" * 64,
    "environment": "DEV",
    "correlation_id": "todo75-pilot-1",
    "idempotency_key": "todo75-reserve-1",
    "requester_id": "requester",
    "builder_id": "builder",
    "validator_id": "validator",
}


def expect_blocked(fn, code):
    try:
        fn()
    except AdmissionBlocked as exc:
        assert str(exc) == code, (str(exc), code)
        return
    raise AssertionError(f"expected {code}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        store = ReservationStore(Path(tmp) / "dev-isolated")
        rec = reserve_without_release(REQ, expected_base_sha=BASE,
                                      store=store, now=NOW)
        assert rec["state"] == STATE_WAITING
        assert rec["builder_released"] is False and rec["job_enqueued"] is False
        # First proof: reread same item, Builder received nothing.
        again = store.read(REQ["idempotency_key"])
        assert again["state"] == STATE_WAITING
        assert store.builder_inbox() == []
        # Replay does not duplicate.
        replay = reserve_without_release(REQ, expected_base_sha=BASE,
                                         store=store, now=NOW)
        assert replay["fencing_token"] == rec["fencing_token"]
        assert len(list((Path(tmp) / "dev-isolated").glob("*.json"))) == 1
        # Transition without a valid receipt is rejected.
        key = Ed25519PrivateKey.generate()
        expect_blocked(
            lambda: release_with_receipt(
                REQ["idempotency_key"], {"signature": "AAAA"},
                public_key=key.public_key(), store=store, now=NOW),
            "repair_receipt_algorithm_unknown")
        assert store.read(REQ["idempotency_key"])["state"] == STATE_WAITING
        assert store.builder_inbox() == []
        # Valid fresh receipt releases exactly once.
        receipt = admit_repair(REQ, expected_base_sha=BASE,
                               signer_id="signer", private_key=key,
                               store=FileReceiptStore(Path(tmp) / "receipts"),
                               now=NOW)
        released = release_with_receipt(
            REQ["idempotency_key"], receipt,
            public_key=key.public_key(), store=store, now=NOW)
        assert released["state"] == STATE_RELEASED
        assert len(store.builder_inbox()) == 1
        expect_blocked(
            lambda: release_with_receipt(
                REQ["idempotency_key"], receipt,
                public_key=key.public_key(), store=store, now=NOW),
            "repair_reservation_not_waiting")
        # Expired receipt cannot release a fresh reservation.
        req2 = {**REQ, "correlation_id": "todo75-pilot-2",
                "idempotency_key": "todo75-reserve-2"}
        reserve_without_release(req2, expected_base_sha=BASE,
                                store=store, now=NOW)
        receipt2 = admit_repair(req2, expected_base_sha=BASE,
                                signer_id="signer", private_key=key,
                                store=FileReceiptStore(Path(tmp) / "receipts"),
                                now=NOW)
        expect_blocked(
            lambda: release_with_receipt(
                req2["idempotency_key"], receipt2,
                public_key=key.public_key(), store=store,
                now=NOW + timedelta(minutes=6)),
            "repair_receipt_expired")
        # Receipt from another reservation does not release this one.
        req3 = {**REQ, "correlation_id": "todo75-pilot-3",
                "idempotency_key": "todo75-reserve-3"}
        req4 = {**REQ, "correlation_id": "todo75-pilot-4",
                "idempotency_key": "todo75-reserve-4"}
        reserve_without_release(req3, expected_base_sha=BASE,
                                store=store, now=NOW)
        reserve_without_release(req4, expected_base_sha=BASE,
                                store=store, now=NOW)
        receipt4 = admit_repair(req4, expected_base_sha=BASE,
                                signer_id="signer", private_key=key,
                                store=FileReceiptStore(Path(tmp) / "receipts"),
                                now=NOW)
        expect_blocked(
            lambda: release_with_receipt(
                req3["idempotency_key"], receipt4,
                public_key=key.public_key(), store=store, now=NOW),
            "repair_reservation_receipt_binding_invalid")
        assert store.read(req3["idempotency_key"])["state"] == STATE_WAITING
        # Superseded reservation: lease expires, new generation reserves,
        # the old receipt no longer releases it.
        req5 = {**REQ, "correlation_id": "todo75-pilot-5",
                "idempotency_key": "todo75-reserve-5"}
        old = reserve_without_release(req5, expected_base_sha=BASE,
                                      store=store, now=NOW,
                                      lease=timedelta(minutes=1))
        receipt5 = admit_repair(req5, expected_base_sha=BASE,
                                signer_id="signer", private_key=key,
                                store=FileReceiptStore(Path(tmp) / "receipts"),
                                now=NOW)
        later = NOW + timedelta(minutes=2)
        fresh = reserve_without_release(req5, expected_base_sha=BASE,
                                        store=store, now=later)
        assert fresh["generation"] == old["generation"] + 1
        assert fresh["fencing_token"] != old["fencing_token"]
        assert fresh["state"] == STATE_WAITING
        expect_blocked(
            lambda: release_with_receipt(
                req5["idempotency_key"], receipt5,
                public_key=key.public_key(), store=store, now=later),
            "repair_reservation_receipt_binding_invalid")
        assert store.read(req5["idempotency_key"])["state"] == STATE_WAITING
        # Concurrency: separate store instances (as separate processes
        # would open) racing with the same valid receipt release once.
        import threading
        req6 = {**REQ, "correlation_id": "todo75-pilot-6",
                "idempotency_key": "todo75-reserve-6"}
        reserve_without_release(req6, expected_base_sha=BASE,
                                store=store, now=NOW)
        receipt6 = admit_repair(req6, expected_base_sha=BASE,
                                signer_id="signer", private_key=key,
                                store=FileReceiptStore(Path(tmp) / "receipts"),
                                now=NOW)
        outcomes = []

        def attempt():
            own = ReservationStore(Path(tmp) / "dev-isolated")
            try:
                release_with_receipt(req6["idempotency_key"], receipt6,
                                     public_key=key.public_key(),
                                     store=own, now=NOW)
                outcomes.append("released")
            except AdmissionBlocked as exc:
                outcomes.append(str(exc))

        threads = [threading.Thread(target=attempt) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert outcomes.count("released") == 1, outcomes
        assert outcomes.count("repair_reservation_not_waiting") == 7, outcomes
        released_items = [i for i in store.builder_inbox()
                          if i["idempotency_key"] == req6["idempotency_key"]]
        assert len(released_items) == 1
    print("11 reservation tests passed")


if __name__ == "__main__":
    main()
