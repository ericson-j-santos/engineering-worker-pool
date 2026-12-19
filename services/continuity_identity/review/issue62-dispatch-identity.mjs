// Offline review predicate only. Not imported by the broker entry point.
// Caller must supply independently verified GitHub claims and protected control
// evidence. This function does not verify JWTs, admit a grant, or dispatch.
const REPOSITORY = 'ericson-j-santos/engineering-worker-pool';
const REF = 'refs/heads/review/issue62-dev-admission-disabled-20261211';
const ENV = 'ewp62-cas-read-dev';
const sha = x => typeof x === 'string' && /^[0-9a-f]{40}$/.test(x);
const id = x => typeof x === 'string' && /^[1-9][0-9]{0,19}$/.test(x);

export function matchesReviewIdentity(claims, control, now) {
  if (!claims || !control || !Number.isSafeInteger(now) || now <= 0) return false;
  const {workflowSha, candidateSha, observedCandidateSha, actor, actorId, runId,
    environmentId} = control;
  if (![workflowSha, candidateSha, observedCandidateSha].every(sha)
    || candidateSha !== observedCandidateSha || candidateSha === workflowSha
    || environmentId !== '30428456015'
    || !id(actorId) || actorId === '60470500' || !id(runId)
    || typeof actor !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9-]{0,99}(?:\[bot\])?$/.test(actor)
    || actor.toLowerCase() === 'ericson-j-santos') return false;
  const expected = {
    iss: 'https://token.actions.githubusercontent.com',
    aud: 'urn:engineering-worker-pool:issue62:cas-read:v1',
    repository: REPOSITORY, repository_id: '1384155635', repository_owner_id: '60470500',
    environment: ENV, sub: `repo:${REPOSITORY}:environment:${ENV}`,
    event_name: 'workflow_dispatch', runner_environment: 'self-hosted',
    ref: REF, ref_type: 'branch',
    workflow_ref: `${REPOSITORY}/.github/workflows/issue62-dev-admission-review.yml@${REF}`,
    workflow_sha: workflowSha, sha: workflowSha,
    actor, actor_id: actorId, run_id: runId, run_attempt: '1',
  };
  if (claims.job_workflow_ref !== undefined || claims.job_workflow_sha !== undefined) return false;
  if (!Object.entries(expected).every(([key, value]) => claims[key] === value)) return false;
  const {iat, nbf, exp} = claims;
  return [iat, nbf, exp].every(Number.isSafeInteger) && iat > 0 && nbf > 0
    && iat <= now && nbf <= now && now < exp && exp - iat <= 300;
}
