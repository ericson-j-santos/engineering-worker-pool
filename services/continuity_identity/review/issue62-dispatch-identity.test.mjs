import test from 'node:test';
import assert from 'node:assert/strict';
import { matchesReviewIdentity } from './issue62-dispatch-identity.mjs';
const repo = 'ericson-j-santos/engineering-worker-pool';
const ref = 'refs/heads/review/issue62-dev-admission-disabled-20261211';
const A = 'a'.repeat(40), B = 'b'.repeat(40);
const control = { workflowSha: A, candidateSha: B, observedCandidateSha: B,
  environmentId: '30428456015', actor: 'fixture-bot', actorId: '1234', runId: '321' };
const claims = { iss: 'https://token.actions.githubusercontent.com',
  aud: 'urn:engineering-worker-pool:issue62:cas-read:v1',
  repository: repo, repository_id: '1384155635', repository_owner_id: '60470500',
  environment: 'ewp62-cas-read-dev', sub: `repo:${repo}:environment:ewp62-cas-read-dev`,
  event_name: 'workflow_dispatch', runner_environment: 'self-hosted', ref, ref_type: 'branch',
  workflow_ref: `${repo}/.github/workflows/issue62-dev-admission-review.yml@${ref}`,
  workflow_sha: A, sha: A, actor: 'fixture-bot', actor_id: '1234', run_id: '321',
  run_attempt: '1', iat: 990, nbf: 990, exp: 1100 };
test('matches exact review identity with a separately observed candidate', () => {
  assert.equal(matchesReviewIdentity(claims, control, 1000), true);
});
for (const [key, value] of Object.entries({
  iss: 'wrong', aud: 'wrong', repository: 'other/repo', repository_id: '1',
  repository_owner_id: '2', environment: 'ewp61-validator-read-dev', sub: 'wrong',
  ref: 'refs/heads/main', ref_type: 'tag', workflow_ref: 'wrong', workflow_sha: B,
  sha: B, event_name: 'pull_request', runner_environment: 'github-hosted',
  actor: 'other-bot', actor_id: '555', run_id: '322', run_attempt: '2',
  job_workflow_ref: claims.workflow_ref, job_workflow_sha: A, iat: 1001,
  nbf: 1001, exp: 1291,
})) {
  test(`rejects wrong ${key}`, () => {
    assert.equal(matchesReviewIdentity({...claims, [key]: value}, control, 1000), false);
  });
}
for (const [key, value] of Object.entries({
  observedCandidateSha: A, candidateSha: A, workflowSha: B, environmentId: '28785694978',
  actorId: '60470500', actor: 'ericson-j-santos', runId: '322',
})) {
  test(`rejects wrong independent control: ${key}`, () => {
    assert.equal(matchesReviewIdentity(claims, {...control, [key]: value}, 1000), false);
  });
}
test('rejects an expired identity', () => {
  assert.equal(matchesReviewIdentity(claims, control, 1100), false);
});
