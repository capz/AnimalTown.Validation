import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import test from 'node:test';

const workflow=readFileSync(fileURLToPath(new URL('../.github/workflows/people-capture.yml',import.meta.url)),'utf8');
const match=workflow.match(/          script: \|\r?\n([\s\S]*?)      - name: Check out the exact source/);
assert.ok(match,'Request validator must be present in the real workflow');
const code=match[1].replace(/^            /gm,'');
const validate=new (Object.getPrototypeOf(async function(){}).constructor)('context','github','core',code);
const sha={source:'a'.repeat(40),main:'b'.repeat(40),harness:'c'.repeat(40),request:'d'.repeat(40)};

function fixture(){
  return {request:{schema:1,source_sha:sha.source,main_sha:sha.main,harness_sha:sha.harness},
    pr:{number:99,head:{sha:sha.request,repo:{full_name:'capz/AnimalTown.Validation'}},base:{ref:'main',sha:sha.harness}},
    files:[{filename:'people-capture-request.json',status:'added'}],parents:[{sha:sha.harness}],
    metadata:{type:'file',encoding:'base64'},published:sha.harness};
}
async function run(value){
  const outputs={},calls=[];
  const context={repo:{owner:'capz',repo:'AnimalTown.Validation'},payload:{pull_request:value.pr}};
  const github={rest:{pulls:{listFiles:Symbol('listFiles')},git:{getRef:async parameters=>{
    calls.push(parameters);return {data:{object:{sha:value.published}}};
  }},repos:{
    getContent:async parameters=>{
      calls.push(parameters);const content=Buffer.from(JSON.stringify(value.request)).toString('base64');
      return {data:{...value.metadata,content,size:Buffer.from(content,'base64').length,...value.file}};
    },
    getCommit:async parameters=>{calls.push(parameters);return {data:{parents:value.parents}};}
  }},paginate:async()=>value.files};
  await validate(context,github,{setOutput:(name,content)=>{outputs[name]=content;}});
  return {outputs,calls};
}

test('one fresh explicit request freezes source, current main and published harness',async()=>{
  const result=await run(fixture());
  assert.deepEqual(result.outputs,{source:sha.source,main:sha.main,harness:sha.harness});
  assert.deepEqual(result.calls.map(call=>call.ref),[sha.request,sha.request,'heads/main'],
    'Read the explicit request head and refresh only the published harness main');
});

test('foreign, unrelated or ambiguous PR contents cannot select a capture',async()=>{
  for(const change of [
    value=>value.pr=null,
    value=>value.pr.head.repo.full_name='other/AnimalTown.Validation',
    value=>value.pr.base.ref='codex/other',
    value=>value.files=[],
    value=>value.files.push({filename:'payload/tools/changed.py',status:'modified'}),
    value=>value.files[0].filename='pilot-request.json',
    value=>value.files[0].status='removed',
    value=>value.metadata.type='dir',
    value=>value.metadata.encoding='utf8',
    value=>value.file={size:1025}
  ]){const value=fixture();change(value);await assert.rejects(run(value));}
});

test('only exact schema and lower-case full identities are accepted',async()=>{
  const variants=[null,[],{schema:1},...['source_sha','main_sha','harness_sha'].flatMap(key=>
    [true,3,'A'.repeat(40),'a'.repeat(39),'a'.repeat(40)+'\n','refs/heads/main','$(echo unsafe)'].map(value=>
      ({...fixture().request,[key]:value}))),
    {...fixture().request,schema:true},{...fixture().request,extra:'private'}];
  for(const request of variants){const value=fixture();value.request=request;await assert.rejects(run(value));}
});

test('request cannot graft runtime helpers onto a different pinned harness',async()=>{
  for(const change of [
    value=>value.pr.base.sha='e'.repeat(40),
    value=>value.parents=[],
    value=>value.parents.push({sha:'e'.repeat(40)}),
    value=>value.parents[0].sha='e'.repeat(40),
    // The queued event still has base H but the live published branch moved.
    value=>value.published='e'.repeat(40)
  ]){const value=fixture();change(value);await assert.rejects(run(value));}
});

test('development route stays separate from standard gates and publication',()=>{
  assert.match(workflow,/paths: \[people-capture-request.json\]/);
  assert.doesNotMatch(workflow,/workflow_dispatch|GITHUB_ACTIONS\s*[=:]\s*['"]?true|continue-on-error/);
  assert.match(workflow,/-Target game -OnlinePlay/);
  assert.doesNotMatch(workflow,/-Target (?:all|package|publish|release)|publish-release\.ps1/);
  assert.match(workflow,/steps\.capture\.outcome/);
  assert.match(workflow,/steps\.export\.outcome == 'success'/);
  for(const path of [...workflow.matchAll(/          path: (.+)/g)].map(value=>value[1]))
    assert.ok(['source','source/${{ steps.prepare.outputs.public }}','people-capture-selection.json'].includes(path),
      'Artifacts must never glob a private capture directory: '+path);
  assert.match(workflow,/qualification_decision='not-evaluated'/);
  assert.match(workflow,/physical_hardware=\$false/);
});

test('both actual helper commands isolate standard imports and disable bytecode',()=>{
  const commands=[...workflow.matchAll(/python3[^\r\n]*tools\/people_capture\.py\s+(prepare|export)\b/g)];
  assert.equal(commands.length,2,'Prepare and export are the only helper entrypoints');
  function isolated(command,mode){
    assert.deepEqual(command.trim().split(/\s+/),['python3','-I','-B','tools/people_capture.py',mode]);
  }
  assert.deepEqual(commands.map(match=>match[1]),['prepare','export']);
  for(const [command,mode] of commands){
    isolated(command,mode);
    assert.throws(()=>isolated(command.replace(' -I',''),mode),'PYTHONPATH/source shadows must stay excluded');
    assert.throws(()=>isolated(command.replace(' -B',''),mode),'Ignored bytecode must not be written');
  }
});
