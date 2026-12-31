import json,tempfile,threading,unittest,hashlib
from unittest.mock import patch
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class ServerTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.tmp=tempfile.TemporaryDirectory();root=Path(cls.tmp.name);(root/'demo'/'notes').mkdir(parents=True)
    (root/'demo'/'data.md').write_text('copper 3 feeder demo',encoding='utf-8')
    cls.app=LocalFirst(root,FakeModels(),launcher=lambda a:'launched')
    cls.server=LocalServer(0,cls.app);cls.t=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.t.start()
 @classmethod
 def tearDownClass(cls):
    cls.server.shutdown();cls.server.server_close();cls.t.join(2);cls.tmp.cleanup()
 def call(self,path,body=None,token=True,origin=True,host=None):
    headers={}
    if token:headers['X-LocalFirst-Token']=self.server.token
    if origin:headers['Origin']=self.server.origin
    if host:headers['Host']=host
    if body is not None:headers['Content-Type']='application/json';data=json.dumps(body).encode()
    else:data=None
    try:
        with urlopen(Request(self.server.origin+path,data=data,headers=headers),timeout=5) as r:return r.status,r.read()
    except HTTPError as e:return e.code,e.read()
 def test_ui_html(self):
    status,body=self.call('/');self.assertEqual(status,200)
    self.assertTrue(b'localfirst-token' in body and b'id="composer"' in body)
    self.assertTrue(b'__SESSION_TOKEN__' not in body and b'__DISPLAY_BRAND__' not in body)
    # Branding is configured locally; do not assume the default or print the session token.
    import re,html
    page=body.decode();title=re.search(r'<title>([^<]+)</title>',page);brand=re.search(r'class="nav-label sidebar-brand">([^<]+)</span>',page)
    self.assertTrue(bool(title and brand and html.unescape(title[1])==html.unescape(brand[1])))
 def test_hover_rebrand_ignores_legacy_art_and_serves_exact_new_logo(self):
    import localfirst_server
    with tempfile.TemporaryDirectory() as tmp:
        ui=Path(tmp);(ui/'private').mkdir()
        (ui/'index.html').write_bytes((localfirst_server.APP_DIR/'index.html').read_bytes())
        logo=(localfirst_server.APP_DIR/'hover-logo.png').read_bytes()
        self.assertEqual(hashlib.sha256(logo).hexdigest(),'6207a3dc55e3a5486c99b6d582283c5cb590945048cadb55390ff239b4e951b7')
        (ui/'hover-logo.png').write_bytes(logo)
        (ui/'private'/'brand-name.txt').write_text('Black Hole',encoding='utf-8')
        (ui/'private'/'brand.png').write_bytes(b'old branding fixture')
        with patch('localfirst_server.APP_DIR',ui):
            code,page=self.call('/');self.assertEqual(code,200)
            self.assertTrue(b'<title>Hover</title>' in page and b'Black Hole' not in page and b'custom-brand' not in page)
            self.assertTrue(b'/hover-logo.png' in page)
            for route in ('/hover-logo.png','/brand.png'):
                code,body=self.call(route);self.assertEqual(code,200)
                self.assertEqual(hashlib.sha256(body).hexdigest(),hashlib.sha256(logo).hexdigest())
            self.assertEqual(self.call('/private/brand.png')[0],404)
 def test_reference_ui_unique_controls(self):
    from html.parser import HTMLParser
    class Ids(HTMLParser):
        def __init__(self):super().__init__();self.ids=[];self.profile_row=False
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if 'id' in a:self.ids.append(a['id'])
    status,b=self.call('/');self.assertEqual(status,200);page=b.decode()
    self.assertNotIn('__DISPLAY_PROFILE__',page)
    self.assertNotIn('__DISPLAY_BRAND__',page)
    ids=Ids();ids.feed(page)
    self.assertEqual(len(ids.ids),len(set(ids.ids)))
    for name in ('profileButton','showLive','toggleTools','toolsMenu','remoteConsent','mode','listen','send','stopAll'):
        self.assertIn(name,ids.ids)
    self.assertIn('class="profile-row"',page)
    self.assertIn('id="cloudWarning" class="warning" hidden',page)
 def test_explicit_local_launch_cli_requires_two_flags_and_local_name(self):
    from localfirst_server import main
    with patch("sys.argv",["server","--local-model","text:1b"]):
        with self.assertRaises(SystemExit):main()
    with patch("sys.argv",["server","--confirm-ollama-offline"]):
        with self.assertRaises(SystemExit):main()
    with patch("sys.argv",["server","--local-model","foo-cloud","--confirm-ollama-offline"]):
        with self.assertRaises(SystemExit):main()
 def test_isolated_port_requires_exact_confirmation(self):
    from localfirst_server import main
    with patch("sys.argv",["server","--local-model-port","11435"]):
        with self.assertRaises(SystemExit):main()
    with patch("sys.argv",["server","--local-model-port","11436","--local-model","qwen3.5:4b","--confirm-ollama-offline"]):
        with self.assertRaises(SystemExit):main()
 def test_calc(self):
    status,body=self.call('/api/chat',{'project':'demo','prompt':'/calc 7*8'})
    self.assertEqual(json.loads(body)['text'],'56')
 def test_host(self):self.assertEqual(self.call('/',host='evil.invalid')[0],403)
 def test_missing_token(self):self.assertEqual(self.call('/api/status',token=False)[0],403)
 def test_cross_origin_post(self):
    self.assertEqual(self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'},origin=False)[0],403)
 def test_rejected_large_preference_body_is_not_processed(self):
    before=self.app.status()['agents']
    body={'preferences':['seyvi'],'profiles':{},'ignored':'x'*50000}
    for token,origin in ((False,True),(True,False)):
        code,raw=self.call('/api/agent-preferences',body,token=token,origin=origin)
        self.assertEqual(code,403);self.assertFalse(json.loads(raw)['ok'])
    self.assertEqual(self.app.status()['agents'],before)
 def test_rejection_does_not_wait_for_missing_body(self):
    import socket
    with socket.create_connection(('127.0.0.1',self.server.server_port),timeout=2) as sock:
        sock.sendall(f'POST /api/agent-preferences HTTP/1.0\r\nHost: {self.server.host}\r\nContent-Length: 1000\r\nContent-Type: application/json\r\n\r\n'.encode())
        with sock.makefile('rb') as f:
            self.assertIn(b'403',f.readline())
            headers={}
            while True:
                line=f.readline()
                if line==b'\r\n':break
                k,v=line.decode().split(':',1);headers[k.lower()]=v.strip()
            self.assertFalse(json.loads(f.read(int(headers['content-length'])))['ok'])
            self.assertEqual(f.read(1),b'')
 def test_ambiguous_request_framing_fails_closed(self):
    import socket
    with socket.create_connection(('127.0.0.1',self.server.server_port),timeout=2) as sock:
        request=f'POST /api/stop HTTP/1.0\r\nHost: {self.server.host}\r\nOrigin: {self.server.origin}\r\nX-LocalFirst-Token: {self.server.token}\r\nContent-Type: application/json\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n'
        sock.sendall(request.encode()+b'{}')
        self.assertIn(b'400',sock.makefile('rb').readline())
    self.assertFalse(self.app.approvals.stopped)
 def test_no_arbitrary_file(self):self.assertEqual(self.call('/LICENSE')[0],404)
 def test_api_workflow(self):
    _,b=self.call('/api/chat',{'project':'demo','prompt':'/note API-Test | synthetic content'});p=json.loads(b)['proposal']
    _,b=self.call('/api/approval',{'project':'demo','id':p['id'],'digest':p['digest'],'approve':True});self.assertTrue(json.loads(b)['ok'])
    _,b=self.call('/api/approval',{'project':'demo','id':p['id'],'digest':p['digest'],'approve':True});self.assertFalse(json.loads(b)['ok'])
 def test_api_note_postcondition(self):
    _,b=self.call('/api/chat',{'project':'demo','prompt':'/note Verified-API | sample'})
    p=json.loads(b)['proposal']
    request={'project':'demo','id':p['id'],'digest':p['digest'],'approve':True}
    code,b=self.call('/api/approval',request,token=False);self.assertEqual(code,403)
    code,b=self.call('/api/approval',request);r=json.loads(b)
    self.assertEqual(code,200);self.assertTrue(r['ok'])
    expected=b'sample\n';self.assertEqual(r['postcondition'],{'status':'verified','path':'notes/Verified-API.md','bytes':len(expected),'sha256':hashlib.sha256(expected).hexdigest()})
    self.assertEqual((Path(self.tmp.name)/'demo'/'notes'/'Verified-API.md').read_bytes(),expected)
 def test_api_note_uncertain(self):
    _,b=self.call('/api/chat',{'project':'demo','prompt':'/note Uncertain-API | sample'})
    p=json.loads(b)['proposal']
    request={'project':'demo','id':p['id'],'digest':p['digest'],'approve':True}
    with patch('localfirst_core.verify_new_note',side_effect=OSError("simulated readback failure")):
        code,b=self.call('/api/approval',request)
    r=json.loads(b);self.assertEqual(code,200);self.assertFalse(r['ok']);self.assertNotIn('postcondition',r)
    self.assertEqual((Path(self.tmp.name)/'demo'/'notes'/'Uncertain-API.md').read_bytes(),b'sample\n')
    _,b=self.call('/api/approval',request);self.assertFalse(json.loads(b)['ok'])
 def test_stop_resume(self):
    self.call('/api/stop',{});_,b=self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'});self.assertFalse(json.loads(b)['ok'])
    self.call('/api/resume',{});_,b=self.call('/api/chat',{'project':'demo','prompt':'/calc 2+2'});self.assertTrue(json.loads(b)['ok'])
 def test_voice_endpoint_auth_and_consent(self):
    code,_=self.call('/api/transcribe',{'wav':'fake','lang':'ta-IN','allow_local':True},token=False);self.assertEqual(code,403)
    code,_=self.call('/api/transcribe',{'wav':'fake','lang':'ta-IN','allow_local':True},origin=False);self.assertEqual(code,403)
    code,b=self.call('/api/transcribe',{'wav':'fake','lang':'ta-IN','allow_local':False});self.assertEqual(code,200);self.assertFalse(json.loads(b)['ok'])
 def test_private_paths_remain_unavailable(self):
    self.assertEqual(self.call('/private/brand-name.txt')[0],404)
    self.assertEqual(self.call('/private/brand.png')[0],404)
    self.assertEqual(self.call('/mic-worklet.js')[0],200)
if __name__=="__main__":unittest.main()

