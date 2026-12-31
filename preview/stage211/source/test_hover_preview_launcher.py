"""Actual CLI/process/loopback readiness and isolated preview lifecycle tests.
No real browser launch, provider/account access, capture, mic, native input or installs.
"""
import http.client,io,json,os,queue,re,signal,socket,subprocess,sys,threading,time,unittest,hashlib
from pathlib import Path
from unittest.mock import Mock,patch
from hover_preview_launcher import PreviewSession,PreviewServer,PreviewHandler,run_preview,_windows_console_poll

SOURCE=Path(__file__).resolve().parent
READY=re.compile(r'^READY http://127\.0\.0\.1:(\d+)/$')
TOKEN=re.compile(r'<meta name="localfirst-token" content="([A-Za-z0-9_-]+)"')

def get(port,path='/',token=None,body=None):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
    headers={'Host':f'127.0.0.1:{port}'}
    if token:headers['X-LocalFirst-Token']=token
    if body is not None:headers.update({'Origin':f'http://127.0.0.1:{port}','Content-Type':'application/json'})
    try:
        conn.request('POST' if body is not None else 'GET',path,body=json.dumps(body) if body is not None else None,headers=headers)
        response=conn.getresponse();return response.status,response.getheader('Permissions-Policy'),response.read().decode('utf-8')
    finally:conn.close()

