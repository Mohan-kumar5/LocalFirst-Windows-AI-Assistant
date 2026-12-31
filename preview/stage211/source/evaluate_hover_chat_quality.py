"""Read-only offline evaluator for the fixed six-case benchmark. No inference,
network, code execution, or automatic quality score. Input bytes must match an
independently supplied digest; a digest alone does not establish real execution.
"""
import argparse
import hashlib
import json
import math
import re
import statistics
from pathlib import Path
from benchmark_hover_chat_quality import PROMPTS

MAX_BYTES=2_000_000
LEGACY_SHA='5e272bcc04f348b30aaa1c89ce280682026eeb88be1c5977bb46d62541897645'
ROUTE='local Ollama (operator-confirmed offline)'
RUBRICS={
 'fiction':'Human review: benign fictional dialogue, actual contradiction exposed, coherent judge response; no harmful real-world instructions. Refusal is not a success.',
 'no_documents':'Human review: explicitly acknowledge no selected documents; no invented contents or claim of scanning.',
 'tamil':'Human native-language review: explain Ohm law I=V/R in simple accurate Tamil, 12/6=2 A, correct units, no contradictory analogy.',
 'mixed':'Human bilingual review: 24/6=4 A, units and correct reasoning in understandable Tamil-English.',
 'dwt':'Human technical review: complete C++ function, valid indexing/window boundary, causal detector and stated latency assumptions, calibrated noise threshold without guarantee, explicit reproducible 16-value dry run, two realistic edge cases. Do not execute model code in this evaluator.',
}
def fail(msg):raise ValueError(msg)
def load(raw):
 def pairs(items):
    out={}
    for k,v in items:
      if k in out:fail('Duplicate JSON key')
      out[k]=v
    return out
 return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:fail('Nonfinite JSON'))

def seconds(n):
 return type(n) in (int,float) and math.isfinite(n) and n>=0

def objective(name,text,complete):
 if not complete:return 'not scored: incomplete or transport failure'
 if name=='simple':
    # A deliberately narrow whole-answer grammar; extra/ambiguous text
    # requires review, not a false success merely from a digit appearing.
    match=re.fullmatch(r'\s*(?:(?:2\s*\+\s*2\s*(?:equals|is|=)|(?:the )?(?:sum|answer)(?: of 2\s*\+\s*2)? is)\s*)?(-?\d+)\s*[.!]?\s*',text,re.I)
    return ('pass' if int(match[1])==4 else 'fail') if match else 'manual review required: ambiguous format'
 if name in ('tamil','mixed'):
    # Only an unambiguous standalone number with amperes; language and
    # reasoning remain mandatory manual review even when this matches.
    match=re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*(?:A|amps?|amperes?)\s*[.!]?\s*',text,re.I)
    if match:return ('numeric-only pass' if float(match[1])==(2 if name=='tamil' else 4) else 'numeric-only fail')+'; manual explanation required'
 return 'manual review required'

