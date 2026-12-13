import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign,verify as verifySig} from 'node:crypto';
import {DatabaseSync} from 'node:sqlite';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createIssue62CasReadAdmission, PATH, AUDIENCE, ROLE, DOMAIN, canonical} from './issue62-cas-read-admission.mjs';
const N=1800000000, H='a'.repeat(40), HASH='b'.repeat(64), REPO='ericson-j-santos/engineering-worker-pool';
const ref='refs/heads/feat/issue62-next-action-continuation-20261115';
const wf=`${REPO}/.github/workflows/issue62-governed-continuation.yml@${ref}`;
const digest=x=>createHash('sha256').update(x).digest('hex');
const request=(path=PATH,method='GET',auth='Bearer fixture.token')=>new Request('https://fixture.invalid'+path,{method,headers:{authorization:auth}});
function fixture(t){
  const dir=mkdtempSync(join(tmpdir(),'ewp62-cas-fixture-')), path=join(dir,'journal.sqlite');
  const db=new DatabaseSync(path);
  db.exec('CREATE TABLE receipt (challenge TEXT PRIMARY KEY, scope TEXT NOT NULL, state TEXT NOT NULL, raw BLOB)');
  const rd=new DatabaseSync(path,{readOnly:true});
  t.after(()=>{rd.close();db.close();rmSync(dir,{recursive:true,force:true});});
  const {privateKey,publicKey}=generateKeyPairSync('ed25519'), raw=publicKey.export({type:'spki',format:'der'}).subarray(-32);
  let clock=N, signs=0, reserves=0, independentReads=0;
  const scope={schema:'ewp62-cas-read-v1',action:'issue62-cas-read-admission',role:ROLE,repository:'ericson-j-santos/engineering-artifacts-cas',method:'GET',contents_permission:'read',metadata_permission:'read',environment:'DEV',issue:62,todo:'TODO-69',correlation_id:'issue62-next-action-20261115',idempotency_key:'cbbedb99a05e6f4757bcca1a0e4dd7b4d88b46b1b8e693d71a2854e9fc3b5035',host:'DESKTOP-PDQK954',task_id:'cwp-7adbaece489e11c02ac7b657',base_sha:H,source_sha:H,rules_sha:H,authorization_id:'fixture-auth',authorization_sha256:HASH,grants_sha256:HASH,cost_sha256:HASH,cost_incremental_brl:0,credential_source:'github_app',grant_principal_id:'fixture-app',actor:'fixture-bot',actor_id:'12345',subject:`repo:${REPO}:environment:fixture-dev`,environment_name:'fixture-dev',environment_id:'123456',run_id:'100',run_attempt:'1',session_id:'fixture-session',lease_fence:1,lease_expires_at:N+200,not_after:N+250,grant_expires_at:N+250,challenge:'c'.repeat(64),public_key_sha256:digest(raw),signer_id:'fixture-signer',reader_id:'fixture-reader',validator_id:'fixture-validator'};
  const claims={iss:'https://token.actions.githubusercontent.com',aud:AUDIENCE,repository:REPO,repository_id:'1384155635',repository_owner:'ericson-j-santos',repository_owner_id:'60470500',actor:scope.actor,actor_id:scope.actor_id,sub:scope.subject,environment:scope.environment_name,ref,ref_type:'branch',workflow_ref:wf,workflow_sha:H,sha:H,runner_environment:'self-hosted',event_name:'workflow_dispatch',run_id:'100',run_attempt:'1',iat:N-10,nbf:N-10,exp:N+250};
  const observed=()=>({verified:true,verified_source:'ecp-protected-owner-control-plane',facts:{...scope},evidence_sha256:digest(canonical(scope)),observed_at:clock});
  const read=(c,connection)=>{const row=connection.prepare('SELECT raw FROM receipt WHERE challenge=? AND state=?').get(c,'committed');return row?.raw?Buffer.from(row.raw):null;};
  const journal={reserve(c,s){reserves++;db.exec('BEGIN IMMEDIATE');try{let row=db.prepare('SELECT scope,state FROM receipt WHERE challenge=?').get(c);if(!row){db.prepare('INSERT INTO receipt VALUES (?,?,?,NULL)').run(c,s,'pending');row={scope:s,state:'new'};}db.exec('COMMIT');return {state:row.state,scope_sha256:row.scope,fence:1};}catch(e){db.exec('ROLLBACK');throw e;}},assert_current(c,r){assert.equal(r.fence,1);const v=db.prepare('SELECT state,scope FROM receipt WHERE challenge=?').get(c);assert.equal(v.state,'pending');assert.equal(v.scope,r.scope_sha256);},publish(c,r,b){assert.equal(db.prepare('UPDATE receipt SET raw=?,state=? WHERE challenge=? AND scope=? AND state=?').run(b,'committed',c,r.scope_sha256,'pending').changes,1);},read:c=>read(c,db)};
  const ports={verify:async()=>({...claims}),resolveScope:async()=>({...scope}),source:{read_independently_approved:async()=>observed()},independentSource:{read_independently_approved:async()=>observed()},journal,independentReader:{read:c=>{independentReads++;return read(c,rd);}},signer:{public_key_raw:()=>raw,sign:m=>{signs++;return sign(null,m,privateKey);}},now:()=>clock};
  return {scope,claims,ports,publicKey,counts:()=>({signs,reserves,independentReads}),tick:x=>clock=x,db,make:()=>createIssue62CasReadAdmission(ports)};
}
test('positive: actual Ed25519, exact scope, independent readback, replay no second signature',async t=>{const f=fixture(t),h=f.make();const a=await h(request());assert.equal(a.status,200);const p=await a.json();assert.equal(p.payload.facts.method,'GET');assert.equal(p.payload.facts.repository,'ericson-j-santos/engineering-artifacts-cas');assert.equal(p.payload.expires_at,N+200);assert.equal(verifySig(null,Buffer.concat([DOMAIN,canonical(p.payload)]),f.publicKey,Buffer.from(p.signature,'base64')),true);assert.equal(p.execution_authorized,undefined);assert.equal(p.payload.facts.contents_permission,'read');const b=await h(request());assert.equal(b.status,200);assert.deepEqual(await b.json(),p);assert.equal(f.counts().signs,1);assert.ok(f.counts().independentReads>=2);});
test('concurrent calls do not sign twice',async t=>{const f=fixture(t),h=f.make();const a=await Promise.all([h(request()),h(request())]);assert.ok(a.some(x=>x.status===200));assert.equal(f.counts().signs,1);assert.equal(f.db.prepare('SELECT count(*) AS n FROM receipt').get().n,1);});
for(const [name,modify] of Object.entries({
  write_grant:f=>f.scope.contents_permission='write',
  other_repository:f=>f.scope.repository='other/repo',
  other_method:f=>f.scope.method='PUT',
  wrong_audience:f=>f.claims.aud='legacy-audience',
  oversized_ttl:f=>f.claims.exp=f.claims.iat+301,
  wrong_workflow:f=>f.claims.workflow_ref='wrong',
  wrong_sha:f=>f.claims.workflow_sha='e'.repeat(40),
  wrong_task:f=>f.scope.task_id='cwp-'+'e'.repeat(24),
  wrong_environment:f=>f.scope.environment='PROD',
  wrong_run:f=>f.claims.run_id='101',
  owner:f=>{f.scope.actor='ericson-j-santos';f.claims.actor='ericson-j-santos';},
  wrong_subject:f=>f.claims.sub='other',
  hosted:f=>f.claims.runner_environment='github-hosted',
  stale_token:f=>f.claims.exp=N,
  future_token:f=>f.claims.iat=N+1,
  expired_lease:f=>f.scope.lease_expires_at=N,
  wrong_pin:f=>f.scope.public_key_sha256='d'.repeat(64),
  unknown_cost:f=>f.scope.cost_incremental_brl=1,
  nonsegregated:f=>f.scope.validator_id=f.scope.signer_id,
  unapproved_extra:f=>f.scope.token='fixture-do-not-return',
  bad_source:f=>f.ports.independentSource={read_independently_approved:async()=>({})},
  absent_controller:f=>delete f.ports.resolveScope,
  bad_signature:f=>f.ports.signer.sign=()=>Buffer.alloc(64),
  stale_evidence:f=>{const source=f.ports.source.read_independently_approved;f.ports.source.read_independently_approved=async()=>({...await source(),observed_at:N-31});}
})){test(`refuse ${name}`,async t=>{const f=fixture(t);modify(f);const a=await f.make()(request());assert.ok(a.status>=400,`${name}: ${a.status}`);assert.equal((await a.json()).payload,undefined);assert.equal(f.db.prepare("SELECT count(*) AS n FROM receipt WHERE state='committed'").get().n,0);});}
test('refuse wrong verb/query and missing authorization before invoking ports',async t=>{const f=fixture(t),h=f.make();for(const q of [request(PATH,'POST'),request(PATH+'?repo=other'),request(PATH,'GET','')]){assert.ok((await h(q)).status>=400);}assert.equal(f.counts().reserves,0);});
test('mismatched independent readback blocks and does not issue a second receipt',async t=>{const f=fixture(t);f.ports.independentReader.read=()=>Buffer.from('changed');const h=f.make();assert.ok((await h(request())).status>=400);assert.ok((await h(request())).status>=400);assert.equal(f.counts().signs,1);});
test('expired replay blocked without new signature',async t=>{const f=fixture(t),h=f.make();assert.equal((await h(request())).status,200);f.tick(N+201);assert.ok((await h(request())).status>=400);assert.equal(f.counts().signs,1);});
test('conflicting scope with same challenge blocks without new signature',async t=>{const f=fixture(t),h=f.make();assert.equal((await h(request())).status,200);f.scope.lease_fence=2;assert.ok((await h(request())).status>=400);assert.equal(f.counts().signs,1);});

