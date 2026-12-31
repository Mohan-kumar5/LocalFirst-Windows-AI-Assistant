"""Actual authenticated local settings endpoint; no credential or provider inference."""
import json,tempfile,threading,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from localfirst_agents import AgentRegistry
from hover_provider_connections import connection_readiness
from test_core import FakeModels

class ProviderConnectionTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();p=Path(self.tmp.name);(p/'demo').mkdir()
    self.models=FakeModels();self.app=LocalFirst(p,models=self.models);self.server=LocalServer(0,self.app)
    self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
 def tearDown(self):
    self.server.shutdown();self.server.server_close();self.thread.join(2);self.tmp.cleanup()
    self.assertEqual(self.models.calls,[])
 def get(self,token=True,origin=None,host=None):
    headers={}
    if token:headers['X-LocalFirst-Token']=self.server.token
    if origin:headers['Origin']=origin
    if host:headers['Host']=host
    req=Request(self.server.origin+'/api/provider-connections',headers=headers)
    with urlopen(req,timeout=5) as res:return json.loads(res.read())
 def test_empty_real_slots_and_exact_cost_destinations(self):
    data=self.get();self.assertEqual(data['kind'],'real-provider-readiness');self.assertFalse(data['authorization_enabled']);self.assertIsNone(data['active'])
    self.assertEqual(data['provider_requests'],0);self.assertEqual([p['provider'] for p in data['providers']],['claude','gpt','gemini'])
    for p in data['providers']:
     self.assertEqual([s['slot'] for s in p['slots']],list(range(1,6)))
     self.assertTrue(all(s['state']=='empty' and s['identity'] is None and not s['connected'] for s in p['slots']))
     self.assertFalse(p['can_connect'] or p['can_select'] or p['can_signout'] or p['models_verified'])
     self.assertIsNone(p['active_slot']);self.assertIsNone(p['active_model']);self.assertIn('possible charges',p['cost'])
    self.assertEqual(data['providers'][1]['method'],'siwc');self.assertEqual(data['providers'][1]['candidate_models'],[])
    self.assertIn('signed-identity-and-crypto',[g['id'] for g in data['providers'][1]['gates']])
 def test_exact_auth_origin_and_host(self):
    for kwargs in ({'token':False},{'origin':'https://invalid.example'},{'host':'example.invalid'}):
     with self.assertRaises(HTTPError) as caught:self.get(**kwargs)
     self.assertEqual(caught.exception.code,403)
 def test_real_preferred_slot_save_is_not_connection(self):
    a=self.app.agents.snapshot({});profiles={p['id']:p['selected_slot'] for p in a['providers']};profiles['claude']=5
    body=json.dumps({'preferences':a['preferences'],'profiles':profiles}).encode()
    req=Request(self.server.origin+'/api/agent-preferences',data=body,headers={'Content-Type':'application/json','Origin':self.server.origin,'X-LocalFirst-Token':self.server.token})
    with urlopen(req,timeout=5) as response:self.assertTrue(json.loads(response.read())['ok'])
    data=self.get();self.assertEqual(data['providers'][0]['preferred_slot'],5);self.assertIsNone(data['active'])
    self.assertFalse(data['providers'][0]['can_select'])
 def test_chooser_explicit_readiness_matches_saved_slot_without_auth_or_model(self):
    # Exact local route readiness for a changed preference. No credential
    # read, activation, network provider or model; only authenticated HTTP.
    snapshot=self.app.agents.snapshot({});profiles={p['id']:p['selected_slot'] for p in snapshot['providers']}
    profiles['gpt']=3;profiles['claude']=5
    req=Request(self.server.origin+'/api/agent-preferences',data=json.dumps({'preferences':snapshot['preferences'],'profiles':profiles}).encode(),headers={'Content-Type':'application/json','Origin':self.server.origin,'X-LocalFirst-Token':self.server.token})
    with urlopen(req,timeout=5) as res:self.assertEqual(res.status,200);self.assertTrue(json.loads(res.read())['ok'])
    first=self.get();second=self.get();self.assertEqual(first,second)
    self.assertEqual({p['provider']:p['preferred_slot'] for p in first['providers']},{'claude':5,'gpt':3,'gemini':1})
    self.assertIsNone(first['active']);self.assertFalse(first['authorization_enabled']);self.assertEqual(first['provider_requests'],0)
    for p in first['providers']:
      self.assertFalse(p['models_verified']);self.assertIsNone(p['active_slot']);self.assertIsNone(p['active_model'])
      self.assertTrue(all(s['identity'] is None and not s['connected'] for s in p['slots']))
    self.assertEqual(self.models.calls,[])
    self.app.stop();self.assertTrue(self.get()['stopped'])
    print(json.dumps({'actual_authenticated_local_reads':True,'preferred_slots':{'claude':5,'gpt':3,'gemini':1},'active_external':None,'provider_requests':0,'models_verified':False,'all_15_slots_unconnected':True,'repeat_read_same':True,'stop_reported':True}))
 def test_no_mutation_endpoints_and_stop_state(self):
    for path in ('/api/provider-connections','/api/provider-connect','/api/provider-select','/api/provider-signout'):
     req=Request(self.server.origin+path,data=b'{}',headers={'Content-Type':'application/json','Origin':self.server.origin,'X-LocalFirst-Token':self.server.token})
     with self.assertRaises(HTTPError) as e:urlopen(req,timeout=5)
     self.assertIn(e.exception.code,(403,404,405))
    self.app.stop();self.assertTrue(self.get()['stopped'])
 def test_fixture_matches_actual_status(self):
    p=Path(__file__).with_name('provider_connection_ui_fixture.json')
    self.assertEqual(json.loads(p.read_text()),connection_readiness(AgentRegistry().snapshot({})))
if __name__=='__main__':unittest.main()
