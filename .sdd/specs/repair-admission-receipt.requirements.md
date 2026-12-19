# Repair admission receipt — requirements

Scope: `app/repair_admission.py`, `tests/test_repair_admission.py`, this spec.

- Typed operation only: `repair.apply.v1` with repository, issue/TODO,
  base_sha, artifact_sha256, environment=DEV, correlation_id,
  idempotency_key and segregated requester/builder/validator identities.
- Free text, unknown fields, divergent base SHA, non-DEV environment and
  non-segregated identities (including the signer) are rejected fail-closed.
- Asymmetric signature, hybrid two-phase signer: Ed25519 for the pilot
  phase (private key protected by DPAPI under the dedicated signer service
  account on the host, residual limit declared: whoever compromises that
  account can copy the private key) and ECDSA P-256 with SHA-256 for the
  target phase (private key non-exportable in the host TPM). The receipt
  body declares `signature_algorithm`; unknown algorithms and any mismatch
  between the declared algorithm and the key presented are rejected
  fail-closed, as are non-P-256 curves. The private key exists only in the
  protected signer on the host; verification uses the public key alone, so
  a verifier cannot forge a receipt. No key material in Git, logs or
  requests; tests generate ephemeral pairs in runtime.
- Durable reservation store on disk, outside the repository: one atomically
  created record per idempotency key (O_CREAT|O_EXCL, fsync, readback), so
  replay and concurrent admission stay rejected across restarts/processes.
- Receipt validity is capped at five minutes: admission rejects a longer
  TTL and verification rejects an overlong or expired window.
- The receipt binds identity, operation, SHA, artifact hash, environment,
  expiry, exclusive reservation (max_in_flight=1, fencing required) and
  policy; tampered receipts fail verification.
- No Builder/Validator dispatch, merge, deploy or physical execution in this
  change. The TODO-75 pilot artifact (desktop-pc24x7-runtime commit
  289344c14f6ae8436232d44752b87afffc92736d) crosses this flow once the
  protected signer on the host is bound to this operation.
