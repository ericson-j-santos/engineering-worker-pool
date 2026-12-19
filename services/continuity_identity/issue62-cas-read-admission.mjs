// EWP #62 / TODO-69. Reuse the protected ECP signer, two evidence readers,
// existing reservation journal and independent receipt reader. This route does
// not create or return credentials, read a caller-selected URL, or dispatch.
// No default composition or new authority: unavailable ports fail closed.
import {createHash,createPublicKey,verify as verifySignature} from 'node:crypto';
export const PATH='/v1/issue62-cas-read-admission';
export const AUDIENCE='urn:engineering-worker-pool:issue62:cas-read:v1';
export const ROLE='ewp62_cas_read_authorization';
export const DOMAIN=Buffer.from('EWP62-CAS-READ-V1\0');
const EWP='ericson-j-santos/engineering-worker-pool';
const REF='refs/heads/feat/issue62-next-action-continuation-20261115';
const WORKFLOW=`${EWP}/.github/workflows/issue62-governed-continuation.yml@${REF}`;
const FIXED=Object.freeze({schema:'ewp62-cas-read-v1',action:'issue62-cas-read-admission',role:ROLE,
  repository:'ericson-j-santos/engineering-artifacts-cas',method:'GET',contents_permission:'read',metadata_permission:'read',
  environment:'DEV',issue:62,todo:'TODO-69',correlation_id:'issue62-next-action-20261115',
  idempotency_key:'cbbedb99a05e6f4757bcca1a0e4dd7b4d88b46b1b8e693d71a2854e9fc3b5035',
  host:'DESKTOP-PDQK954',task_id:'cwp-7adbaece489e11c02ac7b657',cost_incremental_brl:0});
const SHAS=['base_sha','source_sha','rules_sha'];
const HASHES=['authorization_sha256','grants_sha256','cost_sha256','challenge','public_key_sha256'];
const IDS=['authorization_id','grant_principal_id','actor_id','environment_name','environment_id',
  'run_id','run_attempt','session_id','signer_id','reader_id','validator_id'];