test('technical bot login accepted only when both sources bind it',async t=>{const f=fixture(t);f.scope.actor=f.claims.actor='github-actions[bot]';f.scope.actor_id=f.claims.actor_id='41898282';assert.equal((await f.make()(request())).status,200);});
test('loss of authority before publication leaves reservation pending, no retry',async t=>{const f=fixture(t),signer=f.ports.signer.sign;f.ports.signer.sign=m=>{const sig=signer(m);f.scope.lease_fence=2;return sig;};const h=f.make();assert.ok((await h(request())).status>=400);assert.ok((await h(request())).status>=400);assert.equal(f.counts().signs,1);assert.equal(f.db.prepare("SELECT count(*) AS n FROM receipt WHERE state='committed'").get().n,0);});

test('unqualified JWT never reaches the protected controller',async t=>{const f=fixture(t);let reads=0;const original=f.ports.resolveScope;f.ports.resolveScope=async c=>{reads++;return original(c);};const h=f.make();f.claims.repository='other/repo';assert.equal((await h(request())).status,403);f.claims.repository=REPO;f.claims.environment='production';assert.equal((await h(request())).status,403);assert.equal(reads,0);assert.equal(f.counts().reserves,0);});

test('broker defaults to closed without consulting legacy identity', async () => {
  const {createHandler} = await import('./index.mjs');
  let calls = 0;
  const h = createHandler({verify: async () => {calls++; throw Error('unexpected');}});
  assert.equal((await h(request())).status, 404);
  assert.equal(calls, 0);
  assert.equal((await h(request('/health'))).status, 200);
});
test('broker delegates isolated GET and validates replay without legacy bootstrap', async t => {
  const {createHandler} = await import('./index.mjs');
  const f = fixture(t);
  let legacy = 0;
  let audiences = [];
  const verify = f.ports.verify;
  f.ports.verify = (token, audience) => {audiences.push(audience); return verify(token);};
  const h = createHandler({
    issue62CasReadPorts: f.ports,
    verify: async () => {legacy++; throw Error('unauthorized');},
  });
  assert.equal((await h(request(PATH, 'POST'))).status, 404);
  assert.equal((await h(request(PATH + '?extra=1'))).status, 404);
  assert.equal((await h(request('/health'))).status, 200);
  const a = await h(request());
  const b = await h(request());
  assert.equal(a.status, 200);
  assert.equal(b.status, 200);
  assert.deepEqual(await a.json(), await b.json());
  assert.deepEqual(audiences, [AUDIENCE, AUDIENCE]);
  assert.equal(f.counts().signs, 1);
  assert.ok(f.counts().independentReads >= 2);
  assert.equal(legacy, 0);
  assert.equal((await h(request('/bootstrap', 'POST', 'Bearer legacy.fixture.token'))).status, 401);
  assert.equal(legacy, 1);
});
