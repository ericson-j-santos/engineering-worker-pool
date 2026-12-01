import { appendFile } from "node:fs/promises";
import { createPublicKey, verify as verifySignature } from "node:crypto";
import { pathToFileURL } from "node:url";

const ISSUER = "https://token.actions.githubusercontent.com";
const JWKS_URI = `${ISSUER}/.well-known/jwks`;
const REPOSITORY = "ericson-j-santos/engineering-worker-pool";
const REPOSITORY_ID = "1384155635";
const OWNER = "ericson-j-santos";
const OWNER_ID = "60470500";
const ENVIRONMENT = "ewp61-validator-read-dev";
const ENVIRONMENT_ID = "28785694978";
const REF = "refs/heads/feat/issue-61-pre-pr-cas-validator-20261108";
const WORKFLOW = ".github/workflows/ewp61-validator-read.yml";
const BOT = "github-actions[bot]";
const BOT_ID = "41898282";
const AUDIENCE = `ewp61:protected-ingress:${ENVIRONMENT_ID}`;
const SUBJECT = `repo:${OWNER}@${OWNER_ID}/engineering-worker-pool@${REPOSITORY_ID}:environment:${ENVIRONMENT}`;

function decodeBase64Url(value) {
  return Buffer.from(value, "base64url");
}

function parseJsonPart(value, label) {
  try {
    return JSON.parse(decodeBase64Url(value).toString("utf8"));
  } catch {
    throw new Error(`${label}_invalid`);
  }
}

function exactString(actual, expected, label) {
  if (String(actual ?? "") !== expected) throw new Error(`${label}_invalid`);
}

export function verifyOidcJwt({ token, discovery, jwks, expected, nowSeconds }) {
  if (typeof token !== "string") throw new Error("token_invalid");
  const parts = token.split(".");
  if (parts.length !== 3 || parts.some((part) => !part)) throw new Error("token_invalid");

  const header = parseJsonPart(parts[0], "header");
  const claims = parseJsonPart(parts[1], "claims");
  if (header.alg !== "RS256" || typeof header.kid !== "string" || !header.kid) {
    throw new Error("header_invalid");
  }
  if (discovery?.issuer !== ISSUER || discovery?.jwks_uri !== JWKS_URI) {
    throw new Error("discovery_invalid");
  }
  const matches = (jwks?.keys ?? []).filter((key) => key.kid === header.kid);
  if (matches.length !== 1) throw new Error("jwk_invalid");
  const key = createPublicKey({ key: matches[0], format: "jwk" });
  const signatureOk = verifySignature(
    "RSA-SHA256",
    Buffer.from(`${parts[0]}.${parts[1]}`, "ascii"),
    key,
    decodeBase64Url(parts[2]),
  );
  if (!signatureOk) throw new Error("signature_invalid");

  const exactClaims = {
    iss: ISSUER,
    aud: AUDIENCE,
    sub: SUBJECT,
    repository: REPOSITORY,
    repository_id: REPOSITORY_ID,
    repository_owner: OWNER,
    repository_owner_id: OWNER_ID,
    environment: ENVIRONMENT,
    actor: BOT,
    actor_id: BOT_ID,
    event_name: "workflow_dispatch",
    ref: REF,
    ref_type: "branch",
    sha: expected.sha,
    workflow_ref: `${REPOSITORY}/${WORKFLOW}@${REF}`,
    workflow_sha: expected.sha,
    run_id: expected.runId,
    run_attempt: "1",
    runner_environment: "github-hosted",
  };
  for (const [name, value] of Object.entries(exactClaims)) {
    exactString(claims[name], value, name);
  }

  const now = nowSeconds;
  const { iat, nbf, exp } = claims;
  // Require integral NumericDates; do not coerce claims into numbers.
  if (![now, iat, nbf, exp].every((value) => Number.isSafeInteger(value) && value > 0)) {
    throw new Error("time_invalid");
  }
  if (iat >= exp || nbf >= exp || iat > now + 60 || nbf > now + 60
      || exp <= now || exp - iat > 900) {
    throw new Error("time_invalid");
  }
  return Object.freeze({
    actor: claims.actor,
    actor_id: String(claims.actor_id),
    environment: claims.environment,
    repository: claims.repository,
    run_id: String(claims.run_id),
    sha: claims.sha,
    subject: claims.sub,
  });
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, { ...options, redirect: "error" });
  if (!response.ok) throw new Error(`http_${response.status}`);
  return response.json();
}

export async function main(env = process.env) {
  const requestUrl = env.ACTIONS_ID_TOKEN_REQUEST_URL;
  const requestToken = env.ACTIONS_ID_TOKEN_REQUEST_TOKEN;
  const expectedSha = env.EXPECTED_SHA;
  const runId = env.GITHUB_RUN_ID;
  if (!requestUrl || !requestToken || !/^[0-9a-f]{40}$/.test(expectedSha ?? "")
      || !/^[1-9][0-9]*$/.test(runId ?? "")) {
    throw new Error("runtime_context_invalid");
  }
  const separator = requestUrl.includes("?") ? "&" : "?";
  const tokenResponse = await fetchJson(
    `${requestUrl}${separator}audience=${encodeURIComponent(AUDIENCE)}`,
    { headers: { Authorization: `Bearer ${requestToken}` } },
  );
  const discovery = await fetchJson(`${ISSUER}/.well-known/openid-configuration`);
  const jwks = await fetchJson(discovery.jwks_uri);
  const receipt = verifyOidcJwt({
    token: tokenResponse.value,
    discovery,
    jwks,
    expected: { sha: expectedSha, runId },
    nowSeconds: Math.floor(Date.now() / 1000),
  });
  const line = `OIDC_VERIFIED ${JSON.stringify(receipt)}\n`;
  if (env.GITHUB_STEP_SUMMARY) await appendFile(env.GITHUB_STEP_SUMMARY, line, "utf8");
  process.stdout.write(line);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main().catch((error) => {
    process.stderr.write(`OIDC_VERIFICATION_FAILED ${error.message}\n`);
    process.exitCode = 1;
  });
}
