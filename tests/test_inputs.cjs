const test=require('node:test');
const assert=require('node:assert/strict');
const inputs=require('../web/input_helpers.js');

test('headline separators inside text do not shift the source link',()=>{
  const rows=inputs.parseHeadlines('2015-01-30T14:00:00Z | SYNTHETIC | data notice | https://example.com/test');
  assert.equal(rows[0].headline,'SYNTHETIC | data notice');assert.equal(rows[0].url,'https://example.com/test');
});
test('restoring an unchanged headline preserves exact supplied strings',()=>{
  const rows=[{headline:'SYNTHETIC | headline\nwith newline',url:'https://example.com/a|b',published_at:'2015-01-30T09:00:00-05:00'}];
  const saved=inputs.restoreHeadlines(rows);assert.deepEqual(inputs.parseHeadlines(saved.text,saved),rows);
  assert.notEqual(inputs.parseHeadlines(saved.text,saved)[0],rows[0]);
});
test('blank and malformed headline input',()=>{
  assert.deepEqual(inputs.parseHeadlines('   '),[]);assert.throws(()=>inputs.parseHeadlines('missing fields'),/Headline line 1/);
});
test('cutoff round trip preserves fractional seconds and original offset',()=>{
  const utc='2015-01-30T16:00:59.123-05:00';const saved=inputs.restoreCutoff(utc);
  assert.equal(inputs.cutoffForSubmission(saved.local,saved),utc);
});
test('restored ambiguous wall time keeps original instant',()=>{
  const saved={local:'2026-11-01T01:30:00.000',utc:'2026-11-01T06:30:00Z'};
  assert.equal(inputs.cutoffForSubmission('2026-11-01T01:30',saved),saved.utc);
});
test('editing cutoff uses the new value and invalid dates are rejected',()=>{
  const saved=inputs.restoreCutoff('2015-01-30T21:00:00Z');
  assert.equal(inputs.cutoffForSubmission('2015-02-01T12:00',saved),new Date('2015-02-01T12:00').toISOString());
  assert.equal(inputs.cutoffForSubmission('',saved),'');assert.throws(()=>inputs.cutoffForSubmission('invalid'),/valid/);
});
test('review export omits raw files and unselected private fields',()=>{
  const run={id:'demo',prompt:'Review',files:{'sample.csv':'PRIVATE_RAW_CSV'},token:'PRIVATE_SESSION_TOKEN',
    news:[],cutoff:'2015-01-30T21:00:00Z',stages:{researcher:{output:'Recorded audit'}},result:{status:'completed'}};
  const output=inputs.createReviewExport(run),serialized=JSON.stringify(output);
  assert.deepEqual(output.submitted_filenames,['sample.csv']);assert.equal(serialized.includes('PRIVATE_RAW_CSV'),false);
  assert.equal(serialized.includes('PRIVATE_SESSION_TOKEN'),false);assert.equal(output.stages.researcher.output,'Recorded audit');
  assert.equal(output.authority.execution_authorized,false);assert.equal(run.files['sample.csv'],'PRIVATE_RAW_CSV');
});
test('uncertain unchanged submission reuses its id, changed input starts a new identity',()=>{
  const submission={prompt:'Review',files:[{name:'sample.csv',content:'private input'}]};let calls=0;
  const create=()=>String(++calls);
  const first=inputs.submissionIdentity(submission,null,create);
  assert.equal(inputs.submissionIdentity(submission,first,create),first);assert.equal(calls,1);
  const changed=inputs.submissionIdentity({...submission,prompt:'Changed'},first,create);
  assert.notEqual(changed.id,first.id);assert.equal(calls,2);
});
test('stale running poll cannot re-enable an accepted stop for the same review',()=>{
  assert.equal(inputs.stopDisabled('running','a',null),false);
  assert.equal(inputs.stopDisabled('running','a','a'),true);
  assert.equal(inputs.stopDisabled('cancel_requested','a',null),true);
  assert.equal(inputs.stopDisabled('running','b','a'),false);
  assert.equal(inputs.stopDisabled('cancelled','a',null),true);
  assert.equal(inputs.stopDisabled('running','a',null,true),true);
  assert.equal(inputs.stopDisabled('running',null,null),true);
});

// Exercise the real poll function with delayed HTTP responses and a small DOM
// stand-in. No browser, server, model, private history or timers are needed.
function pollHarness(){
  const vm=require('node:vm'),fs=require('node:fs');
  const source=fs.readFileSync(require('node:path').join(__dirname,'../web/workflow.js'),'utf8');
  const poll=source.slice(source.indexOf('async function poll(){'),source.indexOf('\nfunction parseHeadlines(){'));
  const requests=[],renders=[],messages=[],busy=[],elements=new Map();
  const context=vm.createContext({
    current:'a',pollRevision:0,pollTimer:null,submitting:false,lastRun:null,stopRequestedId:null,
    SixmanInputs:inputs,clearTimeout:()=>{},setTimeout:()=>{},
    api:path=>new Promise((resolve,reject)=>requests.push({path,resolve,reject})),
    el:id=>{if(!elements.has(id))elements.set(id,{replaceChildren(){},append(){}});return elements.get(id);},
    document:{createElement:()=>({})},setBusy:value=>busy.push(value),
    renderStages:run=>renders.push(run.id),renderOutput:()=>{},renderEvidence:()=>{},
    history:async()=>{},message:value=>messages.push(value),activityText:()=>''
  });
  vm.runInContext(poll,context);
  return {context,requests,renders,messages,busy,poll:()=>vm.runInContext('poll()',context)};
}
function snapshot(id){return {id,status:'completed',events:[],stages:{},result:{reason:'Saved review',usage:{input_tokens:1,output_tokens:2}},evidence:{}};}

