import test from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync, sign } from "node:crypto";
import { verifyOidcJwt } from "../scripts/ewp61_oidc_verifier.mjs";

const ISSUER = "https://token.actions.githubusercontent.com";
const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const jwk = publicKey.export({ format: "jwk" });
jwk.kid = "test-key";
jwk.alg = "RS256";
jwk.use = "sig";
const discovery = { issuer: ISSUER, jwks_uri: `${ISSUER}/.well-known/jwks` };
const jwks = { keys: [jwk] };
const now = 1_800_000_000;
const sha = "a".repeat(40);
const runId = "123456";

function encode(value) {
  return Buffer.from(JSON.stringify(value)).toString("base64url");
}

function claims(overrides = {}) {
  return {
    iss: ISSUER,
    aud: "ewp61:protected-ingress:28785694978",
    sub: "repo:ericson-j-santos@60470500/engineering-worker-pool@1384155635:environment:ewp61-validator-read-dev",
    repository: "ericson-j-santos/engineering-worker-pool",
    repository_id: "1384155635",
    repository_owner: "ericson-j-santos",
    repository_owner_id: "60470500",
    environment: "ewp61-validator-read-dev",
    actor: "github-actions[bot]",
    actor_id: "41898282",
    event_name: "workflow_dispatch",
    ref: "refs/heads/feat/issue-61-pre-pr-cas-validator-20261108",
    ref_type: "branch",
    sha,
    workflow_ref: "ericson-j-santos/engineering-worker-pool/.github/workflows/ewp61-validator-read.yml@refs/heads/feat/issue-61-pre-pr-cas-validator-20261108",
    workflow_sha: sha,
    run_id: runId,
    run_attempt: "1",
    runner_environment: "github-hosted",
    iat: now - 10,
    nbf: now - 10,
    exp: now + 590,
    ...overrides,
  };
}

function jwt(payload = claims(), header = { alg: "RS256", kid: "test-key", typ: "JWT" }) {
  const unsigned = `${encode(header)}.${encode(payload)}`;
  const signature = sign("RSA-SHA256", Buffer.from(unsigned, "ascii"), privateKey);
  return `${unsigned}.${signature.toString("base64url")}`;
}

function verify(token = jwt(), overrides = {}) {
  return verifyOidcJwt({
    token,
    discovery: overrides.discovery ?? discovery,
    jwks: overrides.jwks ?? jwks,
    expected: { sha, runId },
    nowSeconds: now,
  });
}

test("accepts one signed immutable Environment identity", () => {
  const receipt = verify();
  assert.equal(receipt.actor_id, "41898282");
  assert.equal(receipt.sha, sha);
  assert.equal(receipt.run_id, runId);
});

for (const [label, patch] of [
  ["owner actor", { actor: "ericson-j-santos", actor_id: "60470500" }],
  ["wrong audience", { aud: "other" }],
  ["mutable subject", { sub: "repo:ericson-j-santos/engineering-worker-pool:environment:ewp61-validator-read-dev" }],
  ["wrong environment", { environment: "production" }],
  ["wrong ref", { ref: "refs/heads/main" }],
  ["wrong sha", { sha: "b".repeat(40) }],
  ["rerun", { run_attempt: "2" }],
  ["expired", { exp: now - 1 }],
]) {
  test(`rejects ${label}`, () => assert.throws(() => verify(jwt(claims(patch)))));
}

test("rejects a tampered signature", () => {
  const token = jwt();
  const [header, , signature] = token.split(".");
  const tampered = `${header}.${encode(claims({ actor_id: "60470500" }))}.${signature}`;
  assert.throws(() => verify(tampered), /signature_invalid/);
});

test("rejects an untrusted discovery document", () => {
  assert.throws(() => verify(jwt(), { discovery: { ...discovery, issuer: "https://example.invalid" } }), /discovery_invalid/);
});

test("rejects an ambiguous signing key", () => {
  assert.throws(() => verify(jwt(), { jwks: { keys: [jwk, jwk] } }), /jwk_invalid/);
});

// Additional negative contract: signed test tokens must have coherent NumericDates.
for (const [label, patch] of [
  ["null iat", {iat:null}],
  ["null nbf", {nbf:null}],
  ["string iat", {iat:String(now-10)}],
  ["string nbf", {nbf:String(now-10)}],
  ["string exp", {exp:String(now+590)}],
  ["fractional iat", {iat:now-10.5}],
  ["expiration before issuance", {iat:now+30,exp:now+1}],
  ["not-before after expiration", {nbf:now+30,exp:now+1}],
]) {
  test(`temporal contract rejects ${label}`, () => assert.throws(() => verify(jwt(claims(patch))), /time_invalid/));
}
