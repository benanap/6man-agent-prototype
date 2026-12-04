'use strict';
const SixmanInputs=(()=>{
  // Keep in step with decision_rules.PLAN_FIELDS and TRADE_LOG_COLUMNS.
  const planKeys=Object.freeze(['market','timeframe','data_source','setup_name','entry_rule','stop_rule','exit_rule','position_size','fees_slippage','max_loss_per_trade','max_daily_loss','liquidity_assumption']);
  const tradeLogColumns=Object.freeze(['DATE AND TIME','MARKET','TIMEFRAME','DATA SOURCE','SETUP','RESEARCH CONFIDENCE','NEWS SUMMARY','ENTRY RULE','STOP RULE','EXIT RULE','SIMULATED SIZE','FEES AND SLIPPAGE','RISK DECISION','BOSS DECISION','OUTCOME','RULES FOLLOWED','NOTES']);
  function readPlan(valueOf){
    // Only filled fields are sent; the server treats absent fields as MISSING.
    const plan={};for(const key of planKeys){const value=String(valueOf(key)??'').trim();if(value)plan[key]=value;}return plan;
  }
  function csvCell(value){
    let text=String(value??'');if(/^[=+\-@\t\r]/.test(text))text="'"+text;
    return /[",\r\n]/.test(text)?'"'+text.replaceAll('"','""')+'"':text;
  }
  function tradeLogCsv(rows){return [tradeLogColumns,...rows.map(row=>tradeLogColumns.map(column=>row[column]??''))].map(cells=>cells.map(csvCell).join(',')).join('\r\n')+'\r\n';}
  function parseHeadlines(text,restored){
    if(restored&&text===restored.text)return restored.rows.map(row=>({...row}));
    if(!text.trim())return [];
    return text.split('\n').filter(line=>line.trim()).map((line,index)=>{
      const fields=line.split('|').map(value=>value.trim());
      if(fields.length<3)throw new Error('Headline line '+(index+1)+': use publication time | headline | source link.');
      return {published_at:fields[0],headline:fields.slice(1,-1).join(' | '),url:fields[fields.length-1]};
    });
  }
  function restoreHeadlines(rows){return {text:rows.map(row=>[row.published_at,row.headline,row.url].join(' | ')).join('\n'),rows:rows.map(row=>({...row}))};}
  function restoreCutoff(utc){
    if(!utc)return null;
    const date=new Date(utc);if(!Number.isFinite(date.getTime()))throw new Error('Saved cutoff is invalid.');
    const local=new Date(date.getTime()-date.getTimezoneOffset()*60000);
    return {local:local.toISOString().slice(0,-1),utc};
  }
  function cutoffForSubmission(local,restored){
    if(!local)return '';
    // Preserve the original UTC instant when an ambiguous local wall time was
    // restored from history, rather than asking Date to choose a DST occurrence.
    if(restored&&new Date(local+'Z').getTime()===new Date(restored.local+'Z').getTime())return restored.utc;
    const date=new Date(local);if(!Number.isFinite(date.getTime()))throw new Error('Choose a valid decision cutoff.');
    return date.toISOString();
  }
  function createReviewExport(run){
    return {format:'6man-research-review-v1',id:run.id,created:run.created,status:run.status,workflow:run.workflow,
      instruction:run.prompt,cutoff:run.cutoff,supplied_headlines:run.news,supplied_strategy_rules_and_limits:run.plan||{},submitted_filenames:Object.keys(run.files),
      final_decision:run.result?.decision||null,
      recorded_evidence:run.evidence,stages:run.stages,result:run.result,
      authority:{risk_approval:false,historical_authorization:false,execution_authorized:false},
      note:'Research handoffs only. Raw submitted file contents are omitted. Source links and publication times are unverified. Model prose and supplied claims still require manual review.'};
  }
  function submissionIdentity(submission,pending,createId){
    const signature=JSON.stringify(submission);
    return pending&&pending.signature===signature?pending:{id:createId(),signature};
  }
  function stopDisabled(status,id,requestedId,submitting=false){return submitting||!id||!['running','cancel_requested'].includes(status)||status==='cancel_requested'||id===requestedId;}
  function pollIsCurrent(requestId,currentId,revision,latestRevision,submitting=false){return !submitting&&requestId===currentId&&revision===latestRevision;}
  return Object.freeze({planKeys,tradeLogColumns,readPlan,tradeLogCsv,parseHeadlines,restoreHeadlines,restoreCutoff,cutoffForSubmission,createReviewExport,submissionIdentity,stopDisabled,pollIsCurrent});
})();
if(typeof module!=='undefined'&&module.exports)module.exports=SixmanInputs;