test('delayed response for an older saved review cannot replace the new selection or export source',async()=>{
  const h=pollHarness(),old=h.poll();h.context.current='b';const latest=h.poll();
  assert.deepEqual(h.requests.map(r=>r.path),['/api/runs/a','/api/runs/b']);
  h.requests[1].resolve(snapshot('b'));await latest;
  h.requests[0].resolve(snapshot('a'));await old;
  assert.deepEqual(h.renders,['b']);assert.equal(h.context.lastRun.id,'b');
  assert.deepEqual(h.messages,[]);
});

test('older snapshot of the same review cannot replace a newer completed snapshot',async()=>{
  const h=pollHarness(),old=h.poll(),latest=h.poll();
  h.requests[1].resolve(snapshot('a'));await latest;
  h.requests[0].resolve({...snapshot('a'),status:'running'});await old;
  assert.equal(h.context.lastRun.status,'completed');assert.deepEqual(h.renders,['a']);
});

test('stale polling error during a new submission cannot clear busy state or report the old error',async()=>{
  const h=pollHarness(),old=h.poll();h.context.submitting=true;h.context.pollRevision++;
  h.requests[0].reject(new Error('Old request lost'));await old;
  assert.deepEqual(h.busy,[]);assert.deepEqual(h.messages,[]);assert.equal(h.context.lastRun,null);
});

function readSelection(files,prompt='Review'){
  const vm=require('node:vm'),fs=require('node:fs');
  const source=fs.readFileSync(require('node:path').join(__dirname,'../web/workflow.js'),'utf8');
  const read=source.slice(source.indexOf('async function readSubmission(){'),source.indexOf("\nel('run-form').addEventListener('input'"));
  const context=vm.createContext({selectedFiles:()=>files,inputBytes:8000,TextEncoder,SixmanInputs:inputs,
    el:id=>({value:id==='prompt'?prompt:id==='workflow'?'researcher':''}),hasNews:()=>false,parseHeadlines:()=>[],restoredCutoff:null});
  vm.runInContext(read,context);return vm.runInContext('readSubmission()',context);
}

test('oversized file selection is rejected before any file contents are loaded',async()=>{
  let reads=0;const file={name:'large.csv',size:8001,text:async()=>{reads++;throw new Error('Must not read');}};
  await assert.rejects(readSelection([file]),/small text files/);assert.equal(reads,0);
  await assert.rejects(readSelection(Array.from({length:6},()=>({...file,size:1}))),/five/);assert.equal(reads,0);
  await assert.rejects(readSelection([{...file,size:4001},{...file,size:4000}]),/small text files/);assert.equal(reads,0);
});

test('small selections still enforce the combined UTF-8 prompt and file limit',async()=>{
  let reads=0;const file={name:'small.txt',size:4,text:async()=>{reads++;return 'text';}};
  const body=await readSelection([file]);assert.equal(body.files[0].content,'text');assert.equal(reads,1);
  await assert.rejects(readSelection([file],'é'.repeat(4000)),/combined/);assert.equal(reads,2);
});

test('plan reading sends only filled fields and trade-log CSV matches the server format',()=>{
  const values={market:'  SPY ',entry_rule:'',stop_rule:'Close < prior low'};
  assert.deepEqual(inputs.readPlan(key=>values[key]),{market:'SPY',stop_rule:'Close < prior low'});
  assert.equal(inputs.planKeys.length,12);assert.equal(inputs.tradeLogColumns.length,17);
  const row=Object.fromEntries(inputs.tradeLogColumns.map(column=>[column,'x']));
  row.MARKET='=HYPERLINK("x")';row['ENTRY RULE']='a, "b"\nc';
  const text=inputs.tradeLogCsv([row]);
  assert.ok(text.startsWith('DATE AND TIME,MARKET,'));assert.ok(text.endsWith('\r\n'));
  assert.ok(text.includes(`"'=HYPERLINK(""x"")"`));assert.ok(text.includes('"a, ""b""\nc"'));
});
test('review export includes supplied rules and the code decision but not raw files',()=>{
  const run={id:'d',prompt:'Review',files:{'a.csv':'PRIVATE_RAW_CSV'},news:[],cutoff:'',plan:{market:'SPY'},stages:{},
    result:{decision:{final_status:'REJECT',trade_log:{MARKET:'SPY'}}}};
  const output=inputs.createReviewExport(run);
  assert.equal(output.final_decision.final_status,'REJECT');assert.equal(output.supplied_strategy_rules_and_limits.market,'SPY');
  assert.equal(JSON.stringify(output).includes('PRIVATE_RAW_CSV'),false);assert.equal(output.authority.execution_authorized,false);
});