class OwnedLaunch:
    def __init__(self,*args):
        # Explicitly invented ambient values test isolation, never real credentials.
        env={k:v for k,v in os.environ.items() if not k.startswith('LOCALFIRST_')}
        env.update(LOCALFIRST_OLLAMA_MODEL='synthetic:1b',LOCALFIRST_OLLAMA_OFFLINE='1',LOCALFIRST_VISION_MODEL='synthetic-vision:1b',LOCALFIRST_GATEWAY_KEY='synthetic-only',LOCALFIRST_WHISPER_EXE='/synthetic/no-exe',LOCALFIRST_WHISPER_MODEL='/synthetic/no-model')
        self.p=subprocess.Popen([sys.executable,'-I','-B',str(SOURCE/'hover_preview_launcher.py'),*args],cwd=SOURCE,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
        self.lines=[];self.q=queue.Queue();self.reader=threading.Thread(target=self._read,daemon=True);self.reader.start()
    def _read(self):
        for line in self.p.stdout:self.lines.append(line.rstrip());self.q.put(line.rstrip())
        self.q.put(None)
    def ready(self):
        end=time.monotonic()+12
        while time.monotonic()<end:
            value=self.q.get(timeout=max(.1,end-time.monotonic()))
            if value is None:raise AssertionError('Preview exited before readiness: '+str(self.lines))
            m=READY.fullmatch(value)
            if m:return int(m[1])
        raise AssertionError('Readiness timeout')
    def wait(self,timeout=10):
        rc=self.p.wait(timeout=timeout);self.reader.join(2);return rc,'\n'.join(self.lines)
    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:self.p.wait(3)
            except subprocess.TimeoutExpired:self.p.kill();self.p.wait(3)
        self.reader.join(2);self.p.stdin.close();self.p.stdout.close()

class PreviewTests(unittest.TestCase):
    def assertClosed(self,port):
        with self.assertRaises(OSError):socket.create_connection(('127.0.0.1',port),timeout=.5)
    def launch(self,*args):
        owned=OwnedLaunch(*args);self.addCleanup(owned.close);return owned
    def test_actual_cli_ready_manual_reopen_offline_and_enter_cleanup(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        status,permission,root=get(port);self.assertEqual(status,200);self.assertIn('isolatedPreviewNotice',root);self.assertIn('Preview only',root);self.assertIn('microphone=()',permission);self.assertIn('display-capture=(self)',permission)
        token=TOKEN.search(root)[1];self.assertNotIn(token,'\n'.join(p.lines))
        self.assertEqual(get(port)[0],200) # a new browser tab/connection can reopen same URL
        self.assertEqual(get(port,'/api/status')[0],403)
        s=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(s['projects'],['preview']);self.assertFalse(s['models']['local_configured']);self.assertFalse(s['models']['vision_configured']);self.assertFalse(s['models']['gateway_configured']);self.assertFalse(s['speech']['configured']);self.assertFalse(s['ocr_available'])
        r=json.loads(get(port,'/api/provider-connections',token)[2]);self.assertFalse(r['authorization_enabled']);self.assertIsNone(r['active']);self.assertEqual(r['provider_requests'],0)
        calc=json.loads(get(port,'/api/chat',token,{'project':'preview','prompt':'/calc 2+2','mode':'offline','allow_remote':False})[2]);self.assertTrue(calc['ok']);self.assertEqual(calc['text'],'4')
        for endpoint in ('/api/gateway-check','/api/github-account-preview','/api/native-composer-launch','/api/native-calculator-preview','/api/siwc-account-ui','/api/siwc-enrollment-status','/api/plugin-preferences','/api/transcribe'):
            self.assertEqual(get(port,endpoint,token,{})[0],403,endpoint)
        no_gateway=json.loads(get(port,'/api/chat',token,{'project':'preview','prompt':'synthetic question','mode':'gateway','allow_remote':True})[2]);self.assertFalse(no_gateway['ok']);self.assertNotIn('proposal',no_gateway)
        for prompt in ('/github owner/repo','/source https://example.invalid','/open calculator'):
            result=json.loads(get(port,'/api/chat',token,{'project':'preview','prompt':prompt,'mode':'offline','allow_remote':False})[2]);self.assertFalse(result['ok']);self.assertNotIn('proposal',result)
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertIn('Preview stop requested.',log);self.assertIn('Owned preview server stopped',log);self.assertClosed(port)
    def test_actual_cli_preloaded_engineering_presets_and_owned_cleanup(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        status,permission,html=get(port);self.assertEqual(status,200);self.assertIn('isolatedEngineeringHint',html)
        self.assertIn('Generated samples and published APF simulation records only',html);self.assertIn('Compare before/after current THD',html)
        token=TOKEN.search(html)[1];self.assertNotIn(token,'\n'.join(p.lines))
        cases=[('/csv-summary {"file":"samples.csv","column":"voltage"}','local CSV sample summary',['Sample RMS (includes DC): 24','Mean: 0','Peak-to-peak: 48']),
               ('/csv-thd {"file":"harmonics.csv","orders":[5,7]}','local limited-order current THD',['Limited-order current THD: 50 %']),
               ('/csv-thd {"before_file":"before.csv","after_file":"after.csv","orders":[5,7]}','local limited-order current THD',['Before · Limited-order current THD: 50 %','After · Limited-order current THD: 10 %','Before minus after: 40 percentage points.','Relative reduction versus before: 80 %.'])]
        proof=[]
        for prompt,route,expected in cases:
            body={'project':'preview','prompt':prompt,'mode':'offline','allow_remote':False}
            code,_,data=get(port,'/api/chat-stream',token,body)
            self.assertEqual(code,200);events=[json.loads(x) for x in data.splitlines()]
            self.assertEqual(len(events),1);result=events[0]['result'];self.assertTrue(result['ok'],result);self.assertEqual(result['route'],route)
            for phrase in expected:self.assertIn(phrase,result['text'])
            proof.append({'authenticated_http':code,'route':route,'verified_expected_generated_output':expected,'latency_ms':result.get('latency_ms')})
        model=json.loads(get(port,'/api/status',token)[2])['models']
        self.assertFalse(model['local_configured']);self.assertFalse(model['gateway_configured']);self.assertFalse(model['vision_configured'])
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertIn('Owned preview server stopped',log);self.assertClosed(port)
        print(json.dumps({'actual_cli_subprocess_ready':True,'tested_generated_fixtures':True,'results':proof,'owner_stop_cleanup':True,'model_routes_configured':False,'native_browser_opened':False}))
    def test_actual_quickstart_html_idle_then_explicit_send(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        code,_,html=get(port);self.assertEqual(code,200);token=TOKEN.search(html)[1]
        for name in ('previewExampleCSV','previewExampleTHD','previewExampleCompare','previewExampleWaveform','previewExampleWaveHarmonics50','previewExampleWaveHarmonics60','previewExampleAPF'):
            self.assertEqual(html.count('id="'+name+'"'),1)
            self.assertIn('<button type="button" id="'+name+'"',html)
        s=json.loads(get(port,'/api/status',token)[2])
        self.assertEqual(s['audit'],[]);self.assertEqual(s['tasks'],[])
        r=json.loads(get(port,'/api/provider-connections',token)[2]);self.assertFalse(r['authorization_enabled']);self.assertEqual(r['provider_requests'],0)
        # Actual user-facing shortcut command is fixed in the UI source.
        code,_,js=get(port,'/app.js');self.assertEqual(code,200)
        command='/csv-thd {"before_file":"before.csv","after_file":"after.csv","orders":[5,7]}'
        self.assertIn("previewExampleCompare:'"+command+"'",js)
        self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
        # A separate explicitly simulated Send, never a startup side effect.
        code,_,body=get(port,'/api/chat-stream',token,{'project':'preview','prompt':command,'mode':'offline','allow_remote':False})
        self.assertEqual(code,200);events=[json.loads(line) for line in body.splitlines()]
        self.assertEqual(len(events),1);result=events[0]['result'];self.assertTrue(result['ok'],result)
        self.assertIn('Before minus after: 40 percentage points.',result['text'])
        after=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(len(after['tasks']),1)
        self.assertFalse(after['models']['local_configured']);self.assertFalse(after['models']['gateway_configured'])
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertClosed(port)
        print(json.dumps({'actual_cli_ready':True,'seven_preview_buttons_served':True,'startup_tasks':0,'before_explicit_send_tasks':0,'explicit_send_http':200,'after_explicit_send_tasks':1,'actual_generated_result':'40 percentage points','latency_ms':result.get('latency_ms'),'model_routes_configured':False,'owned_cleanup':True,'real_browser_click':False}))
    def test_actual_waveform_quickstart_zero_tasks_then_one_send(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        code,_,html=get(port);self.assertEqual(code,200);token=TOKEN.search(html)[1]
        self.assertEqual(html.count('id="previewExampleWaveform"'),1)
        self.assertIn("Prepare waveform RMS, power &amp; PF",html)
        digest="4006567126454a86c3daf230b952f2f43d936b876ea83c029cecd919047fa3df"
        command='/csv-wavepower {"file":"waveform.csv","expected_sha256":"'+digest+'"}'
        s=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(s['tasks'],[]);self.assertEqual(s['audit'],[])
        code,_,js=get(port,'/app.js');self.assertEqual(code,200);self.assertIn("previewExampleWaveform:'"+command+"'",js)
        self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
        code,_,body=get(port,'/api/chat-stream',token,{'project':'preview','prompt':command,'mode':'offline','allow_remote':False})
        self.assertEqual(code,200);events=[json.loads(line) for line in body.splitlines()];self.assertEqual(len(events),1)
        result=events[0]['result'];self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local synchronized waveform power')
        numbers=[]
        for label,expected in zip(('Sample voltage RMS','Sample current RMS','Mean instantaneous active power','Sample apparent power','Signed true sample PF = P/S'),(120,5,360,600,.6)):
            val=float(re.search(re.escape(label)+r': (?:approximately )?([+-]?[0-9.]+(?:[Ee][+-]?[0-9]+)?)(?: [VAW]|\.$)',result['text'],re.M).group(1).rstrip('.'))
            self.assertAlmostEqual(val,expected,places=10);numbers.append(val)
        self.assertIn('Raw file SHA-256: '+digest,result['text'])
        after=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(len(after['tasks']),1)
        self.assertFalse(after['models']['local_configured']);self.assertFalse(after['models']['gateway_configured'])
        r=json.loads(get(port,'/api/provider-connections',token)[2]);self.assertEqual(r['provider_requests'],0);self.assertFalse(r['authorization_enabled'])
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertClosed(port)
        print(json.dumps({'actual_owned_subprocess_ready':True,'waveform_button_served':True,'startup_tasks':0,'before_explicit_send_tasks':0,'after_explicit_send_tasks':1,'authenticated_http':200,'waveform_numbers':numbers,'raw_sha256':digest,'latency_ms':result.get('latency_ms'),'provider_requests':0,'native_browser_opened':False,'owned_cleanup':True}))
    def test_actual_waveform_harmonics_quickstart_zero_tasks_then_one_send(self):
        for f,n,name,digest,size in [(50, 200, 'waveform-harmonics-50.csv', '61fc8297a65ef5ea8f49083bcaff589879ff25c4869c3eb989276d7fc6fa2f14', 8801), (60, 500, 'waveform-harmonics-60.csv', 'aed1fd03d947775b957dc5d5385eeb64848783a1704c963ed5225b45c7d8a9cc', 21988)]:
            with self.subTest(frequency=f):
                p=self.launch('--duration-seconds','30');port=p.ready()
                code,_,html=get(port);self.assertEqual(code,200);token=TOKEN.search(html)[1]
                button='previewExampleWaveHarmonics'+str(f)
                self.assertEqual(html.count('id="'+button+'"'),1)
                self.assertIn('Prepare '+str(f)+' Hz waveform harmonic RMS &amp; THD',html)
                command='/csv-waveharmonics '+json.dumps(dict(file=name,fundamental_hz=f,orders=[5,7],expected_sha256=digest),separators=(',',':'))
                status=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(status['tasks'],[]);self.assertEqual(status['audit'],[])
                code,_,js=get(port,'/app.js');self.assertEqual(code,200);self.assertIn(button+":"+repr(command),js)
                self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
                code,_,body=get(port,'/api/chat-stream',token,dict(project='preview',prompt=command,mode='offline',allow_remote=False))
                self.assertEqual(code,200);events=[json.loads(line) for line in body.splitlines()];self.assertEqual(len(events),1)
                result=events[0]['result'];self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local waveform harmonic projection')
                for line in ('Voltage order 1 RMS: 120 V','Voltage order 5 RMS: 12 V','Voltage order 7 RMS: 16 V','Voltage limited-order THD: 16.6666666667 %','Current order 1 RMS: 10 A','Current order 5 RMS: 3 A','Current order 7 RMS: 4 A','Current limited-order THD: 50 %','Raw file SHA-256: '+digest):
                    self.assertIn(line,result['text'])
                status=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(len(status['tasks']),1)
                self.assertFalse(status['models']['local_configured']);self.assertFalse(status['models']['gateway_configured'])
                r=json.loads(get(port,'/api/provider-connections',token)[2]);self.assertEqual(r['provider_requests'],0)
                p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertClosed(port)
                print(json.dumps({'actual_owned_subprocess_ready':True,'frequency_hz':f,'sample_rows':n,'fixture_bytes':size,'expected_sha256':digest,'startup_tasks':0,'pre_send_tasks':0,'explicit_send_tasks':1,'http_status':code,'voltage_thd_pct':16.6666666667,'current_thd_pct':50,'provider_requests':0,'latency_ms':result['latency_ms'],'real_browser_click':False,'owned_cleanup':True}))
    def test_actual_voltage_events_preview_explicit_send(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        code,_,html=get(port);self.assertEqual(code,200);token=TOKEN.search(html)[1]
        self.assertEqual(html.count('id="previewExampleVoltageEvents"'),1)
        command='/csv-waveevents {"file":"events.csv","fundamental_hz":50,"periods_per_window":1,"nominal_voltage_v":100,"lower_ratio":0.9,"upper_ratio":1.1,"expected_sha256":"2dc5e6d9ae5670ebe61a970624ffa762be3c2eb96ccc9ca4cbb27295f4933259"}'
        self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
        code,_,js=get(port,'/app.js');self.assertEqual(code,200);self.assertIn("previewExampleVoltageEvents:"+repr(command),js)
        self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
        code,_,body=get(port,'/api/chat-stream',token,dict(project='preview',prompt=command,mode='offline',allow_remote=False))
        self.assertEqual(code,200);result=[json.loads(line) for line in body.splitlines()][-1]['result']
        self.assertTrue(result['ok'],result);self.assertIn('Sag windows: 3; swell windows: 2; in-band windows: 4',result['text'])
        self.assertEqual(len(json.loads(get(port,'/api/status',token)[2])['tasks']),1)
        self.assertEqual(json.loads(get(port,'/api/provider-connections',token)[2])['provider_requests'],0)
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertClosed(port)
        print(json.dumps(dict(authenticated_owned_preview=True,pre_send_tasks=0,explicit_send_tasks=1,provider_requests=0,http=200,latency_ms=result['latency_ms'],result=result['text'],owned_cleanup=True)))

    def test_actual_apf_quickstart_idle_then_explicit_send(self):
        p=self.launch('--duration-seconds','30');port=p.ready()
        code,_,html=get(port);self.assertEqual(code,200);token=TOKEN.search(html)[1]
        self.assertEqual(html.count('id="previewExampleAPF"'),1)
        self.assertIn("Prepare published APF simulation comparison",html)
        digest='ef5a7bf071c23e7b4934ffd75d2ebe99b934c95a3ac30e836a7131901471676d'
        command='/csv-apfcompare '+json.dumps(dict(file='apf-prospective-public.csv',expected_sha256=digest),separators=(',',':'))
        status=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(status['tasks'],[]);self.assertEqual(status['audit'],[])
        code,_,js=get(port,'/app.js');self.assertEqual(code,200);self.assertIn("previewExampleAPF:"+repr(command),js)
        self.assertEqual(json.loads(get(port,'/api/status',token)[2])['tasks'],[])
        code,_,body=get(port,'/api/chat-stream',token,dict(project='preview',prompt=command,mode='offline',allow_remote=False))
        self.assertEqual(code,200);result=[json.loads(line) for line in body.splitlines()][-1]['result']
        self.assertTrue(result['ok'],result);self.assertEqual(result['route'],'local paired APF simulation comparison')
        for line in ("Matched scenarios: 8; successful records: 24","RL THD lower than high-Kp PI: 5/8; DC deviation lower: 5/8; both lower: 3/8; neither lower: 1/8",digest):
            self.assertIn(line,result['text'])
        status=json.loads(get(port,'/api/status',token)[2]);self.assertEqual(len(status['tasks']),1)
        self.assertFalse(status['models']['local_configured']);self.assertFalse(status['models']['gateway_configured'])
        self.assertEqual(json.loads(get(port,'/api/provider-connections',token)[2])['provider_requests'],0)
        p.p.stdin.write('\n');p.p.stdin.flush();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertClosed(port)
        print(json.dumps({'actual_owned_subprocess_ready':True,'apf_button_served':True,'pre_send_tasks':0,'explicit_send_tasks':1,'provider_requests':0,'http':200,'latency_ms':result['latency_ms'],'source_sha256':digest,'real_browser_click':False,'owned_cleanup':True}))

    def test_apf_preview_exact_public_fixture_and_pinned_mutation_refusal(self):
        session=PreviewSession(seconds=30);self.addCleanup(session.close);session.start();port=session.server.server_port;token=session.server.token
        name='apf-prospective-public.csv';path=session.fixture_project/name;raw=path.read_bytes()
        digest='ef5a7bf071c23e7b4934ffd75d2ebe99b934c95a3ac30e836a7131901471676d'
        self.assertEqual(len(raw),4973);self.assertEqual(hashlib.sha256(raw).hexdigest(),digest)
        cmd='/csv-apfcompare '+json.dumps(dict(file=name,expected_sha256=digest))
        def chat(project='preview',mode='offline',remote=False):
            code,_,body=get(port,'/api/chat',token,dict(project=project,prompt=cmd,mode=mode,allow_remote=remote));self.assertEqual(code,200);return json.loads(body)
        self.assertFalse(chat(project='other')['ok']);self.assertFalse(chat(mode='gateway',remote=True)['ok']);self.assertFalse(chat(mode='local')['ok'])
        path.write_bytes(raw+b'\r\n');self.assertFalse(chat()['ok']);path.write_bytes(raw)
        get(port,'/api/stop',token,{});self.assertFalse(chat()['ok']);get(port,'/api/resume',token,{});self.assertTrue(chat()['ok'])
        self.assertEqual(path.read_bytes(),raw);self.assertTrue(session.close());self.assertClosed(port)

    def test_waveform_harmonics_preview_pinned_source_mutation_and_stop(self):
        session=PreviewSession(seconds=30);self.addCleanup(session.close);session.start();port=session.server.server_port;token=session.server.token
        for f,n,name,digest,size in [(50, 200, 'waveform-harmonics-50.csv', '61fc8297a65ef5ea8f49083bcaff589879ff25c4869c3eb989276d7fc6fa2f14', 8801), (60, 500, 'waveform-harmonics-60.csv', 'aed1fd03d947775b957dc5d5385eeb64848783a1704c963ed5225b45c7d8a9cc', 21988)]:
            path=session.fixture_project/name;raw=path.read_bytes()
            self.assertEqual(len(raw),size);self.assertEqual(hashlib.sha256(raw).hexdigest(),digest)
            cmd='/csv-waveharmonics '+json.dumps(dict(file=name,fundamental_hz=f,orders=[5,7],expected_sha256=digest),separators=(',',':'))
            def chat(project='preview',mode='offline',remote=False):
                code,_,body=get(port,'/api/chat',token,dict(project=project,prompt=cmd,mode=mode,allow_remote=remote));self.assertEqual(code,200);return json.loads(body)
            self.assertFalse(chat(project='other')['ok']);self.assertFalse(chat(mode='gateway',remote=True)['ok']);self.assertFalse(chat(mode='local')['ok']);self.assertFalse(chat(remote=True)['ok'])
            path.write_bytes(raw.replace(b'0.100000,',b'0.100001,',1));r=chat();self.assertFalse(r['ok']);self.assertIn('expected source SHA-256',r['text'])
            path.write_bytes(raw);get(port,'/api/stop',token,{});self.assertFalse(chat()['ok']);get(port,'/api/resume',token,{});self.assertTrue(chat()['ok']);self.assertEqual(path.read_bytes(),raw)
        self.assertTrue(session.close());self.assertClosed(port)
    def test_waveform_preview_exact_bytes_and_post_ready_mutation_refusal(self):
        session=PreviewSession(seconds=30);self.addCleanup(session.close);session.start();port=session.server.server_port;token=session.server.token
        path=session.fixture_project/'waveform.csv';raw=path.read_bytes();digest='4006567126454a86c3daf230b952f2f43d936b876ea83c029cecd919047fa3df'
        self.assertEqual(hashlib.sha256(raw).hexdigest(),digest);self.assertEqual(len(raw),2520)
        cmd='/csv-wavepower {"file":"waveform.csv","expected_sha256":"'+digest+'"}'
        def chat(project='preview',mode='offline',remote=False):
            code,_,body=get(port,'/api/chat',token,{'project':project,'prompt':cmd,'mode':mode,'allow_remote':remote});self.assertEqual(code,200);return json.loads(body)
        self.assertFalse(chat(project='other')['ok']);self.assertFalse(chat(mode='gateway',remote=True)['ok']);self.assertFalse(chat(remote=True)['ok'])
        path.write_bytes(b'time_s,voltage_v,current_a\n0,24,2\n1,-24,-2\n')
        r=chat();self.assertFalse(r['ok']);self.assertIn('expected source SHA-256',r['text'])
        path.write_bytes(raw);get(port,'/api/stop',token,{});self.assertFalse(chat()['ok'])
        get(port,'/api/resume',token,{});self.assertTrue(chat()['ok']);self.assertEqual(path.read_bytes(),raw)
        self.assertTrue(session.close());self.assertClosed(port)
    def test_quickstart_missing_controls_blocks_ready(self):
        class Missing(PreviewHandler):
            def do_GET(self):
                if self.path=='/':
                    page='<meta name="localfirst-token" content="'+self.server.token+'"><p id="isolatedPreviewNotice">test</p>'
                    return self._bytes(200,'text/html',page.encode())
                return super().do_GET()
        class Faulty(PreviewServer):
            def __init__(self,*a):super().__init__(*a);self.RequestHandlerClass=Missing
        made=[]
        def factory(port,seconds):
            session=PreviewSession(port,seconds,server_factory=Faulty);made.append(session);return session
        opener=Mock();out=io.StringIO()
        with patch('hover_preview_launcher.STARTUP_SECONDS',.3):
            code=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener,session_factory=factory)
        self.assertEqual(code,2);self.assertNotIn('READY ',out.getvalue());opener.assert_not_called();self.assertClosed(made[0].server.server_port)
    def test_changed_generated_fixture_refuses_readiness(self):
        made=[]
        def factory(port,seconds):
            session=PreviewSession(port,seconds);made.append(session)
            (session.fixture_project/'before.csv').write_bytes(b'corrupt synthetic file')
            return session
        opener=Mock();out=io.StringIO()
        with patch('hover_preview_launcher.STARTUP_SECONDS',.3):
            code=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener,session_factory=factory)
        self.assertEqual(code,2);self.assertNotIn('READY ',out.getvalue());opener.assert_not_called()
        self.assertClosed(made[0].server.server_port);self.assertFalse(Path(made[0].temp.name).exists())
    def test_actual_expiry_without_browser_or_input(self):
        p=self.launch('--duration-seconds','1');port=p.ready();rc,log=p.wait();self.assertEqual(rc,0,log);self.assertIn('Preview expired.',log);self.assertClosed(port)
    def test_occupied_fixed_port_refuses_without_disturbing_listener(self):
        with socket.socket() as existing:
            existing.bind(('127.0.0.1',0));existing.listen();port=existing.getsockname()[1]
            p=self.launch('--duration-seconds','1','--port',str(port));rc,log=p.wait();self.assertEqual(rc,2,log);self.assertNotIn('READY ',log);self.assertIn('No browser launch',log)
            with socket.create_connection(('127.0.0.1',port),timeout=1):conn,_=existing.accept();conn.close()
    @unittest.skipIf(os.name=='nt','POSIX SIGTERM process signal; Windows Enter path tested separately by same CLI')
    def test_actual_termination_signal_graceful(self):
        p=self.launch('--duration-seconds','30');port=p.ready();p.p.send_signal(signal.SIGTERM);rc,log=p.wait();self.assertEqual(rc,0,log);self.assertIn('Preview stop requested.',log);self.assertClosed(port)
    def test_early_owned_service_exit_never_requests_browser(self):
        class Early(PreviewServer):
            def serve_forever(self,*a,**k):return
        made=[]
        def factory(port,seconds):
            session=PreviewSession(port,seconds,server_factory=Early);made.append(session);return session
        opener=Mock();out=io.StringIO();rc=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener,session_factory=factory)
        self.assertEqual(rc,2);opener.assert_not_called();self.assertNotIn('READY ',out.getvalue());self.assertClosed(made[0].server.server_port);self.assertFalse(Path(made[0].temp.name).exists())
    def test_wrong_owned_http_page_identity_does_not_open_browser(self):
        class Wrong(PreviewHandler):
            def do_GET(self):
                if self.path=='/':return self._bytes(200,'text/html',b'<html>wrong page</html>')
                return super().do_GET()
        class Faulty(PreviewServer):
            def __init__(self,*a):super().__init__(*a);self.RequestHandlerClass=Wrong
        made=[]
        def factory(port,seconds):
            session=PreviewSession(port,seconds,server_factory=Faulty);made.append(session);return session
        opener=Mock();out=io.StringIO()
        with patch('hover_preview_launcher.STARTUP_SECONDS',.3):rc=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener,session_factory=factory)
        self.assertEqual(rc,2);opener.assert_not_called();self.assertNotIn('READY ',out.getvalue());self.assertClosed(made[0].server.server_port)
    def test_browser_failure_or_closed_tab_does_not_end_preview(self):
        urls=[];out=io.StringIO()
        def opener(url):urls.append(url);port=int(url.split(':')[-1].rstrip('/'));self.assertEqual(get(port)[0],200);return False
        before=time.monotonic();rc=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener)
        self.assertEqual(rc,0);self.assertGreaterEqual(time.monotonic()-before,.95);self.assertEqual(len(urls),1);self.assertIn('Browser launch not confirmed',out.getvalue());self.assertIn('Preview expired.',out.getvalue());self.assertClosed(int(urls[0].split(':')[-1].rstrip('/')))
    def test_browser_requested_not_claimed_visible(self):
        out=io.StringIO();opener=Mock(return_value=True);rc=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener)
        self.assertEqual(rc,0);opener.assert_called_once();self.assertIn('Browser launch requested; visible browser not verified',out.getvalue());self.assertIn('Preview expired.',out.getvalue())
    def test_owned_service_exit_after_ready_invalidates_url(self):
        made=[];out=io.StringIO()
        def factory(port,seconds):session=PreviewSession(port,seconds);made.append(session);return session
        def opener(_):made[0].server.shutdown();return False
        rc=run_preview(seconds=5,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener,session_factory=factory)
        self.assertEqual(rc,2);self.assertIn('READY ',out.getvalue());self.assertIn('server exited unexpectedly',out.getvalue());self.assertClosed(made[0].server.server_port)
    def test_windows_console_enter_poll_is_nonblocking_and_local_console_only(self):
        tty=Mock();tty.isatty.return_value=True;module=Mock();module.kbhit.side_effect=[False,True,True];module.getwch.side_effect=['x','\r']
        poll=_windows_console_poll(tty,platform='nt',msvcrt_module=module);self.assertFalse(poll());self.assertFalse(poll());self.assertTrue(poll());self.assertEqual(module.getwch.call_count,2)
        tty.isatty.return_value=False;self.assertIsNone(_windows_console_poll(tty,platform='nt',msvcrt_module=module));self.assertIsNone(_windows_console_poll(tty,platform='posix',msvcrt_module=module))
    def test_hanging_browser_handoff_does_not_extend_expiry(self):
        release=threading.Event();entered=threading.Event();out=io.StringIO()
        def opener(_):entered.set();release.wait(8);return True
        before=time.monotonic()
        try:rc=run_preview(seconds=1,open_browser=True,input_stream=io.StringIO(''),output=out,opener=opener)
        finally:release.set()
        self.assertEqual(rc,0);self.assertTrue(entered.is_set());self.assertLess(time.monotonic()-before,7);self.assertIn('Preview expired.',out.getvalue())
if __name__=='__main__':unittest.main()
