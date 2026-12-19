# Repair signer on the 954 runner — phase 1

Manual `workflow_dispatch` only, typed inputs only, never free text.
The workflow runs on the self-hosted 954 runner and invokes the signer
scheduled task under the dedicated signer account; the runner account
never reads the key blob. Only public evidence is published: receipt,
receipt hash, correlation_id and public-key verification result.

Phase 1: Ed25519 private key generated inside the host, protected by
DPAPI in the signer account's CurrentUser scope, durable receipt store
outside the repository, TTL at most 300 seconds, fail closed without
key, store or valid contract.

Residual limit, declared: whoever compromises the signer service
account can decrypt and copy the private key. Protection is
account/ACL/DPAPI, not hardware.

Phase 2 migration: ECDSA P-256 key in the TPM (Microsoft Platform
Crypto Provider, export disabled), new key_id, public key distributed
to verifiers, Ed25519 public key revoked for new receipts without
erasing receipt history. The receipt already declares its algorithm,
so both phases coexist in `repair.apply.v1`.

Acceptance on the host, not only CI: installer idempotent, another
local account cannot read blob/store, replay rejected after service
and machine restart, receipt verified with the public key only.
