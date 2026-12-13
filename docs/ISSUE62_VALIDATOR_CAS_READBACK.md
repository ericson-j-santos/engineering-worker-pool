# EWP #62: independent CAS readback boundary

This DEV review branch does not activate a route or grant access. The authorization
receipt from issue62_cas_read_admission is not a readback receipt. The latter
must come from the separate Validator after it reads the complete artifact.

Protected controller sequence:

1. Obtain the exact #67 HEAD and an authenticated Builder receipt for that
   revision. Derive the immutable CAS commit, content SHA-256 and byte length
   from the protected checkpoint. Keep source SHA and CAS commit separate.
   Do not bind a historical artifact to a later source SHA.
2. Construct Binding exclusively on the controller, with provider-attested
   canonical principal IDs, not aliases. The Validator identity must have only
   scoped read access (no Builder credential, owner credential or fallback).
   The trusted GET adapter pins the repository, object and commit and must cap
   reads before buffering. Its principal comes from authenticated execution,
   never from data stored in the artifact.
3. Bind assert_current to the protected journal. It must raise on an expired
   grant, lease, changed source HEAD, changed fence, or consumed challenge.
   The Validator signs using its own independently provisioned key.
4. Acceptance uses the expected Binding and independently pinned public key.
   The controller must atomically consume the challenge and publish at most
   one receipt under the live fence. Never retry an uncertain publish before
   readback. The contract does not replace that journal or prove the transport.
5. Until the existing broker can resolve that exact scope and identity, keep
   the route disabled. No change to main, Environment, CAS ACLs or old Qwen7B
   workflows is needed to review this branch. Removing a future DEV binding
   must return to the default deny state without affecting other PRs.

The historical diagnostic OIDC run does not grant CAS access. Local tests use
fixtures and disposable keys; they do not establish operational independence.
