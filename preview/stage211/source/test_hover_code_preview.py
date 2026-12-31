"""Exact code preview: all files synthetic, real authenticated HTTP, no write/execute."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch

import hover_code_preview as cp
from localfirst_core import LocalFirst
from localfirst_policy import PolicyError
from localfirst_server import LocalServer
from localfirst_workspace import Workspace
from test_core import FakeModels

def command(data):return '/code-preview '+json.dumps(data,ensure_ascii=False)
def snapcmd(file='main.py',start=1,end=1):
    return '/code-snapshot '+json.dumps({'file':file,'start':start,'end':end})
def draft(result):
    rows=[line for line in result.splitlines() if line.startswith('/code-preview ')]
    assert len(rows)==1,result
    return json.loads(rows[0].split(' ',1)[1])

class CodePreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.demo=self.root/'demo';self.demo.mkdir()
        self.other=self.root/'other';self.other.mkdir()
        self.file=self.demo/'main.py';self.raw=b'a = 1\nb = 2\nprint(a+b)\n'
        self.file.write_bytes(self.raw);(self.other/'main.py').write_bytes(self.raw)
        self.models=FakeModels();self.launches=[]
        self.app=LocalFirst(self.root,self.models,launcher=lambda x:self.launches.append(x))
    def tearDown(self):
        self.assertEqual(self.models.calls,[]);self.assertEqual(self.launches,[])
        self.temp.cleanup()
    def ask(self,prompt,project='demo',mode='offline'):
        return self.app.chat(project,prompt,mode,True)
    def snapshot(self,file='main.py',start=1,end=1,project='demo'):
        r=self.ask(snapcmd(file,start,end),project);self.assertTrue(r['ok'],r)
        self.assertEqual(r['route'],'local code snapshot')
        self.assertNotIn('proposal',r);self.assertIn('no file writes or execution',r['text'])
        return draft(r['text'])
    def replacement(self,replace='a = 3\n'):
        return {**self.snapshot(),'replace':replace}
    def reject(self,data,pattern,project='demo'):
        before=self.file.read_bytes();r=self.ask(command(data),project)
        self.assertFalse(r['ok'],r);self.assertRegex(r['text'],pattern)
        self.assertNotIn('proposal',r);self.assertEqual(self.file.read_bytes(),before)
    def test_exact_preview_and_candidate_digest_no_write(self):
        before=self.file.stat();q=self.replacement()
        self.assertEqual(q['sha256'],hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(q['search'],'a = 1\n')
        for mode in ('offline','local','gateway','auto'):
            r=self.ask(command(q),mode=mode);self.assertTrue(r['ok'],r)
            self.assertEqual(r['route'],'local code edit preview')
            self.assertNotIn('proposal',r);self.assertNotIn('model',r)
            self.assertIn('PREVIEW ONLY',r['text']);self.assertIn('-a = 1\n+a = 3',r['text'])
            self.assertIn(hashlib.sha256(b'a = 3\n'+self.raw.split(b'\n',1)[1]).hexdigest(),r['text'])
            self.assertEqual(r['task']['state'],'done')
        after=self.file.stat()
        self.assertEqual((before.st_ino,before.st_mtime_ns,before.st_size),(after.st_ino,after.st_mtime_ns,after.st_size))
        self.assertEqual(self.file.read_bytes(),self.raw);self.assertEqual(sorted(p.name for p in self.demo.iterdir()),['main.py'])
        row=self.app.code_previews.rows[q['snapshot']]
        self.assertEqual(set(row.__dict__),{'project','rel','digest','chain','created','start','end','model','destination'})
    def test_portable_patch_exact_synthetic_bytes(self):
        cases=[
            ('main.py',b'a = 1\nb = 2\n',1,1,'a = 3\n',b'a = 3\nb = 2\n'),
            ('src.cpp',b'int x=1;\nint y=2;',2,2,'int y=3;',b'int x=1;\nint y=3;'),
            ('src.cpp',b'int x=1;\nint y=2;',2,2,'int y=3;\n',b'int x=1;\nint y=3;\n'),
            ('src.cpp',b'int x=1;\nint y=2;\n',2,2,'',b'int x=1;\n'),
        ]
        for rel,raw,start,end,repl,expected in cases:
            with self.subTest(rel=rel,replacement=repl):
                p=self.demo/rel;p.write_bytes(raw)
                q={**self.snapshot(rel,start,end),'replace':repl}
                r=self.ask(command(q));self.assertTrue(r['ok'],r)
                self.assertIn('historical evidence',r['text'])
                self.assertIn(hashlib.sha256(expected).hexdigest(),r['text'])
                diff=r['text'].split(cp.FENCE+'diff\n',1)[1].split('\n'+cp.FENCE,1)[0]
                self.assertTrue(diff.endswith('\n'))
                self.assertIn('--- original/'+rel,diff)
                self.assertEqual(p.read_bytes(),raw)
                if shutil.which('patch'):
                    with tempfile.TemporaryDirectory() as scratch:
                        target=Path(scratch)/rel;target.write_bytes(raw)
                        process=subprocess.run(['patch','--batch','--fuzz=0','-p1'],cwd=scratch,input=diff.encode('utf-8'),capture_output=True,timeout=5)
                        self.assertEqual(process.returncode,0,process.stdout+process.stderr)
                        self.assertEqual(target.read_bytes(),expected)
                self.assertEqual(p.read_bytes(),raw)

    def test_nonportable_diff_display_only(self):
        for path,raw,repl in [('main.py',b'a=1\r\n','a=2\r\n'),('main.py',cp.BOM+b'a=1\n','a=2\n'),('main.py',b'a=1\n',''),('space name.py',b'a=1\n','a=2\n')]:
            with self.subTest(path=path,raw=raw,repl=repl):
                p=self.demo/path;p.write_bytes(raw)
                response=self.ask(snapcmd(path))
                if not response['ok']:
                    self.assertEqual(path,'space name.py');continue
                r=self.ask(command({**draft(response['text']),'replace':repl}))
                self.assertTrue(r['ok'],r)
                self.assertIn('Display only:',r['text'])
                self.assertNotIn(cp.FENCE+'diff',r['text'])
                self.assertEqual(p.read_bytes(),raw)

    def test_preview_search_must_stay_inside_explicit_range(self):
        q=self.replacement()
        self.reject({**q,'search':'b = 2\n','replace':'b = 3\n'},'explicitly selected snapshot lines')
    def test_no_fuzzy_duplicate_partial_or_noop(self):
        q=self.replacement()
        self.reject({**q,'search':'a=1\n'},'no exact match')
        self.reject({**q,'search':'a = 1'},'complete source lines')
        self.reject({**q,'replace':'a = 1\n'},'identical')
        self.reject({**q,'replace':'a = 3'},'line ending')
        self.reject({**q,'search':''},'non-empty SEARCH')
        self.file.write_bytes(b'a = 1\na = 1\n')
        q=self.replacement();self.reject(q,'multiple exact matches')
    def test_full_line_deletion_and_eof_without_newline(self):
        self.file.write_bytes(b'a = 1\nb = 2')
        q=self.replacement('');r=self.ask(command(q))
        self.assertTrue(r['ok'],r);self.assertIn('-a = 1',r['text'])
        q={**self.snapshot(start=2,end=2),'replace':'b = 9'}
        r=self.ask(command(q));self.assertTrue(r['ok'],r);self.assertIn('No newline at end of file',r['text'])
        self.assertEqual(self.file.read_bytes(),b'a = 1\nb = 2')
    def test_utf8_bom_crlf_exact_preserved(self):
        raw=cp.BOM+'# தமிழ்\r\na = 1\r\n'.encode()
        self.file.write_bytes(raw)
        q={**self.snapshot(start=2,end=2),'replace':'a = 2\r\n'}
        self.assertEqual(q['search'],'a = 1\r\n');r=self.ask(command(q));self.assertTrue(r['ok'],r)
        self.assertIn(hashlib.sha256(cp.BOM+'# தமிழ்\r\na = 2\r\n'.encode()).hexdigest(),r['text'])
        self.reject({**q,'replace':'a = 2\n'},'LF/CRLF')
        self.assertEqual(self.file.read_bytes(),raw)
    def test_stale_bytes_and_same_bytes_replaced_identity(self):
        q=self.replacement();self.file.write_bytes(b'a = 9\nb = 2\nprint(a+b)\n')
        self.reject(q,'Stale code snapshot')
        self.file.write_bytes(self.raw);q=self.replacement()
        new=self.demo/'replacement.py';new.write_bytes(self.raw);os.replace(new,self.file)
        self.reject(q,'Stale code snapshot')
    def test_touch_same_bytes_stale(self):
        q=self.replacement();s=self.file.stat()
        os.utime(self.file,ns=(s.st_atime_ns,s.st_mtime_ns+2_000_000_000))
        self.reject(q,'Stale code snapshot')
    def test_stale_during_preview_second_readback(self):
        q=self.replacement();original=cp._diff
        def change(*args):
            text=original(*args);self.file.write_bytes(b'changed fixture\n');return text
        with patch.object(cp,'_diff',side_effect=change):
            r=self.ask(command(q));self.assertFalse(r['ok'],r);self.assertIn('changed while preparing',r['text'])
        self.assertEqual(self.file.read_bytes(),b'changed fixture\n')
    def test_snapshot_project_file_digest_binding(self):
        q=self.replacement()
        self.reject(q,'another file/project','other')
        self.reject({**q,'file':'../other/main.py'},'another file/project')
        self.reject({**q,'sha256':'0'*64},'another file/project')
        self.reject({**q,'snapshot':'0'*32},'another file/project')
    def test_snapshot_expiry_and_bounded_metadata(self):
        now=[100.0];self.app.code_previews=cp.CodePreviewStore(clock=lambda:now[0])
        first=self.replacement()
        now[0]+=cp.SNAPSHOT_TTL
        self.reject(first,'Snapshot expired')
        for _ in range(cp.MAX_SNAPSHOTS+2):self.snapshot()
        self.assertLessEqual(len(self.app.code_previews.rows),cp.MAX_SNAPSHOTS)
    def test_plugin_stop_and_reenable_revoke_snapshots(self):
        q=self.replacement();self.assertTrue(self.app.plugin_preferences('documents',False,0)['ok'])
        self.reject(q,'Plugin disabled')
        self.assertFalse(self.ask(snapcmd())['ok'])
        self.assertTrue(self.app.plugin_preferences('documents',True,1)['ok'])
        self.reject(q,'Snapshot expired')
        fresh=self.replacement();self.app.stop();self.assertFalse(self.ask(command(fresh))['ok'])
        self.app.resume();self.reject(fresh,'Snapshot expired')
    def test_traversal_and_sensitive_path_or_content_and_binary(self):
        (self.demo/'credentials').mkdir();(self.demo/'credentials'/'safe.py').write_bytes(self.raw)
        (self.demo/'secret.py').write_bytes(self.raw)
        (self.demo/'sensitive.py').write_text('password: abcdefghijklmnop')
        (self.demo/'binary.py').write_bytes(b'\xff\x00')
        (self.demo/'big.py').write_bytes(b'#'+b'x'*(cp.MAX_FILE_BYTES+1))
        (self.demo/'mixed.py').write_bytes(b'a\r\nb\n')
        (self.demo/'unsupported.exe').write_text('synthetic text, not an allowed extension')
        for path in ['../other/main.py','/etc/passwd','C:/main.py','credentials/safe.py','secret.py',
                     'sensitive.py','binary.py','big.py','mixed.py','unsupported.exe','main.py\nfake']:
            with self.subTest(path=path):
                r=self.ask(snapcmd(path));self.assertFalse(r['ok'],r);self.assertNotIn('PREVIEW ONLY',r['text'])
        q=self.replacement();self.reject({**q,'replace':'password: abcdefghijklmnop\n'},'secret|Sensitive|credential')
    def test_symlink_parent_leaf_and_hardlink_denied(self):
        try:
            (self.demo/'alias.py').symlink_to(self.other/'main.py')
            (self.demo/'aliasdir').symlink_to(self.other,target_is_directory=True)
            os.link(self.file,self.demo/'hard.py')
        except OSError:self.skipTest('Link creation unavailable in this test environment')
        for path in ('alias.py','aliasdir/main.py','hard.py','main.py'):
            self.assertFalse(self.ask(snapcmd(path))['ok'],path)
        self.assertEqual(self.file.read_bytes(),self.raw)
    def test_cpp_code_only_types_and_scope(self):
        codes=b'int a = 1;\nint b = 2;\n';
        for ext in cp.C_SOURCE_EXT:
            with self.subTest(ext=ext):
                name='signal'+ext;p=self.demo/name;p.write_bytes(codes)
                q=self.snapshot(name,1,1);self.assertEqual(q['search'],'int a = 1;\n')
                r=self.ask(command({**q,'replace':'int a = 3;\n'}));self.assertTrue(r['ok'],r);self.assertIn('-int a = 1;',r['text']);self.assertEqual(p.read_bytes(),codes)
                self.assertFalse(self.ask('/read '+name)['ok']);self.assertFalse(any(x.get('path')==name for x in self.ask('/find signal').get('citations',[])));self.assertFalse(any(x.get('path')==name for x in self.ask('/ask signal').get('citations',[])))
        p=self.demo/'duplicate.cpp';p.write_text('int a = 1;\nint a = 1;\n');q=self.snapshot(p.name,1,1);self.reject({**q,'replace':'int a = 3;\n'},'multiple exact matches')
        p=self.demo/'stale.cc';p.write_bytes(codes);q=self.snapshot(p.name,1,1);p.write_bytes(codes+b'// changed\n');self.reject({**q,'replace':'int a = 3;\n'},'Stale')
        (self.demo/'credential.hpp').write_bytes(codes);(self.demo/'binary.c').write_bytes(b'\xff\x00');(self.demo/'not-code.cpp.bak').write_bytes(codes);(self.demo/'private').mkdir();(self.demo/'private'/'safe.h').write_bytes(codes)
        for name in ('credential.hpp','binary.c','not-code.cpp.bak','private/safe.h','../other/main.cpp'):
            self.assertFalse(self.ask(snapcmd(name))['ok'],name)
        p=self.demo/'hard-original.c';p.write_bytes(codes)
        try:(self.demo/'alias.cpp').symlink_to(p);os.link(p,self.demo/'hard.hpp')
        except OSError:self.skipTest('Links unavailable')
        for name in ('hard-original.c','alias.cpp','hard.hpp'):self.assertFalse(self.ask(snapcmd(name))['ok'],name)

    def test_schema_and_range_and_size_limits(self):
        for prompt in ['/code-snapshot {"file":"main.py","file":"other.py"}','/code-snapshot {}',
                       '/code-snapshot {"file":"main.py","start":true,"end":2}',
                       '/code-snapshot {"file":"main.py","start":2,"end":45}',
                       '/code-snapshot {"file":"main.py","start":90,"end":100}',
                       '/code-snapshot {"file":"main.py","start":1}']:
            self.assertFalse(self.ask(prompt)['ok'],prompt)
        q=self.replacement();self.reject({**q,'replace':'a'*3001},'3,000 bytes')
        self.reject({**q,'apply':True},'fresh explicit code snapshot')
        self.reject({**q,'replace':'line\n'*121},'fewer lines')
    def test_cancel_callback_and_cache_clear_during_snapshot(self):
        store=cp.CodePreviewStore();ws=Workspace(self.demo)
        with self.assertRaisesRegex(PolicyError,'stopped'):
            store.snapshot(ws,'demo','{"file":"main.py"}',should_continue=lambda:False)
        orig=cp._read_file
        def revoke(*args,**kwargs):
            result=orig(*args,**kwargs);store.clear();return result
        with patch.object(cp,'_read_file',side_effect=revoke):
            with self.assertRaisesRegex(PolicyError,'permission changed'):
                store.snapshot(ws,'demo','{"file":"main.py"}')
        self.assertEqual(len(store.rows),0)
    def test_real_authenticated_http_and_stream_no_remote_or_action(self):
        server=LocalServer(0,self.app);th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        def request(path,body=None,token=None,origin=None):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            headers={}
            if body is not None:headers['Content-Type']='application/json'
            if token:headers['X-LocalFirst-Token']=token
            if origin:headers['Origin']=origin
            try:
                conn.request('POST' if body is not None else 'GET',path,
                             body=json.dumps(body).encode() if body is not None else None,headers=headers)
                r=conn.getresponse();return r.status,r.read()
            finally:conn.close()
        def payload(prompt):return {'project':'demo','prompt':prompt,'mode':'gateway','allow_remote':True}
        try:
            status,html=request('/');self.assertEqual(status,200)
            token=re.search(rb'name="localfirst-token" content="([A-Za-z0-9_-]+)"',html)[1].decode()
            self.assertEqual(request('/api/chat',payload(snapcmd()),None,server.origin)[0],403)
            self.assertEqual(request('/api/chat',payload(snapcmd()),token,'https://example.invalid')[0],403)
            self.assertEqual(len(self.app.code_previews.rows),0)
            status,raw=request('/api/chat',payload(snapcmd()),token,server.origin);self.assertEqual(status,200)
            q={**draft(json.loads(raw)['text']),'replace':'a = 7\n'}
            status,raw=request('/api/chat-stream',payload(command(q)),token,server.origin);self.assertEqual(status,200)
            events=[json.loads(line) for line in raw.splitlines()]
            self.assertEqual(len(events),1);self.assertEqual(events[0]['type'],'final')
            result=events[0]['result'];self.assertTrue(result['ok'],result)
            self.assertEqual(result['route'],'local code edit preview')
            self.assertIn('PREVIEW ONLY',result['text']);self.assertNotIn('proposal',result)
            self.assertIn('historical evidence',result['text']);self.assertIn(cp.FENCE+'diff\n',result['text'])
            self.assertIn('\n\n'+cp.FENCE,result['text'])
            self.assertEqual(self.file.read_bytes(),self.raw)
            self.assertEqual(request('/api/chat',payload('/code-preview {}'),token,server.origin)[0],200)
            self.assertEqual(sorted(p.name for p in self.demo.iterdir()),['main.py'])
        finally:server.shutdown();server.server_close();th.join(2)

class CodeReviewTests(unittest.TestCase):
    def test_authenticated_exact_scoped_review(self):
        from localfirst_models import LoopbackModels
        from test_stream_models import Opener,packet
        from urllib.request import Request,urlopen
        m=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435)
        m._installed=lambda _:None;m.opener=Opener([packet('partial',True,done_reason='length')])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'demo').mkdir();(root/'other').mkdir();source=root/'demo'/'main.py';raw=b'a=1\nb=2\nprint(a+b)\n';source.write_bytes(raw);(root/'other'/'main.py').write_bytes(raw)
            app=LocalFirst(root,models=m)
            with LocalServer(0,app) as server:
                th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
                def request(prompt,mode='offline',project='demo',allow=False,history=None):
                    payload={'project':project,'prompt':prompt,'mode':mode,'allow_remote':allow}
                    if history is not None:payload['history']=history
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Origin':server.origin,'X-LocalFirst-Token':server.token})
                    with urlopen(req,timeout=5) as response:return [json.loads(x) for x in response]
                def snapshot(start=1,end=2):
                    r=request(snapcmd(start=start,end=end))[-1]['result'];self.assertTrue(r['ok'],r)
                    return json.loads(next(x for x in r['text'].splitlines() if x.startswith('/code-review ')).split(' ',1)[1])
                def ask(q,**kw):return request('/code-review '+json.dumps(q,ensure_ascii=False),mode=kw.pop('mode','local'),**kw)
                try:
                    q=snapshot();self.assertEqual(len(m.opener.calls),0);q['question']='தமிழில் explain this.'
                    for kwargs in ({'mode':'gateway','allow':True},{'project':'other'},{'history':[{'role':'user','content':'history'}]}):
                        self.assertFalse(ask(q,**kwargs)[-1]['result']['ok'])
                    self.assertFalse(ask({**q,'destination':'http://127.0.0.1:11434'})[-1]['result']['ok']);self.assertEqual(len(m.opener.calls),0)
                    events=ask(q);result=events[-1]['result'];self.assertTrue(result['incomplete']);self.assertEqual(result['text'],'partial');self.assertEqual(events[0]['text'],'partial');self.assertIn('1–2',result['citations'][0]['lines']);self.assertNotIn('proposal',result)
                    self.assertEqual(len(m.opener.calls),1);url,body,headers,_=m.opener.calls[0];self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertEqual(len(body['messages']),2);data=json.loads(body['messages'][-1]['content'].split('\n',1)[1]);self.assertEqual(data['source'],'a=1\nb=2\n');self.assertEqual(data['question'],q['question']);self.assertNotIn('Authorization',headers)
                    self.assertFalse(ask(q)[-1]['result']['ok']);self.assertEqual(len(m.opener.calls),1)
                    q=snapshot();source.write_bytes(raw+b'# changed\n');self.assertFalse(ask(q)[-1]['result']['ok']);source.write_bytes(raw)
                    q=snapshot();app.stop();app.resume();self.assertFalse(ask(q)[-1]['result']['ok'])
                    q=snapshot();self.assertTrue(app.plugin_preferences('documents',False,0)['ok']);self.assertFalse(ask(q)[-1]['result']['ok']);self.assertTrue(app.plugin_preferences('documents',True,1)['ok']);self.assertFalse(ask(q)[-1]['result']['ok'])
                    q=snapshot();m.local_model='other:1b';self.assertFalse(ask(q)[-1]['result']['ok']);m.local_model='sample:1b'
                    source.write_text('x = '+repr('x'*2600)+'\n');q=snapshot(end=1);r=ask(q)[-1]['result'];self.assertFalse(r['ok']);self.assertIn('2400 UTF-8',r['text']);self.assertEqual(len(m.opener.calls),1)
                    self.assertEqual(sorted(x.name for x in (root/'demo').iterdir()),['main.py'])
                finally:server.shutdown();th.join(2)

    def test_authenticated_cpp_selected_scope_and_tamil(self):
        from localfirst_models import LoopbackModels
        from test_stream_models import Opener,packet
        from urllib.request import Request,urlopen
        m=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435);m._installed=lambda _:None;m.opener=Opener([packet('Illustrative bounds advice',True,done_reason='stop')])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'demo').mkdir();source=root/'demo'/'signal.cpp';raw=b'double diff(double* x, int n) {\n  return n > 1 ? x[1]-x[0] : 0.0;\n}\n// Outside selected range\n';source.write_bytes(raw)
            app=LocalFirst(root,models=m)
            with LocalServer(0,app) as server:
                th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
                def request(prompt,mode='offline',allow=False):
                    req=Request(server.origin+'/api/chat-stream',data=json.dumps({'project':'demo','prompt':prompt,'mode':mode,'allow_remote':allow}).encode(),headers={'Content-Type':'application/json','Origin':server.origin,'X-LocalFirst-Token':server.token})
                    with urlopen(req,timeout=5) as response:return [json.loads(x) for x in response][-1]['result']
                try:
                    r=request(snapcmd('signal.cpp',1,2));self.assertTrue(r['ok'],r);self.assertEqual(len(m.opener.calls),0)
                    q=json.loads(next(x for x in r['text'].splitlines() if x.startswith('/code-review ')).split(' ',1)[1]);q['question']='இந்த array bounds check explain பண்ணுங்க.'
                    prompt='/code-review '+json.dumps(q,ensure_ascii=False)
                    self.assertFalse(request(prompt,'gateway',True)['ok']);self.assertFalse(request('/read signal.cpp')['ok']);self.assertEqual(len(m.opener.calls),0)
                    result=request(prompt,'local');self.assertTrue(result['ok'],result);self.assertEqual(result['task']['evidence'],'answer_unverified');self.assertIn('1–2',result['citations'][0]['lines']);self.assertNotIn('proposal',result)
                    self.assertEqual(len(m.opener.calls),1);url,body,headers,_=m.opener.calls[0];self.assertEqual(url,'http://127.0.0.1:11435/api/chat');self.assertEqual(len(body['messages']),2);data=json.loads(body['messages'][-1]['content'].split('\n',1)[1]);self.assertEqual(data['source'],b''.join(raw.splitlines(keepends=True)[:2]).decode());self.assertEqual(data['question'],q['question']);self.assertNotIn('Authorization',headers);self.assertEqual(source.read_bytes(),raw)
                finally:server.shutdown();th.join(2)

    def test_stop_or_stale_readback_during_stream(self):
        from localfirst_models import LoopbackModels
        from test_stream_models import Opener,packet
        from urllib.request import Request,urlopen
        for action in ('stop','change'):
            with self.subTest(action=action),tempfile.TemporaryDirectory() as d:
                root=Path(d);(root/'demo').mkdir();source=root/'demo'/'main.py';source.write_text('a=1\n')
                m=LoopbackModels(local_model='sample:1b',offline_confirmed=True,local_port=11435);m._installed=lambda _:None;m.opener=Opener([packet('first'),packet('late',True,done_reason='stop')]);app=LocalFirst(root,models=m)
                original=m.opener.fixture.readline;seen=[]
                def mutate(n):
                    seen.append(1)
                    if len(seen)==2:
                        if action=='stop':app.stop()
                        else:source.write_text('changed=2\n')
                    return original(n)
                m.opener.fixture.readline=mutate
                snap=app.chat('demo',snapcmd(),'offline');q=json.loads(next(x for x in snap['text'].splitlines() if x.startswith('/code-review ')).split(' ',1)[1]);deltas=[]
                result=app.chat('demo','/code-review '+json.dumps(q),'local',on_delta=deltas.append)
                self.assertFalse(result['ok']);self.assertNotIn('proposal',result);self.assertEqual(len(m.opener.calls),1);self.assertTrue(deltas);self.assertNotEqual(result['text'],'firstlate')

if __name__=='__main__':unittest.main()
