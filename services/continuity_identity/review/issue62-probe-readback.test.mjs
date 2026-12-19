import assert from 'node:assert/strict';
import test from 'node:test';
import {checkProbeReadback} from './issue62-probe-readback.mjs';
const fixture = () => {
 const sha = 'b'.repeat(40), bot = {login:'github-actions[bot]',id:41898282};
 const environment = {id:30428456015,name:'ewp62-cas-read-dev'};
 return {run:{id:101,status:'completed',conclusion:'success',workflow_id:202,head_sha:sha,
  head_branch:'review/issue62-dev-admission-disabled-20261211',
  path:'.github/workflows/issue62-dev-admission-review.yml', event:'workflow_dispatch',
  run_attempt:1,repository:{full_name:'ericson-j-santos/engineering-worker-pool',id:1384155635},
  actor:bot,triggering_actor:{...bot}},environment,
  approvals:[{state:'approved',environments:[{...environment}],user:{id:60470500,login:'ericson-j-santos'}}],
  expectedSha:sha,workflowId:202,expectedRunId:101};
};
test('qualifies only bot dispatch with matching environment approval', () => {
 assert.equal(checkProbeReadback(fixture()),true);
});
for (const [name,change] of Object.entries({
 'wrong run ID': x=>{x.run.id++},
 'pending run': x=>{x.run.status='in_progress'},
 'failed run': x=>{x.run.conclusion='failure'},
 'owner dispatch': x=>{x.run.actor=x.approvals[0].user},
 'owner rerun': x=>{x.run.triggering_actor=x.approvals[0].user},
 'unexpected SHA': x=>{x.run.head_sha='c'.repeat(40)},
 'unexpected workflow ID': x=>{x.run.workflow_id++},
 'different workflow path': x=>{x.run.path='.github/workflows/ewp61-validator-read.yml'},
 'wrong event': x=>{x.run.event='pull_request'},
 'second attempt': x=>{x.run.run_attempt++},
 'wrong repository ID': x=>{x.run.repository.id++},
 'wrong branch': x=>{x.run.head_branch='main'},
 'wrong environment': x=>{x.environment.id=28785694978},
 'wrong approval environment': x=>{x.approvals[0].environments[0].id++},
 'no approval': x=>{x.approvals=[]},
 'wrong approver': x=>{x.approvals[0].user=x.run.actor},
 'rejected': x=>{x.approvals[0].state='rejected'},
 'ambiguous approvals': x=>{x.approvals.push({...x.approvals[0]})},
})) test('rejects '+name,()=>{const x=fixture();change(x);assert.equal(checkProbeReadback(x),false);});