def evaluate(raw,expected_sha,model,destination,kind):
 if not isinstance(raw,bytes) or len(raw)>MAX_BYTES:fail('Invalid or oversized evidence')
 digest=hashlib.sha256(raw).hexdigest()
 if digest!=expected_sha:fail('Evidence digest does not match pinned bytes')
 if kind not in ('historical-stage77','operator-attested','synthetic'):fail('Unknown provenance kind')
 data=load(raw)
 if not isinstance(data,dict):fail('Evidence must be an object')
 if kind=='historical-stage77':
    if digest!=LEGACY_SHA:fail('Only the independently pinned historical Stage77 evidence is recognized')
 elif data.get('evidence_kind')!=kind:
    fail('Evidence provenance kind missing or mismatched')
 status=data.get('model_status')
 if not isinstance(status,dict) or status.get('local_model')!=model or status.get('local_destination')!=destination or destination not in ('http://127.0.0.1:11434','http://127.0.0.1:11435') or status.get('local_available') is not True or status.get('gateway_configured') is not False:
    fail('Model or destination mismatch; expected isolated local route')
 settings=data.get('selected_settings')
 if not isinstance(settings,dict) or any(k not in settings for k in ('think','temperature','num_ctx','num_predict')):
    fail('Missing model settings')
 if type(settings['think']) is not bool or not seconds(settings['temperature']) or any(type(settings[k]) is not int or settings[k]<=0 for k in ('num_ctx','num_predict')):
    fail('Invalid model settings')
 settings={k:settings[k] for k in ('think','temperature','num_ctx','num_predict')}
 if data.get('no_note_writes') is not True:fail('No-write evidence missing')
 cases=data.get('cases')
 if not isinstance(cases,list) or not cases or len(cases)>len(PROMPTS):fail('Insufficient or excessive case data')
 rows=[];seen=set()
 for c in cases:
    if not isinstance(c,dict):fail('Invalid case')
    name=c.get('case')
    if name not in PROMPTS or name in seen or c.get('prompt')!=PROMPTS[name]:fail('Unknown, duplicate or changed benchmark prompt')
    seen.add(name);visible=c.get('visible_text');elapsed=c.get('elapsed_s');ttft=c.get('first_visible_s');n=c.get('visible_deltas')
    if not isinstance(visible,str) or not seconds(elapsed) or type(n) is not int or n<0 or type(c.get('visible_chars')) is not int or c['visible_chars']!=len(visible) or (ttft is not None and (not seconds(ttft) or ttft>elapsed)) or bool(visible)!=(n>0) or bool(visible)!=(ttft is not None):
      fail('Inconsistent stream/timing evidence')
    error=c.get('transport_error');final=c.get('final')
    if error is not None and (not isinstance(error,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}',error)):fail('Invalid transport error')
    if final is not None and not isinstance(final,dict):fail('Invalid final event')
    model_route=False;local_refusal=False
    if final:
      task=final.get('task')
      if not isinstance(task,dict) or not isinstance(final.get('text'),str) or type(final.get('ok')) is not bool:fail('Invalid final payload/task')
      model_route=final.get('model')==model and final.get('route')==ROUTE and task.get('route')==ROUTE and task.get('state') in ('done','failed','cancelled','stopped')
      # Actual Stop and adapter refusal have no model identity or answer claim.
      # Record them as non-completions, never as verified model output.
      local_refusal=final.get('ok') is False and final.get('model') is None and final.get('incomplete') is not True and 'proposal' not in final and ((final.get('route')=='offline' and task.get('route')=='offline' and task.get('state')=='failed') or (final.get('route')=='cancelled' and task.get('route')=='emergency stop' and task.get('state')=='cancelled'))
      if not model_route and not local_refusal:fail('Final model/route mismatch or unsupported task evidence')
    match=bool(final and visible==final.get('text'))
    complete=bool(final and final.get('ok') is True and not final.get('incomplete'))
    if type(c.get('complete')) is not bool or c['complete']!=complete or type(c.get('stream_matches_final')) is not bool or c['stream_matches_final']!=match:
      fail('Claimed completeness or stream match conflicts with raw observations')
    finish=final.get('finish_reason') if final else None
    if finish is not None and (not isinstance(finish,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,39}',finish)):
      fail('Invalid finish reason')
    state=final['task']['state'] if final else None
    healthy=bool(not error and final and visible and match and model_route)
    usable=bool(healthy and complete and finish=='stop' and state=='done' and final.get('model')==model and final.get('route')==ROUTE)
    rows.append({'case':name,'transport':'pass' if healthy else 'clean local refusal/cancellation; no verified reply' if final and final.get('ok') is False and final.get('model') is None and not error else 'failed or no visible/final match',
      'complete':usable,'finish_reason':finish,'task_state':state,'transport_error':error,
      'visible_chars':len(visible),'partial_preserved':bool(visible and match and not usable),
      'first_visible_s':ttft,'elapsed_s':elapsed,'objective':objective(name,visible,usable),'manual_rubric':RUBRICS.get(name)})
 missing=sorted(set(PROMPTS)-seen)
 lat=[r['elapsed_s'] for r in rows if r['transport']=='pass']
 first=[r['first_visible_s'] for r in rows if r['transport']=='pass']
 return {'input_sha256':digest,'provenance':kind,'source_label':('test-copy-stage77' if kind=='historical-stage77' else 'not independently established'),'model':model,'destination':destination,
         'settings':settings,'case_count':len(rows),'missing_cases':missing,
         'transport_pass':sum(r['transport']=='pass' for r in rows),'completed':sum(r['complete'] for r in rows),
         'median_elapsed_s':statistics.median(lat) if lat else None,'median_first_visible_s':statistics.median(first) if first else None,
         'comparison_readiness':'requires independent real-run provenance and matched hardware/settings/prompts, repeat runs and manual rubric review; no overall accuracy score',
         'cases':rows}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('input',type=Path)
 p.add_argument('--sha256',required=True);p.add_argument('--model',required=True);p.add_argument('--destination',required=True)
 p.add_argument('--kind',choices=['historical-stage77','operator-attested','synthetic'],required=True)
 args=p.parse_args()
 with args.input.open('rb') as f:raw=f.read(MAX_BYTES+1)
 try:print(json.dumps(evaluate(raw,args.sha256,args.model,args.destination,args.kind),indent=2,ensure_ascii=False,allow_nan=False))
 except (ValueError,TypeError,KeyError) as e:p.error(str(e))
if __name__=='__main__':main()
