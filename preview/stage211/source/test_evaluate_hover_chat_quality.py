import hashlib,json,unittest
from evaluate_hover_chat_quality import evaluate,objective,ROUTE,PROMPTS

MODEL='sample:1b'
DEST='http://127.0.0.1:11435'
def case(name='simple',text='2 + 2 equals 4.',ok=True,finish='stop'):
 return {'case':name,'prompt':PROMPTS[name],'visible_text':text,'visible_chars':len(text),
 'visible_deltas':1,'first_visible_s':.2,'elapsed_s':1,'transport_error':None,
 'final':{'text':text,'model':MODEL,'route':ROUTE,'ok':ok,'incomplete':not ok,'finish_reason':finish,
 'task':{'state':'done' if ok else 'failed','route':ROUTE}},'complete':ok,'stream_matches_final':True}
def fixture(rows):
 return {'source':'synthetic only','evidence_kind':'synthetic','model_status':{'local_model':MODEL,'local_destination':DEST,'local_available':True,'gateway_configured':False},
 'selected_settings':{'think':False,'temperature':0,'num_ctx':2048,'num_predict':1024},'no_note_writes':True,'cases':rows}
def read(data,kind='synthetic',sha=None):
 raw=json.dumps(data).encode();return evaluate(raw,sha or hashlib.sha256(raw).hexdigest(),MODEL,DEST,kind)

class QualityEvidenceTests(unittest.TestCase):
 def test_correct_wrong_incomplete_are_distinct(self):
    self.assertEqual(read(fixture([case()]))['cases'][0]['objective'],'pass')
    r=read(fixture([case(text='2 + 2 equals 5.')]))
    self.assertEqual(r['transport_pass'],1);self.assertEqual(r['completed'],1)
    self.assertEqual(r['cases'][0]['objective'],'fail')
    r=read(fixture([case(ok=False,finish='length')]))
    self.assertEqual(r['transport_pass'],1);self.assertEqual(r['completed'],0)
    self.assertTrue(r['cases'][0]['partial_preserved'])
    self.assertEqual(r['cases'][0]['finish_reason'],'length')
 def test_numeric_checks_not_language_accuracy(self):
    self.assertEqual(objective('mixed','4 A',True),'numeric-only pass; manual explanation required')
    self.assertEqual(objective('tamil','3 A',True),'numeric-only fail; manual explanation required')
    self.assertIn('manual',objective('simple','4 or 5',True))
    self.assertIn('manual',objective('dwt','threshold code sample',True))
 def test_mismatch_stop_and_no_final(self):
    c=case();c['final']['text']='other';c['stream_matches_final']=False
    self.assertEqual(read(fixture([c]))['transport_pass'],0)
    c=case();c['final']['finish_reason']='length'
    self.assertEqual(read(fixture([c]))['completed'],0)
    c=case();c.update(final=None,transport_error='TimeoutError',complete=False,stream_matches_final=False)
    r=read(fixture([c]));self.assertEqual(r['transport_pass'],0);self.assertIsNone(r['median_elapsed_s'])
 def test_actual_local_refusal_and_stop_are_not_model_output(self):
    for route,task_route,state in (("offline","offline","failed"),("cancelled","emergency stop","cancelled")):
      c=case();c["final"]={"ok":False,"text":"Request refused","route":route,"task":{"state":state,"route":task_route}}
      c.update(complete=False,stream_matches_final=False)
      row=read(fixture([c]))['cases'][0]
      self.assertFalse(row['complete']);self.assertFalse(row['partial_preserved']);self.assertIn('no verified reply',row['transport'])
      c['final']['route']="opt-in free gateway (may use cloud)"
      with self.assertRaises(ValueError):read(fixture([c]))
 def test_reject_model_destination_prompt_and_false_flags(self):
    for modify in [lambda d:d['model_status'].update(local_destination='http://remote.invalid'),
                   lambda d:d['cases'][0]['final'].update(model='different'),
                   lambda d:d['cases'][0].update(prompt='different'),
                   lambda d:d['cases'][0].update(visible_chars=0),
                   lambda d:d['cases'][0].update(stream_matches_final=False),
                   lambda d:d['cases'][0].update(complete=False),
                   lambda d:d['cases'][0].update(first_visible_s=2),
                   lambda d:d['cases'].append(case()),
                   lambda d:d.update(cases=[])]:
      d=fixture([case()]);modify(d)
      with self.assertRaises(ValueError):read(d)
 def test_provenance_digest_insufficient_and_rubric(self):
    d=fixture([case('dwt','fake code threshold')])
    with self.assertRaises(ValueError):read(d,'operator-attested')
    with self.assertRaises(ValueError):read(d,'historical-stage77')
    with self.assertRaises(ValueError):read(d,sha='0'*64)
    r=read(d);self.assertEqual(r['provenance'],'synthetic');self.assertEqual(len(r['missing_cases']),5)
    self.assertIn('16-value',r['cases'][0]['manual_rubric'])
    self.assertNotIn('fake code',json.dumps(r))
