// Offline qualification only; not imported by the active broker.
// resolveTrustedKey must be a trusted key resolver, never supplied by a caller.
// control must come from independent protected readback, never request data.
import { jwtVerify } from 'jose';
import { matchesReviewIdentity } from './issue62-dispatch-identity.mjs';

export async function qualifiesReviewToken(token, resolveTrustedKey, control, now) {
  if (typeof token !== 'string' || token.length === 0 || token.length > 16384
      || typeof resolveTrustedKey !== 'function' || !Number.isSafeInteger(now) || now <= 0) {
    return false;
  }
  try {
    const {payload} = await jwtVerify(token, resolveTrustedKey, {
      issuer: 'https://token.actions.githubusercontent.com',
      audience: 'urn:engineering-worker-pool:issue62:cas-read:v1',
      algorithms: ['RS256'], typ: 'JWT', clockTolerance: 0, maxTokenAge: '5m',
      currentDate: new Date(now * 1000),
      requiredClaims: ['sub', 'iat', 'nbf', 'exp', 'repository_id', 'repository_owner_id',
        'actor_id', 'sha', 'workflow_sha', 'workflow_ref', 'ref', 'run_id', 'run_attempt'],
    });
    return matchesReviewIdentity(payload, control, now);
  } catch {
    return false;
  }
}
