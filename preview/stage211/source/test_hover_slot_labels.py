"""Actual HTTP local label persistence; no account or provider connection."""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels
class Labels(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);(self.root/'demo').mkdir()
    self.models=FakeModels()
 def tearDown(self):self.temp.cleanup();self.assertEqual(self.models.calls,[])
 def open(self):
    app=LocalFirst(self.root,self.models);server=LocalServer(0,app);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def call(data=None,token=True,origin=None,path='/api/slot-labels'):
      headers={'Origin':origin or server.origin,'Content-Type':'application/json'}
      if token:headers['X-LocalFirst-Token']=server.token
      req=Request(server.origin+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
      with build_opener(ProxyHandler({})).open(req,timeout=5) as res:self.assertEqual(res.status,200);return json.load(res)
    def close():server.shutdown();server.server_close();thread.join(2)
    return app,call,close
 def test_actual_authenticated_label_restart_isolation_and_reset(self):
    app,call,close=self.open()
    try:
      self.assertEqual(call(),{'ok':True,'schema':1,'revision':0,'labels':{}})
      self.assertFalse((self.root/'.hover-slot-labels.json').exists())
      first=call({'provider':'claude','slot':2,'label':'Study','revision':0});self.assertEqual(first['labels'],{'claude:2':'Study'})
      second=call({'provider':'gpt','slot':2,'label':'Personal','revision':1});self.assertEqual(second['labels'],{'claude:2':'Study','gpt:2':'Personal'})
      self.assertFalse(call({'provider':'gemini','slot':1,'label':'Other','revision':0})['ok'])
      self.assertEqual(call(),second)
      r=call(path='/api/provider-connections');self.assertIsNone(r['active']);self.assertEqual(r['provider_requests'],0)
      self.assertTrue(all(p['preferred_slot']==1 and all(not x['connected'] for x in p['slots']) for p in r['providers']))
    finally:close()
    app,call,close=self.open()
    try:
      self.assertEqual(call(),second)
      reset=call({'provider':'claude','slot':2,'label':'','revision':2});self.assertEqual(reset['labels'],{'gpt:2':'Personal'})
      self.assertEqual(reset['revision'],3)
      app.stop();self.assertFalse(call({'provider':'gpt','slot':2,'label':'New','revision':3})['ok']);self.assertEqual(call(),reset)
      print(json.dumps({'actual_authenticated_http':True,'restart_persisted':True,'distinct_slots_independent':True,'reset_one_preserves_other':True,'stale_revision_rejected':True,'provider_requests':0,'active_route':None,'stop_refused_edit':True}))
    finally:close()
 def test_settings_ui_and_local_snapshot_exact_provider_binding(self):
    app,call,close=self.open()
    try:
      # Actual HTTP static UI and exact authenticated metadata route; no browser simulated here.
      server_url=next(cell.cell_contents.origin for cell in call.__closure__ if isinstance(cell.cell_contents,LocalServer))
      with build_opener(ProxyHandler({})).open(server_url+'/',timeout=5) as res:
        page=res.read().decode('utf8');self.assertEqual(res.status,200)
      self.assertIn('id="refreshConnectionLabels"',page);self.assertIn('id="connectionSlotLabel"',page);self.assertIn('id="connectionSetupPanel"',page);self.assertIn('id="connectionEvidence"',page)
      with build_opener(ProxyHandler({})).open(server_url+'/app.js',timeout=5) as res:
        body=res.read().decode('utf8');self.assertIn('slotCaption(id,slot)',body)
      self.assertTrue(call({'provider':'claude','slot':2,'label':'Research','revision':0})['ok'])
      self.assertTrue(call({'provider':'gpt','slot':2,'label':'Personal','revision':1})['ok'])
      self.assertEqual(call()['labels'],{'claude:2':'Research','gpt:2':'Personal'})
      r=call(path='/api/provider-connections');self.assertIsNone(r['active']);self.assertEqual(r['provider_requests'],0)
      self.assertTrue(all(x['preferred_slot']==1 for x in r['providers']))
      print(json.dumps({'actual_http_settings_page':True,'actual_http_script':True,'exact_slot_names':True,'provider_requests':0,'active':None,'preferences_unchanged':True}))
    finally:close()
 def test_invalid_secret_or_scope_and_corrupt_no_reset(self):
    app,call,close=self.open()
    try:
      for label in ('user@example.com','password','api-key','a'*25,' trailing','<script>',''):
        slot=6 if label=='' else 2
        self.assertFalse(call({'provider':'claude','slot':slot,'label':label,'revision':0})['ok'])
      for kwargs in ({'token':False},{'origin':'https://invalid.example'}):
        with self.assertRaises(HTTPError) as error:call(**kwargs)
        self.assertEqual(error.exception.code,403)
      p=self.root/'.hover-slot-labels.json';p.write_bytes(b'corrupt')
      self.assertFalse(call()['ok']);self.assertFalse(call({'provider':'claude','slot':2,'label':'Study','revision':0})['ok']);self.assertEqual(p.read_bytes(),b'corrupt')
    finally:close()
 def test_existing_lock_and_link_refuse_no_mutation(self):
    app,call,close=self.open()
    try:
      lock=self.root/'.hover-slot-labels.lock';lock.write_bytes(b'owned')
      self.assertFalse(call({'provider':'gpt','slot':1,'label':'Study','revision':0})['ok']);self.assertEqual(lock.read_bytes(),b'owned');lock.unlink()
      p=self.root/'.hover-slot-labels.json';other=self.root/'other';other.write_bytes(b'untouched')
      try:p.symlink_to(other)
      except (OSError,NotImplementedError):return
      self.assertFalse(call()['ok']);self.assertFalse(call({'provider':'gpt','slot':1,'label':'Study','revision':0})['ok']);self.assertEqual(other.read_bytes(),b'untouched')
    finally:close()
if __name__=='__main__':unittest.main()
