import test from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPair, SignJWT } from 'jose';
import { qualifiesReviewToken } from './issue62-verify-review-token.mjs';

const trusted = await generateKeyPair('RS256');
const unrelated = await generateKeyPair('RS256');
const resolver = async () => trusted.publicKey;
const now = 1800000000;
const repo = 'ericson-j-santos/engineering-worker-pool';
const env = 'ewp62-cas-read-dev';
const ref = 'refs/heads/review/issue62-dev-admission-disabled-20261211';
const workflowSha = 'a'.repeat(40), candidateSha = 'b'.repeat(40);
const control = {workflowSha, candidateSha, observedCandidateSha: candidateSha,
  actor: 'fixture-bot', actorId: '1234', runId: '4567', environmentId: '30428456015'};
const claims = { iss: 'https://token.actions.githubusercontent.com',
  aud: 'urn:engineering-worker-pool:issue62:cas-read:v1',
  repository: repo, repository_id: '1384155635', repository_owner_id: '60470500',
  environment: env, sub: `repo:${repo}:environment:${env}`,
  event_name: 'workflow_dispatch', runner_environment: 'self-hosted', ref, ref_type: 'branch',
  workflow_ref: `${repo}/.github/workflows/issue62-dev-admission-review.yml@${ref}`,
  workflow_sha: workflowSha, sha: workflowSha, actor: control.actor, actor_id: control.actorId,
  run_id: control.runId, run_attempt: '1', iat: now-10, nbf: now-10, exp: now+120 };
function sign(changes={}, key=trusted.privateKey, alg='RS256') {
  return new SignJWT({...claims, ...changes}).setProtectedHeader({alg,typ:'JWT'}).sign(key);
}
test('verifies real RSA signature with an isolated key before comparing identity', async () => {
  assert.equal(await qualifiesReviewToken(await sign(), resolver, control, now), true);
});
test('rejects other signing key, algorithm, missing resolver or claims object', async () => {
  const token = await sign();
  for (const [value, key] of [
    [await sign({}, unrelated.privateKey), resolver],
    [await sign({}, new Uint8Array(32), 'HS256'), resolver],
    [token, undefined], [claims, resolver],
  ]) assert.equal(await qualifiesReviewToken(value, key, control, now), false);
});
for (const [name, changes] of Object.entries({
  audience: {aud:'urn:wrong'}, issuer: {iss:'https://wrong.invalid'},
  expired: {exp:now}, future: {nbf:now+1}, lifetime: {exp:now+400},
  wrongWorkflow: {workflow_sha:candidateSha}, wrongRun: {run_id:'89'},
  wrongEnvironment: {environment:'ewp61-validator-read-dev'},
})) {
  test(`rejects signed token with ${name}`, async () => {
    assert.equal(await qualifiesReviewToken(await sign(changes), resolver, control, now), false);
  });
}
test('valid signature does not override independently observed candidate', async () => {
  assert.equal(await qualifiesReviewToken(await sign(), resolver, {
    ...control, observedCandidateSha: 'c'.repeat(40),
  }, now), false);
});
