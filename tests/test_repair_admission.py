"""Asymmetric signing, durable store, TTL cap and replay proof.

Keys are ephemeral pairs generated in runtime; no key material is stored.
"""
import hashlib
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.repair_admission import (
    AdmissionBlocked, FileReceiptStore, admit_repair, verify_receipt,
)

BASE = "289344c14f6ae8436232d44752b87afffc92736d"  # TODO-75 pilot artifact commit
ARTIFACT = hashlib.sha256(b"todo-75-pilot").hexdigest()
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


class RepairAdmissionTest(unittest.TestCase):
    def setUp(self):
        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key()
        self.tmp = tempfile.TemporaryDirectory()
        self.store_dir = Path(self.tmp.name) / "receipts"

    def tearDown(self):
        self.tmp.cleanup()

    def store(self):
        return FileReceiptStore(self.store_dir)

    def admit(self, store=None, req=None, **kw):
        return admit_repair(req or request(), expected_base_sha=BASE,
                            signer_id="protected-signer",
                            private_key=self.private_key,
                            store=store or self.store(), now=NOW, **kw)

    def verify(self, receipt, **kw):
        return verify_receipt(receipt, public_key=self.public_key,
                              expected_base_sha=BASE,
                              expected_artifact_sha256=ARTIFACT,
                              now=kw.pop("now", NOW), **kw)

    def test_positive_receipt_verifies_with_public_key_only(self):
        body = self.verify(self.admit())
        self.assertEqual(body["issue"], 75)
        self.assertTrue(body["fencing_required"] and body["single_use"])
        self.assertFalse(body["builder_started"])

    def test_public_key_cannot_sign(self):
        with self.assertRaises(AdmissionBlocked):
            admit_repair(request(), expected_base_sha=BASE,
                         signer_id="protected-signer",
                         private_key=self.public_key,
                         store=self.store(), now=NOW)

    def test_wrong_public_key_rejected(self):
        receipt = self.admit()
        other = Ed25519PrivateKey.generate().public_key()
        with self.assertRaises(AdmissionBlocked):
            verify_receipt(receipt, public_key=other, expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)

    def test_free_text_and_unknown_fields_rejected(self):
        with self.assertRaises(AdmissionBlocked):
            self.admit(req={**request(), "command": "run anything"})
        with self.assertRaises(AdmissionBlocked):
            self.admit(req=request(operation="please fix it"))

    def test_divergent_sha_and_non_dev_rejected(self):
        with self.assertRaises(AdmissionBlocked):
            self.admit(req=request(base_sha="0" * 40))
        with self.assertRaises(AdmissionBlocked):
            self.admit(req=request(environment="PROD"))

    def test_identities_must_be_segregated(self):
        with self.assertRaises(AdmissionBlocked):
            self.admit(req=request(validator_id="builder-lenovo"))
        with self.assertRaises(AdmissionBlocked):
            admit_repair(request(), expected_base_sha=BASE,
                         signer_id="builder-lenovo",
                         private_key=self.private_key,
                         store=self.store(), now=NOW)

    def test_replay_rejected_after_store_restart(self):
        self.admit()
        # A fresh store object over the same directory simulates a restart:
        # the durable record must still block the same idempotency key.
        with self.assertRaises(AdmissionBlocked):
            self.admit(store=self.store())

    def test_concurrent_admission_only_one_wins(self):
        results = []

        def attempt():
            try:
                self.admit(store=self.store()); results.append("admitted")
            except AdmissionBlocked:
                results.append("blocked")

        threads = [threading.Thread(target=attempt) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(results.count("admitted"), 1)
        self.assertEqual(len(list(self.store_dir.glob("*.json"))), 1)

    def test_ttl_above_five_minutes_rejected(self):
        with self.assertRaises(AdmissionBlocked):
            self.admit(ttl=timedelta(minutes=5, seconds=1))
        with self.assertRaises(AdmissionBlocked):
            self.admit(ttl=timedelta(days=7))

    def test_tampered_expired_and_overlong_receipt_rejected(self):
        receipt = self.admit()
        with self.assertRaises(AdmissionBlocked):
            self.verify({**receipt, "issue": 76})
        with self.assertRaises(AdmissionBlocked):
            self.verify(receipt, now=NOW + timedelta(minutes=5, seconds=1))
        # Even a validly signed receipt is rejected if its window exceeds
        # the five-minute cap.
        forged_window = dict(receipt)
        forged_window["expires_at"] = (NOW + timedelta(hours=1)).isoformat()
        body = {k: v for k, v in forged_window.items() if k != "signature"}
        import base64, json
        forged_window["signature"] = base64.b64encode(self.private_key.sign(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode())).decode()
        with self.assertRaises(AdmissionBlocked):
            self.verify(forged_window)

    # --- Hybrid signer: ECDSA P-256 (target/TPM phase) alongside Ed25519 ---

    def admit_ecdsa(self, store=None, req=None, **kw):
        key = ec.generate_private_key(ec.SECP256R1())
        receipt = admit_repair(req or request(), expected_base_sha=BASE,
                               signer_id="protected-signer", private_key=key,
                               store=store or self.store(), now=NOW, **kw)
        return key, receipt

    def test_ecdsa_receipt_verifies_with_public_key_only(self):
        key, receipt = self.admit_ecdsa()
        self.assertEqual(receipt["signature_algorithm"], "ecdsa-p256-sha256")
        body = verify_receipt(receipt, public_key=key.public_key(),
                              expected_base_sha=BASE,
                              expected_artifact_sha256=ARTIFACT, now=NOW)
        self.assertEqual(body["issue"], 75)

    def test_ecdsa_tampered_signature_rejected(self):
        key, receipt = self.admit_ecdsa()
        with self.assertRaises(AdmissionBlocked):
            verify_receipt({**receipt, "issue": 76},
                           public_key=key.public_key(), expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)
        other = ec.generate_private_key(ec.SECP256R1()).public_key()
        with self.assertRaises(AdmissionBlocked):
            verify_receipt(receipt, public_key=other, expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)

    def test_algorithm_swap_between_ed25519_and_ecdsa_rejected(self):
        # Ed25519 receipt relabelled as ECDSA, and vice versa, must fail even
        # before signature checking; cross-key verification must fail too.
        ed_receipt = self.admit()
        self.assertEqual(ed_receipt["signature_algorithm"], "ed25519")
        key, ec_receipt = self.admit_ecdsa(
            req=request(idempotency_key="todo75:ecdsa:dev",
                        correlation_id="todo75-ecdsa-1"))
        with self.assertRaises(AdmissionBlocked):
            verify_receipt({**ed_receipt,
                            "signature_algorithm": "ecdsa-p256-sha256"},
                           public_key=key.public_key(), expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)
        with self.assertRaises(AdmissionBlocked):
            verify_receipt({**ec_receipt, "signature_algorithm": "ed25519"},
                           public_key=self.public_key, expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)
        with self.assertRaises(AdmissionBlocked):
            verify_receipt(ed_receipt, public_key=key.public_key(),
                           expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)
        with self.assertRaises(AdmissionBlocked):
            verify_receipt({**ed_receipt, "signature_algorithm": "rsa"},
                           public_key=self.public_key, expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT, now=NOW)

    def test_ecdsa_ttl_cap_and_replay_still_enforced(self):
        with self.assertRaises(AdmissionBlocked):
            self.admit_ecdsa(ttl=timedelta(minutes=5, seconds=1))
        key, receipt = self.admit_ecdsa()
        with self.assertRaises(AdmissionBlocked):
            verify_receipt(receipt, public_key=key.public_key(),
                           expected_base_sha=BASE,
                           expected_artifact_sha256=ARTIFACT,
                           now=NOW + timedelta(minutes=5, seconds=1))
        with self.assertRaises(AdmissionBlocked):
            self.admit_ecdsa(store=self.store())

    def test_non_p256_curve_rejected(self):
        key = ec.generate_private_key(ec.SECP384R1())
        with self.assertRaises(AdmissionBlocked):
            admit_repair(request(), expected_base_sha=BASE,
                         signer_id="protected-signer", private_key=key,
                         store=self.store(), now=NOW)


if __name__ == "__main__":
    unittest.main()
