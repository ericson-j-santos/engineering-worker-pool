"""Positive, negative, replay, concurrency and expiry proof for repair admission."""
import hashlib
import threading
import unittest
from datetime import datetime, timedelta, timezone

from app.repair_admission import (
    AdmissionBlocked, InMemoryReceiptStore, admit_repair, verify_receipt,
)

BASE = "289344c14f6ae8436232d44752b87afffc92736d"  # TODO-75 pilot artifact commit
ARTIFACT = hashlib.sha256(b"todo-75-pilot").hexdigest()
KEY = b"test-only-key-not-a-secret-0123456789"
NOW = datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc)


def request(**over):
    req = {
        "operation": "repair.apply.v1",
        "repository": "ericson-j-santos/desktop-pc24x7-runtime",
        "issue": 75, "base_sha": BASE, "artifact_sha256": ARTIFACT,
        "environment": "DEV", "correlation_id": "todo75-pilot-1",
        "idempotency_key": "todo75:289344c:dev",
        "requester_id": "todo-global", "builder_id": "builder-lenovo",
        "validator_id": "validator-independent",
    }
    req.update(over)
    return req


def admit(store=None, req=None, **kw):
    return admit_repair(req or request(), expected_base_sha=BASE,
                        signer_id="protected-signer", signing_key=KEY,
                        store=store or InMemoryReceiptStore(), now=NOW, **kw)


class RepairAdmissionTest(unittest.TestCase):
    def test_positive_receipt_verifies_and_binds_sha_hash(self):
        receipt = admit()
        body = verify_receipt(receipt, signing_key=KEY, expected_base_sha=BASE,
                              expected_artifact_sha256=ARTIFACT, now=NOW)
        self.assertEqual(body["issue"], 75)
        self.assertTrue(body["fencing_required"] and body["single_use"])
        self.assertFalse(body["builder_started"])

    def test_free_text_and_unknown_fields_rejected(self):
        with self.assertRaises(AdmissionBlocked):
            admit(req={**request(), "command": "run anything"})
        with self.assertRaises(AdmissionBlocked):
            admit(req=request(operation="please fix it"))

    def test_divergent_sha_and_non_dev_rejected(self):
        with self.assertRaises(AdmissionBlocked):
            admit(req=request(base_sha="0" * 40))
        with self.assertRaises(AdmissionBlocked):
            admit(req=request(environment="PROD"))

    def test_identities_must_be_segregated(self):
        with self.assertRaises(AdmissionBlocked):
            admit(req=request(validator_id="builder-lenovo"))
        with self.assertRaises(AdmissionBlocked):
            admit_repair(request(), expected_base_sha=BASE,
                         signer_id="builder-lenovo", signing_key=KEY,
                         store=InMemoryReceiptStore(), now=NOW)

    def test_replay_rejected(self):
        store = InMemoryReceiptStore()
        admit(store=store)
        with self.assertRaises(AdmissionBlocked):
            admit(store=store)

    def test_concurrent_admission_only_one_wins(self):
        store, results = InMemoryReceiptStore(), []

        def attempt():
            try:
                admit(store=store); results.append("admitted")
            except AdmissionBlocked:
                results.append("blocked")

        threads = [threading.Thread(target=attempt) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(results.count("admitted"), 1)

    def test_tampered_and_expired_receipt_rejected(self):
        receipt = admit()
        with self.assertRaises(AdmissionBlocked):
            verify_receipt({**receipt, "issue": 76}, signing_key=KEY,
                           expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)
        with self.assertRaises(AdmissionBlocked):
            verify_receipt(receipt, signing_key=KEY, expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT,
                           now=NOW + timedelta(minutes=16))

    def test_missing_key_fails_closed(self):
        with self.assertRaises(AdmissionBlocked):
            admit_repair(request(), expected_base_sha=BASE,
                         signer_id="protected-signer", signing_key=b"",
                         store=InMemoryReceiptStore(), now=NOW)


if __name__ == "__main__":
    unittest.main()
