# Repair admission receipt — requirements

Scope: `app/repair_admission.py`, `tests/test_repair_admission.py`, this spec.

- Typed operation only: `repair.apply.v1` with repository, issue/TODO,
  base_sha, artifact_sha256, environment=DEV, correlation_id,
  idempotency_key and segregated requester/builder/validator identities.
- Free text, unknown fields, divergent base SHA, non-DEV environment and
  non-segregated identities (including the signer) are rejected fail-closed.
- Admission emits a signed, verifiable, single-use receipt binding identity,
  operation, SHA, artifact hash, environment, expiry, exclusive reservation
  (max_in_flight=1, fencing required) and policy. Signing key is injected by
  the protected environment at runtime; never in Git, logs or requests.
- Replay and concurrent admission for the same idempotency key are rejected;
  tampered or expired receipts fail verification.
- No Builder/Validator dispatch, merge, deploy or physical execution in this
  change. The TODO-75 pilot artifact (desktop-pc24x7-runtime commit
  289344c14f6ae8436232d44752b87afffc92736d) crosses this flow once the
  protected signer on the host is bound to this operation and a durable
  receipt store replaces the in-memory reference store.
