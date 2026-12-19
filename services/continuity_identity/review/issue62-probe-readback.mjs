// Review-only readback. The caller must fetch these records from authenticated
// GitHub endpoints; never accept a request payload as evidence.
const repo = 'ericson-j-santos/engineering-worker-pool';
const ref = 'review/issue62-dev-admission-disabled-20261211';
const path = '.github/workflows/issue62-dev-admission-review.yml';
const digest = /^[0-9a-f]{40}$/;
export function checkProbeReadback({run, environment, approvals, expectedSha, workflowId, expectedRunId}) {
  if (!digest.test(expectedSha ?? '') || typeof expectedSha !== 'string'
      || !Number.isSafeInteger(expectedRunId) || expectedRunId <= 0
      || !Number.isSafeInteger(workflowId) || workflowId <= 0) return false;
  if (run?.id !== expectedRunId || run.status !== 'completed'
      || run.conclusion !== 'success' || run.workflow_id !== workflowId
      || run.head_sha !== expectedSha || run.head_branch !== ref || run.path !== path
      || run.event !== 'workflow_dispatch' || run.run_attempt !== 1
      || run.repository?.full_name !== repo || run.repository?.id !== 1384155635
      || run.actor?.login !== 'github-actions[bot]' || run.actor?.id !== 41898282
      || run.triggering_actor?.login !== 'github-actions[bot]'
      || run.triggering_actor?.id !== 41898282) return false;
  if (environment?.id !== 30428456015 || environment.name !== 'ewp62-cas-read-dev'
      || !Array.isArray(approvals)) return false;
  // Bind the human approval to this environment and reject ambiguous histories.
  // Approvals must be returned by GitHub for this exact run, not inferred from
  // a chat message or from a successful job. No merge or dispatch occurs here.
  const relevant = approvals.filter(a => Array.isArray(a?.environments)
    && a.environments.some(e => e.id === environment.id && e.name === environment.name));
  return relevant.length === 1 && relevant[0].state === 'approved'
    && relevant[0].user?.id === 60470500 && relevant[0].user?.login === 'ericson-j-santos';
}