const TIMES=['lease_fence','lease_expires_at','not_after','grant_expires_at'];
const FIELDS=[...Object.keys(FIXED),...SHAS,...HASHES,...IDS,...TIMES,'actor','subject','credential_source'];
const SHA=/^[0-9a-f]{40}$/, HASH=/^[0-9a-f]{64}$/, ID=/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/, RUN=/^[1-9][0-9]{0,19}$/;
const ACTOR=/^[A-Za-z0-9][A-Za-z0-9-]{0,99}(?:\[bot\])?$/;
const isObject=x=>x!==null&&typeof x==='object'&&!Array.isArray(x)&&Object.getPrototypeOf(x)===Object.prototype;
const exact=(x,keys)=>isObject(x)&&Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
const match=(re,x)=>typeof x==='string'&&re.test(x);
const need=(ok)=>{if(!ok)throw Error('cas_read_admission_unverified');};
const hash=x=>createHash('sha256').update(x).digest('hex');
function sorted(x,depth=0){
  need(depth<=8);
  if(x===null||typeof x==='boolean'||typeof x==='string'||Number.isSafeInteger(x))return x;
  if(Array.isArray(x))return x.map(v=>sorted(v,depth+1));
  need(isObject(x));const out=Object.create(null);
  for(const k of Object.keys(x).sort()){
    need(!/^(?:__proto__|constructor|prototype|token|access_token|private_key|jwt|bearer|secret|password|authorization)$/i.test(k));
    out[k]=sorted(x[k],depth+1);
  }
  return out;
}
export function canonical(x){const b=Buffer.from(JSON.stringify(sorted(x)));need(b.length<=16384);return b;}
const same=(a,b)=>canonical(a).equals(canonical(b));
const response=(status,body)=>new Response(JSON.stringify(body),{status,headers:{'content-type':'application/json','cache-control':'no-store, max-age=0','x-content-type-options':'nosniff'}});
const blocked=(status,code)=>response(status,{error:code});
function admittedCaller(c,at){
  const fixed={iss:'https://token.actions.githubusercontent.com',aud:AUDIENCE,repository:EWP,repository_id:'1384155635',repository_owner:'ericson-j-santos',repository_owner_id:'60470500',
    ref:REF,ref_type:'branch',workflow_ref:WORKFLOW,runner_environment:'self-hosted',event_name:'workflow_dispatch',run_attempt:'1'};
  need(isObject(c)&&Object.entries(fixed).every(([k,v])=>c[k]===v));
  need(match(ACTOR,c.actor)&&match(RUN,c.actor_id)&&c.actor.toLowerCase()!=='ericson-j-santos'&&c.actor_id!=='60470500'&&match(RUN,c.run_id));
  need(match(SHA,c.sha)&&c.workflow_sha===c.sha&&match(ID,c.environment)&&/(?:^|-)dev$/i.test(c.environment));
  need([`repo:${EWP}:environment:${c.environment}`,`repo:ericson-j-santos@60470500/engineering-worker-pool@1384155635:environment:${c.environment}`].includes(c.sub));
  need(Number.isSafeInteger(at)&&at>0&&[c.iat,c.nbf,c.exp].every(Number.isSafeInteger)&&c.iat>0&&c.nbf>0&&c.iat<=at&&c.nbf<=at&&at<c.exp&&c.exp>c.iat&&c.exp>c.nbf&&c.exp-c.iat<=300);
  if(c.job_workflow_ref!==undefined||c.job_workflow_sha!==undefined)need(c.job_workflow_ref===WORKFLOW&&c.job_workflow_sha===c.sha);
}
function admittedScope(s,c,at){
  admittedCaller(c,at);
  need(exact(s,FIELDS)&&Object.entries(FIXED).every(([k,v])=>s[k]===v));
  need(SHAS.every(k=>match(SHA,s[k]))&&HASHES.every(k=>match(HASH,s[k]))&&IDS.every(k=>match(ID,s[k]))&&match(ACTOR,s.actor));
  need(TIMES.every(k=>Number.isSafeInteger(s[k])&&s[k]>0)&&Number.isSafeInteger(at)&&at>0&&at<Math.min(s.lease_expires_at,s.not_after,s.grant_expires_at));
  need(['github_app','oidc_broker'].includes(s.credential_source)&&match(RUN,s.actor_id)&&match(RUN,s.environment_id)&&match(RUN,s.run_id)&&s.run_attempt==='1');
  const identities=[s.actor,s.actor_id,s.grant_principal_id,s.signer_id,s.reader_id,s.validator_id].map(x=>x.toLowerCase());
  need(new Set(identities).size===identities.length&&!identities.some(x=>['ericson-j-santos','60470500'].includes(x)));
  const subjects=[`repo:${EWP}:environment:${s.environment_name}`,`repo:ericson-j-santos@60470500/engineering-worker-pool@1384155635:environment:${s.environment_name}`];
  need(subjects.includes(s.subject));
  const claims={iss:'https://token.actions.githubusercontent.com',aud:AUDIENCE,repository:EWP,repository_id:'1384155635',repository_owner:'ericson-j-santos',repository_owner_id:'60470500',
    actor:s.actor,actor_id:s.actor_id,sub:s.subject,environment:s.environment_name,ref:REF,ref_type:'branch',workflow_ref:WORKFLOW,workflow_sha:s.source_sha,sha:s.source_sha,
    runner_environment:'self-hosted',event_name:'workflow_dispatch',run_id:s.run_id,run_attempt:s.run_attempt};
  need(isObject(c)&&Object.entries(claims).every(([k,v])=>c[k]===v));
  need([c.iat,c.nbf,c.exp].every(Number.isSafeInteger)&&c.iat>0&&c.nbf>0&&c.iat<=at&&c.nbf<=at&&at<c.exp&&c.exp>c.iat&&c.exp>c.nbf&&c.exp-c.iat<=300);
  if(c.job_workflow_ref!==undefined||c.job_workflow_sha!==undefined)need(c.job_workflow_ref===WORKFLOW&&c.job_workflow_sha===s.source_sha);
  return Object.freeze({...s});
}
const methods=(p,...m)=>p&&m.every(k=>typeof p[k]==='function');
function keyFor(raw,pin){
  need(Buffer.isBuffer(raw)&&raw.length===32&&hash(raw)===pin);
  return createPublicKey({key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),raw]),format:'der',type:'spki'});
}
export function createIssue62CasReadAdmission({verify,resolveScope,source,independentSource,journal,independentReader,signer,now=()=>Math.floor(Date.now()/1000)}={}){
  return async request=>{
    const url=new URL(request.url);
    if(url.pathname!==PATH||request.method!=='GET'||url.search||url.hash)return blocked(404,'not_found');
    if(request.body||request.headers.has('transfer-encoding')||(request.headers.has('content-length')&&request.headers.get('content-length')!=='0'))return blocked(400,'request_invalid');
    const auth=request.headers.get('authorization')||'';
    if(!/^Bearer [A-Za-z0-9_.-]+$/.test(auth)||auth.length>16384)return blocked(401,'unauthorized');
    if(typeof verify!=='function'||typeof resolveScope!=='function'||!methods(source,'read_independently_approved')||!methods(independentSource,'read_independently_approved')||!methods(journal,'reserve','assert_current','publish','read')||!methods(independentReader,'read')||!methods(signer,'public_key_raw','sign')||new Set([source,independentSource,journal,independentReader,signer]).size!==5)return blocked(503,'controller_not_admitted');
    let claims;try{claims=await verify(auth.slice(7),AUDIENCE);}catch{return blocked(401,'unauthorized');}
    try{admittedCaller(claims,now());}catch{return blocked(403,'identity_not_admitted');}
    try{
      const scope=admittedScope(await resolveScope(claims),claims,now());
      const scopeDigest=hash(canonical(scope));
      // These are the existing protected evidence-source contracts, not caller
      // attestations. Both must attest the actual provider grant and current
      // source, cost, lease and authorization binding before any signature.
      const fresh=async()=>{
        const current=admittedScope(await resolveScope(claims),claims,now());need(same(current,scope));
        const pair=await Promise.all([source.read_independently_approved(ROLE,scope.challenge),independentSource.read_independently_approved(ROLE,scope.challenge)]);
        for(const v of pair)need(exact(v,['verified','verified_source','facts','evidence_sha256','observed_at'])&&v.verified===true&&v.verified_source==='ecp-protected-owner-control-plane'&&same(v.facts,scope)&&v.evidence_sha256===scopeDigest&&Number.isSafeInteger(v.observed_at)&&v.observed_at<=now()&&now()-v.observed_at<=30);
        admittedScope(scope,claims,now());
      };
      const key=()=>Promise.resolve(signer.public_key_raw()).then(raw=>keyFor(raw,scope.public_key_sha256));
      const expiry=issued=>Math.min(issued+300,claims.exp,scope.lease_expires_at,scope.not_after,scope.grant_expires_at);
      const validate=async raw=>{
        need(Buffer.isBuffer(raw)&&raw.length>0&&raw.length<=16384);
        const env=JSON.parse(raw.toString('utf8'));need(exact(env,['payload','signature'])&&raw.equals(canonical(env)));
        const p=env.payload;need(exact(p,['facts','issued_at','expires_at'])&&same(p.facts,scope));
        need(Number.isSafeInteger(p.issued_at)&&Number.isSafeInteger(p.expires_at)&&p.issued_at>=claims.iat&&p.issued_at<=now()&&now()<p.expires_at&&p.expires_at<=expiry(p.issued_at));
        need(typeof env.signature==='string'&&/^[A-Za-z0-9+/]{86}==$/.test(env.signature));
        const sig=Buffer.from(env.signature,'base64');need(sig.length===64&&sig.toString('base64')===env.signature);
        need(verifySignature(null,Buffer.concat([DOMAIN,canonical(p)]),await key(),sig));return env;
      };
      const readback=async()=>{
        await fresh();const [a,b]=await Promise.all([journal.read(scope.challenge),independentReader.read(scope.challenge)]);
        need(Buffer.isBuffer(a)&&Buffer.isBuffer(b)&&a.equals(b));const result=await validate(a);await fresh();return result;
      };
      await fresh();await key();
      const r=await journal.reserve(scope.challenge,scopeDigest);
      need(exact(r,['state','scope_sha256','fence'])&&r.scope_sha256===scopeDigest&&Number.isSafeInteger(r.fence)&&r.fence>0&&['new','pending','committed'].includes(r.state));
      if(r.state==='committed')return response(200,await readback());
      if(r.state!=='new')return blocked(409,'reservation_not_acquired_no_retry');
      await journal.assert_current(scope.challenge,r);await fresh();await journal.assert_current(scope.challenge,r);
      const issued=now(),payload={facts:scope,issued_at:issued,expires_at:expiry(issued)};
      need(issued<payload.expires_at);
      const signature=await signer.sign(Buffer.concat([DOMAIN,canonical(payload)]));
      need(Buffer.isBuffer(signature)&&signature.length===64);
      const raw=canonical({payload,signature:signature.toString('base64')});
      await validate(raw);await fresh();await journal.assert_current(scope.challenge,r);
      // The existing journal must atomically enforce the reserved fence and
      // scope in publish; no pending reservation is retried by this handler.
      await journal.publish(scope.challenge,r,raw);
      const result=await readback();need(canonical(result).equals(raw));return response(200,result);
    }catch{return blocked(503,'cas_read_admission_unverified_no_retry');}
  };
}
