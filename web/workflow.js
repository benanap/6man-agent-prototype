'use strict';
const el=id=>document.getElementById(id);
let token='',connected=false,current=null,pollTimer=null,loading=false,sampleFile=null,lastRun=null,provider='ollama',inputBytes=8000;
const roleTitles={researcher:'Researcher',news:'News Analyst',strategist:'Strategist',coder:'Coder',risk:'Risk Manager',boss:'Boss'};
const routes={researcher:['researcher'],researcher_news:['researcher','news'],full_research:Object.keys(roleTitles)};
const statusIds={researcher:'agent-status',news:'news-status',strategist:'strategist-status',coder:'coder-status',risk:'risk-status',boss:'boss-status'};
let availableRoles=[],selectedStage='all',restoredFiles=null,restoredCutoff=null,restoredHeadlines=null,inputRevision=0,historyCursor=null,historyRows=[],historyRevision=0,pollRevision=0,checkingConnection=false,pendingSubmission=null,stopRequestedId=null,submitting=false;
function invalidatePreview(){inputRevision++;el('input-preview').hidden=true;}
function readable(value){return String(value||'').replaceAll('_',' ');}
function elapsed(stage){
  if(!stage?.started_at)return '';
  const end=stage.finished_at?Date.parse(stage.finished_at):Date.now();const seconds=Math.max(0,Math.floor((end-Date.parse(stage.started_at))/1000));
  return Number.isFinite(seconds)?' · '+(seconds<60?seconds+'s':Math.floor(seconds/60)+'m '+seconds%60+'s'):'';
}
function hasNews(mode){return mode!=='researcher';}
function updateWorkflow(){
  invalidatePreview();
  const mode=el('workflow').value;
  el('news-inputs').hidden=!hasNews(mode);el('plan-inputs').hidden=mode!=='full_research';
  el('workflow-help').textContent=mode==='full_research'?'Six local roles run in order. Missing news or invalid handoffs stop later roles. Data issues remain visible in the final research briefing.':mode==='researcher_news'?'Researcher hands its written findings to News Analyst. No files are delivered to News.':'Researcher only. No automatic handoff requested.';
}
function message(text){el('message').textContent=text;el('message').hidden=!text;}
function setBusy(busy){
  loading=busy;el('run-button').disabled=!connected||busy;el('stop-button').disabled=!busy||submitting||!current;
  for(const name of ['sample-button','files','prompt','headlines','cutoff','workflow',...SixmanInputs.planKeys.map(key=>'plan-'+key)])el(name).disabled=busy;
  el('preview-button').disabled=busy||!token;
  el('reuse-button').disabled=busy||!lastRun;
  el('check-connection').disabled=busy||checkingConnection;
}
function selectedFiles(){return restoredFiles||(sampleFile?[sampleFile]:Array.from(el('files').files));}
function showFiles(){
  el('file-list').replaceChildren();
  for(const file of selectedFiles()){const li=document.createElement('li');li.textContent=file.name+' · '+file.size.toLocaleString()+' bytes';el('file-list').append(li);}
}
async function api(path,options={}){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
  try{
    const response=await fetch(path,{...options,signal:controller.signal,headers:{'Content-Type':'application/json','X-Dashboard-Token':token,...options.headers}});
    const data=await response.json();if(!response.ok){const error=new Error(data.error||'Dashboard request failed.');error.status=response.status;throw error;}return data;
  }catch(error){if(error.name==='AbortError')throw new Error('Local request timed out. Check the connection; retrying unchanged inputs will find the same review.');throw error;}
  finally{clearTimeout(timer);}
}
async function history(append=false){
  if(append&&!historyCursor)return;
  const revision=++historyRevision;el('more-history').disabled=true;
  const query=new URLSearchParams({q:el('history-query').value,status:el('history-status').value,workflow:el('history-workflow').value});
  if(append&&historyCursor)query.set('cursor',historyCursor);
  let page;
  try{page=await api('/api/history?'+query);}finally{if(revision===historyRevision)el('more-history').disabled=false;}
  if(revision!==historyRevision)return;
  historyCursor=page.next_cursor;historyRows=append?[...historyRows,...page.items]:page.items;
  const rows=historyRows;el('run-history').replaceChildren();el('more-history').hidden=!page.has_more;
  el('history-count').textContent=rows.length+' shown · '+page.total+' matching saved reviews';
  if(!rows.length){const p=document.createElement('p');p.className='hint';p.textContent='No reviews yet. Start with a small sample.';el('run-history').append(p);}
  for(const row of rows){
    const button=document.createElement('button');button.className='history-row';
    const name=document.createElement('span');
    const title=document.createElement('strong');title.textContent=row.prompt;
    const date=new Date(row.created);const note=document.createElement('small');
    note.textContent=(Number.isFinite(date.getTime())?date.toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit'}):'Saved review')+' · '+(row.workflow==='full_research'?'Six roles':row.workflow==='researcher_news'?'Two roles':'Researcher only');
    name.append(title,note);
    const status=document.createElement('span');status.textContent=readable(row.status);button.append(name,status);
    button.title=(row.workflow==='full_research'?'Six-role review · ':row.workflow==='researcher_news'?'Two-role review · ':'Researcher · ')+readable(row.status);
    button.onclick=()=>{if(submitting){message('Wait while the server confirms the new review.');return;}if(loading&&current!==row.id){message('Wait for or stop the active run before opening another review.');return;}current=row.id;selectedStage='all';poll();};
    el('run-history').append(button);
  }
}
function renderStages(run){
  const stages=run.stages||{};
  const requested=routes[run.workflow]||routes.researcher;
  for(const role of Object.keys(roleTitles)){
    const status=stages[role]?.status||(role==='researcher'?run.status:'waiting');
    el(statusIds[role]).textContent=requested.includes(role)?readable(status)+elapsed(stages[role]):'Not requested';
    const card=el(statusIds[role]).closest('.agent');card.classList.toggle('selected',requested.includes(role));card.dataset.state=status;
  }
  const handoffs=run.events.filter(event=>event.type==='handoff');
  const active=['running','cancel_requested'].includes(run.status);
  el('team-context').textContent=(active?'Current review':'Saved review')+' · '+(run.workflow==='full_research'?'Six roles':run.workflow==='researcher_news'?'Two roles':'Researcher only')+' · '+readable(run.status);
  const completed=requested.filter(role=>(stages[role]?.status||(role==='researcher'?run.status:''))==='completed').length;
  el('progress').textContent=completed+' of '+requested.length+' research handoffs completed'+(active?(run.status==='cancel_requested'?' · Stopping local review':' · Processing locally'):' · '+readable(run.status));
  el('handoff-status').textContent=handoffs.length?handoffs.map(event=>roleTitles[event.value.from]+' → '+roleTitles[event.value.to]).join(' · '):requested.length>1?(active?'Waiting for the Researcher handoff.':'This run ended before the next role started.'):'Researcher-only review.';
  renderDecision(run);
  renderTabs(run);
}
function renderOutput(run){
  const text=selectedStage==='all'?run.output:(run.stages?.[selectedStage]?.output||(selectedStage==='researcher'&&run.workflow==='researcher'?run.output:''));
  el('empty-output').hidden=Boolean(text);el('output').hidden=!text;el('output').textContent=text||'';
  el('output').setAttribute('aria-label',selectedStage==='all'?'All research handoffs':roleTitles[selectedStage]+' handoff');
  el('download-button').disabled=!run.output;
  el('export-review-button').disabled=!run.output;
}
function renderEvidence(run){
  const evidence=run.evidence;el('evidence-summary').hidden=!evidence;if(!evidence)return;
  const labels={not_audited:'Some CSV files have no recorded audit.',unsupported_schema:'A CSV could not be checked with the supported OHLCV columns.',structural_issues:'Structural issues were recorded. They are not resolved by a completed briefing.',structure_passed:'Recorded CSV structure checks passed. Source accuracy remains unverified.',no_csv:'No CSV files were supplied for structural checks.'};
  el('evidence-status').textContent=labels[evidence.csv_state]||'Evidence needs manual review.';
  el('evidence-summary').dataset.state=evidence.csv_state;el('audit-cards').replaceChildren();
  for(const file of evidence.csv_files){
    const card=document.createElement('div');card.className='audit-card';
    const title=document.createElement('strong');title.textContent=file.name;card.append(title);
    const note=document.createElement('p');note.textContent=file.rows_checked===null?'No completed row count recorded.':file.rows_checked+' rows checked · '+(file.issue_count??'unknown')+' issues · Source unverified';card.append(note);
    if(file.rows_checked!==null&&!file.all_rows_checked){const warning=document.createElement('p');warning.textContent='The audit could not check every row. Do not treat this as a complete scan.';card.append(warning);}
    if(file.issues.length){const list=document.createElement('ul');for(const issue of file.issues){const item=document.createElement('li');item.textContent='File row '+issue.row+': '+issue.issue;list.append(item);}card.append(list);}
    el('audit-cards').append(card);
  }
  el('news-screen-status').textContent=evidence.news_screened?'Headline screening: '+evidence.eligible_headlines+' eligible · '+evidence.excluded_headlines.length+' excluded. Publication times and links remain supplied, not verified.':'Headline screening has not run for this review.';
}
function renderDecision(run){
  const decision=run.result?.decision;
  el('final-briefing').hidden=!decision;
  const risk=run.stages?.risk?.result?.risk_decision,checks=run.stages?.risk?.result?.code_risk_checks;
  el('risk-checks').hidden=!checks;
  if(checks){
    el('risk-checks-status').textContent='Final Risk decision (set by code): '+risk.final+' · Model proposal: '+risk.model_proposal+(risk.overridden?' · Code tightened the proposal.':' · Within the code limit.');
    el('risk-check-list').replaceChildren();
    for(const check of checks){const li=document.createElement('li');li.dataset.limit=check.limit||'';li.textContent=check.check+' · '+check.status+' · '+check.note+(check.limit?' (limits Risk to '+check.limit+')':'');el('risk-check-list').append(li);}
  }
  if(!decision)return;
  el('final-briefing').dataset.status=decision.final_status;
  el('final-status').textContent=decision.final_status;el('final-label').textContent=decision.label;
  el('final-reason').textContent=decision.reason;
  el('final-risk').textContent='Risk decision: '+(decision.risk_decision||'not recorded')+(decision.missing_inputs.length?' · Missing: '+decision.missing_inputs.join(', '):'');
  el('show-briefing').hidden=run.stages?.boss?.status!=='completed';
}
function renderTabs(run){
  const choices=['all',...(routes[run.workflow]||routes.researcher)];
  if(!choices.includes(selectedStage))selectedStage='all';
  el('stage-tabs').replaceChildren();
  for(const role of choices){
    const button=document.createElement('button');button.type='button';button.textContent=role==='all'?'All handoffs':roleTitles[role];
    button.setAttribute('aria-pressed',String(selectedStage===role));
    button.onclick=()=>{selectedStage=role;renderTabs(run);renderOutput(run);};el('stage-tabs').append(button);
  }
}
function activityText(item){
  if(item.type==='build')return 'Dashboard version recorded for this review.';
  if(item.type==='configuration')return 'Local review configuration recorded.';
  const role=roleTitles[item.value?.agent]||'';
  if(item.type==='handoff')return 'Handoff · '+roleTitles[item.value.from]+' → '+roleTitles[item.value.to]+' · '+item.value.message;
  if(item.type==='stage')return role+' · '+readable(item.value.status);
  const detail=item.value?.detail??item.value;
  if(item.type==='screen')return 'News screening · '+detail.eligible_count+' eligible; '+detail.excluded.length+' excluded. See recorded evidence for reasons.';
  if(item.type==='tool')return role+' · '+detail.name+' · '+detail.file;
  if(item.type==='context')return role+' · Received selected written handoffs and recorded audit evidence.';
  return role+(role?' · ':'')+(typeof detail==='string'?detail:'Evidence recorded.');
}
async function poll(){
  clearTimeout(pollTimer);if(!current)return;
  const ident=current,revision=++pollRevision;
  try{
    const run=await api('/api/runs/'+ident);
    if(!SixmanInputs.pollIsCurrent(ident,current,revision,pollRevision,submitting))return;
    lastRun=run;
    const active=['running','cancel_requested'].includes(run.status);setBusy(active);
    el('stop-button').disabled=SixmanInputs.stopDisabled(run.status,run.id,stopRequestedId,submitting);
    if(!active&&stopRequestedId===run.id)stopRequestedId=null;
    el('run-state').textContent=run.status.toUpperCase().replaceAll('_',' ');renderStages(run);
    renderOutput(run);renderEvidence(run);
    el('result-note').textContent=run.result.reason||'The selected local workflow is running. This is real model activity.';
    el('activity').replaceChildren();
    for(const item of run.events){
      const li=document.createElement('li');
      li.textContent=activityText(item);
      el('activity').append(li);
    }
    if(!run.events.length){const li=document.createElement('li');li.textContent='Request queued locally.';el('activity').append(li);}
    el('evidence-details').textContent=JSON.stringify({note:'Fingerprints identify submitted text and application source, not source accuracy.',submitted_text_fingerprints:run.evidence?.submitted_text_fingerprints||[],events:run.events.filter(item=>['build','tool','screen','context'].includes(item.type))},null,2);
    const knownUsage=run.result.usage||Object.values(run.stages||{}).reduce((total,stage)=>({input_tokens:total.input_tokens+(stage.result?.usage?.input_tokens||0),output_tokens:total.output_tokens+(stage.result?.usage?.output_tokens||0)}),{input_tokens:0,output_tokens:0});
    el('usage').textContent=(active?'Recorded so far: ':'')+knownUsage.input_tokens.toLocaleString()+' input tokens · '+knownUsage.output_tokens.toLocaleString()+' output tokens';
    if(active)pollTimer=setTimeout(poll,700);else await history();
  }catch(error){if(SixmanInputs.pollIsCurrent(ident,current,revision,pollRevision,submitting)){message(error.message+' Use Check local connection to reconnect; do not assume the review stopped.');setBusy(false);}}
}
function parseHeadlines(){
  return SixmanInputs.parseHeadlines(el('headlines').value,restoredHeadlines);
}
el('files').addEventListener('change',()=>{sampleFile=null;restoredFiles=null;showFiles();});
el('workflow').onchange=updateWorkflow;
el('export-trade-log-button').onclick=()=>{
  const row=lastRun?.result?.decision?.trade_log;if(!row)return;
  downloadFile(SixmanInputs.tradeLogCsv([row]),'6man-trade-log-'+lastRun.id+'.csv','text/csv');
};
el('export-history-log').onclick=async()=>{
  try{
    const query=new URLSearchParams({q:el('history-query').value,status:el('history-status').value});
    const response=await fetch('/api/trade-log?'+query,{headers:{'X-Dashboard-Token':token}});
    if(!response.ok)throw new Error('Trade-log export failed. Check the local connection.');
    downloadFile(await response.text(),'6man-trade-log.csv','text/csv');
  }catch(error){message(error.message);}
};
el('show-briefing').onclick=()=>{if(lastRun){selectedStage='boss';renderTabs(lastRun);renderOutput(lastRun);el('output').focus();}};
el('sample-button').onclick=()=>{
  invalidatePreview();pendingSubmission=null;
  restoredFiles=null;restoredCutoff=null;restoredHeadlines=null;
  el('prompt').value='Audit SYNTHETIC_sample.csv with audit_uploaded_csv before writing your handoff. Report rows checked, total issue count and exact physical issue rows from the tool result. Prices and headlines are invented demonstration inputs. Identify missing source, session and adjustment details. Later roles should produce research questions and manual checks only. Do not evaluate strategy performance or grant approval.';
  sampleFile=new File(['date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n2099-01-06,101,103,100,102,1200\n2099-01-07,102,101,99,102,900\n'],'SYNTHETIC_sample.csv',{type:'text/csv'});
  el('files').value='';showFiles();el('cutoff').value='2099-01-07T16:00';
  el('headlines').value='2099-01-06T12:00:00Z | SYNTHETIC DEMO: Example report says input data needs review | https://example.com/synthetic-report\n2099-01-08T12:00:00Z | SYNTHETIC DEMO: Future headline that must be excluded | https://example.com/future-demo';
  const demo={market:'SYNTHETIC DEMO market',timeframe:'2099-01-05 to 2099-01-07, daily bars',data_source:'Invented demonstration rows',setup_name:'SYNTHETIC DEMO range breakout',entry_rule:'Simulated entry if a daily close is above the prior 2-day high',stop_rule:'Simulated exit if a daily close is below the prior day low',exit_rule:'Simulated exit after 3 bars or at +2% from entry',position_size:'1 simulated unit',fees_slippage:'$1 per simulated trade plus 0.05% slippage',max_loss_per_trade:'1% of simulated equity',max_daily_loss:'2% of simulated equity',liquidity_assumption:'Fills at the next open; size far below daily volume'};
  for(const key of SixmanInputs.planKeys)el('plan-'+key).value=demo[key];
  message(provider==='ollama'?'Synthetic prices, invented demo headlines and demo rules loaded. The future headline will be excluded, and the sample CSV has a deliberate row error, so expect REJECT. No paid calls.':'Sample loaded. Claude API calls are billable; two-role mode is local-only.');
};
async function readSubmission(){
  const chosen=selectedFiles();
  // Reject oversized selections before loading their contents into browser memory.
  if(chosen.length>5||chosen.reduce((total,file)=>total+file.size,0)>inputBytes)throw new Error('Use up to five small text files within the '+Math.floor(inputBytes/1000)+' KB combined input limit.');
  const files=await Promise.all(chosen.map(async file=>({name:file.name,content:await file.text()})));
  const workflow=el('workflow').value,news=hasNews(workflow)?parseHeadlines():[];
  const cutoff=hasNews(workflow)?SixmanInputs.cutoffForSubmission(el('cutoff').value,restoredCutoff):'';
  const plan=workflow==='full_research'?SixmanInputs.readPlan(key=>el('plan-'+key).value):{};
  const bytes=new TextEncoder().encode(el('prompt').value+files.map(file=>file.content).join('')+JSON.stringify(news)+Object.values(plan).join('')).length;
  if(files.length>5||bytes>inputBytes)throw new Error('Use up to five text files; prompt, files, headlines, rules and limits must fit '+Math.floor(inputBytes/1000)+' KB combined.');
  return {prompt:el('prompt').value,files,workflow,news,cutoff,plan};
}
el('run-form').addEventListener('input',invalidatePreview);
el('files').addEventListener('change',invalidatePreview);
el('preview-button').onclick=async()=>{
  if(loading)return;message('');el('preview-button').disabled=true;const revision=inputRevision;
  try{
    const preview=await api('/api/preview',{method:'POST',body:JSON.stringify(await readSubmission())});
    if(loading||revision!==inputRevision)return;
    const target=el('preview-results');target.replaceChildren();
    const add=text=>{const p=document.createElement('p');p.textContent=text;target.append(p);};
    for(const [name,audit] of Object.entries(preview.csv_audits)){
      add(name+' · '+readable(audit.status)+' · '+(audit.rows_checked??'unknown')+' rows checked · '+(audit.total_issue_count??'unknown')+' issues');
      if(audit.all_rows_checked===false)add('This CSV could not be fully scanned. Remaining records are unchecked.');
      for(const issue of audit.issues_first_25||[])add('File row '+issue.row+': '+issue.issue);
      if(audit.status==='UNSUPPORTED_SCHEMA')add('Required columns: '+audit.required_columns.join(', '));
    }
    if(!Object.keys(preview.csv_audits).length)add('No CSV files supplied.');
    if(preview.code_risk_limit)add('Code checks alone already limit the Risk Manager to '+preview.code_risk_limit+': '+preview.code_risk_reasons.join(' '));
    if(preview.missing_inputs.length)add('Empty inputs (reported as MISSING): '+preview.missing_inputs.join(', ')+'.');
    if(preview.news_requested){add('Headlines: '+preview.eligible_headlines.length+' eligible · '+preview.excluded_headlines.length+' excluded.');for(const row of preview.excluded_headlines)add('Headline '+row.id+': '+readable(row.reason));}
    add(preview.limitations);el('input-preview').hidden=false;
  }catch(error){message(error.message);}finally{el('preview-button').disabled=loading||!token;}
};
el('run-form').onsubmit=async event=>{
  event.preventDefault();if(loading||!connected)return;message('');
  try{
    submitting=true;pollRevision++;clearTimeout(pollTimer);setBusy(true);el('run-state').textContent='STARTING';el('progress').textContent='Preparing inputs and waiting for the server to confirm this review.';el('final-briefing').hidden=true;
    const submission=await readSubmission(),workflow=submission.workflow;
    pendingSubmission=SixmanInputs.submissionIdentity(submission,pendingSubmission,()=>crypto.randomUUID().replaceAll('-',''));
    const result=await api('/api/runs',{method:'POST',body:JSON.stringify({...submission,request_id:pendingSubmission.id})});
    submitting=false;pendingSubmission=null;current=result.id;selectedStage='all';el('output').textContent='';el('usage').textContent=workflow==='full_research'?'Up to 3 Researcher calls + 5 text-only review calls':hasNews(workflow)?'Up to 3 Researcher calls + 1 News Analyst call':'Up to 3 Researcher calls';await poll();
  }catch(error){
    if(error.status&&error.status<500)pendingSubmission=null;submitting=false;setBusy(false);
    if(pendingSubmission){el('run-state').textContent='CHECK CONNECTION';el('progress').textContent='The start response was lost. Check the local connection to find the original review; do not assume it stopped.';el('team-context').textContent='Waiting for start confirmation. Any displayed handoffs belong to the previous review.';}
    else if(lastRun){renderStages(lastRun);renderOutput(lastRun);}
    else{el('run-state').textContent='NOT STARTED';el('progress').textContent='No review was started. Correct the input or connection issue and try again.';}
    message(error.message+' Use Check local connection if the review may already have started.');
  }
};
el('stop-button').onclick=async()=>{
  const ident=current;stopRequestedId=ident;el('stop-button').disabled=true;
  try{const result=await api('/api/cancel',{method:'POST',body:JSON.stringify({id:ident})});message(result.message);}
  catch(error){if(stopRequestedId===ident)stopRequestedId=null;message(error.message);}
};
el('refresh-history').onclick=()=>history().catch(error=>message(error.message));
el('history-filter-form').onsubmit=event=>{event.preventDefault();history().catch(error=>message(error.message));};
el('history-filter-form').addEventListener('input',()=>{historyRevision++;el('more-history').hidden=true;el('history-count').textContent='Filters changed. Select Search to apply them.';});
el('more-history').onclick=()=>history(true).catch(error=>message(error.message));
function downloadFile(text,name,type){
  const url=URL.createObjectURL(new Blob([text],{type}));const link=document.createElement('a');link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
el('reuse-button').onclick=()=>{
  if(!lastRun||loading)return;
  invalidatePreview();pendingSubmission=null;
  el('prompt').value=lastRun.prompt;sampleFile=null;
  restoredFiles=Object.entries(lastRun.files).map(([name,text])=>new File([text],name,{type:'text/plain'}));el('files').value='';showFiles();
  const mode=el('workflow').options;const allowed=Array.from(mode).find(option=>option.value===lastRun.workflow&&!option.disabled);
  el('workflow').value=allowed?lastRun.workflow:'researcher';updateWorkflow();
  restoredHeadlines=SixmanInputs.restoreHeadlines(lastRun.news);el('headlines').value=restoredHeadlines.text;
  restoredCutoff=SixmanInputs.restoreCutoff(lastRun.cutoff);el('cutoff').value=restoredCutoff?.local||'';
  for(const key of SixmanInputs.planKeys)el('plan-'+key).value=lastRun.plan?.[key]||'';
  message('Saved inputs loaded for a new review. You can supply missing headlines or change your evidence. The original review stays saved.');el('prompt').focus();
};
el('export-review-button').onclick=()=>{
  if(!lastRun?.output)return;
  const review=SixmanInputs.createReviewExport(lastRun);
  downloadFile(JSON.stringify(review,null,2),'6man-review-'+lastRun.id+'.json','application/json');
};
el('download-button').onclick=()=>{
  if(!lastRun?.output)return;
  const decision=lastRun.result?.decision;
  const text=['6MAN — RESEARCH HANDOFFS',`Run: ${lastRun.id}`,`Workflow: ${lastRun.workflow||'researcher'}`,`Status: ${lastRun.status}`,`Created: ${lastRun.created}`,
    ...(decision?[`Final simulation status (set by code): ${decision.final_status}`,decision.label]:[]),'No trade, live-trading or historical-testing authorization.','',lastRun.output,'',lastRun.result.reason||''].join('\n');
  downloadFile(text,'6man-handoffs-'+lastRun.id+'.txt','text/plain');
};
el('check-connection').onclick=()=>init(true);
async function init(refresh=false){
  if(checkingConnection)return;checkingConnection=true;el('check-connection').disabled=true;
  try{
    const session=await api('/api/session');token=session.token;connected=session.connected;provider=session.provider;inputBytes=session.input_bytes;
    el('connection').textContent=connected?(provider==='ollama'?'Local Ollama ready · ':'API key loaded · ')+session.model:(provider==='ollama'?'Open Ollama to connect':'API key needed');
    el('provider-badge').textContent=provider==='ollama'?'LOCAL QWEN3':'CLAUDE API';
    el('input-limit').textContent='CSV, text, Markdown or JSON · '+Math.floor(inputBytes/1000)+' KB combined with headlines';
    el('privacy').textContent=provider==='ollama'?'Your prompt and selected evidence stay on this computer. No API key or paid AI calls.':'Your evidence is sent to Anthropic. API usage is billed to your account.';
    availableRoles=session.connected_roles||[];
    for(const option of el('workflow').options)option.disabled=!(session.workflows||['researcher','researcher_news']).includes(option.value);
    if(provider!=='ollama'||el('workflow').selectedOptions[0].disabled)el('workflow').value=provider==='ollama'?'researcher_news':'researcher';
    updateWorkflow();
    el('timezone-note').textContent='Cutoff uses your computer’s time zone: '+Intl.DateTimeFormat().resolvedOptions().timeZone+'. Publication times must include their own timezone.';
    el('setup-note').textContent=session.connection_note;el('connection').classList.toggle('ready',connected);el('setup').hidden=connected;
    for(const role of Object.keys(roleTitles)){
      const ready=connected&&availableRoles.includes(role);el(statusIds[role]).textContent=ready?'Ready locally':'Not connected';el(statusIds[role]).closest('.agent').classList.toggle('selected',ready);
    }
    el('scope-note').textContent=availableRoles.length+' roles available. Simulation-only statuses set by code; no code execution, backtests or trades.';
    el('page-status').textContent=availableRoles.length+' roles available · Every handoff visible.';
    setBusy(false);if(!refresh)await history();
    if(session.active){if(current!==session.active)selectedStage='all';current=session.active;if(pendingSubmission?.id===current)pendingSubmission=null;await poll();}
    else if(refresh&&pendingSubmission){
      try{const recovered=await api('/api/runs/'+pendingSubmission.id);current=recovered.id;pendingSubmission=null;selectedStage='all';await poll();}
      catch(error){if(error.status!==404)throw error;}
    }
    else if(refresh&&lastRun){renderStages(lastRun);renderOutput(lastRun);}
    if(refresh)message(connected?'Local connection checked. Your current inputs are preserved.':session.connection_note+' Your current inputs are preserved.');
  }catch(error){
    connected=false;token='';availableRoles=[];setBusy(false);el('connection').textContent='Local server unavailable';el('connection').classList.remove('ready');
    for(const role of Object.keys(roleTitles)){
      const saved=lastRun?.stages?.[role]?.status;el(statusIds[role]).textContent=saved?readable(saved)+' (saved)':'Not connected';el(statusIds[role]).closest('.agent').classList.remove('selected');
    }
    el('scope-note').textContent='Live connection unavailable. Any displayed handoffs are saved research.';el('page-status').textContent='No live connection · Current inputs preserved.';
    message('Local server unavailable. Start 6man using its Windows launcher, then check the connection again. Your current inputs are preserved.');
  }
  finally{checkingConnection=false;el('check-connection').disabled=loading;}
}
init();
