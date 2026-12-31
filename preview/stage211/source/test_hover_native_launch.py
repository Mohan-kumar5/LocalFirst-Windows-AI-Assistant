"""Actual HTTP auth + injected child handles. Never launches a real native process."""
import errno
import hashlib
import http.client
import io
import os
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

from hover_native_launch import NativeComposerLauncher,NONCE_TTL,COMPOSER_SHA256,READY_TTL
from hover_native_composer import readiness_frame,ChildReadinessReporter,own_window_ready,main
from localfirst_core import LocalFirst
from localfirst_server import LocalServer
from test_core import FakeModels

class LocalReady(FakeModels):
    def __init__(self):
        super().__init__();self.ready=True;self.name='fixture:1b';self.destination='http://127.0.0.1:11435'
    def status(self):
        return {**super().status(),'local_available':self.ready,'local_configured':self.ready,
                'local_model':self.name,'local_destination':self.destination}

class Child:
    def __init__(self,*,slow=False,unknown=False,stdout=None):
        self.stdout=stdout or io.BytesIO();self.code=None;self.slow=slow;self.unknown=unknown;self.terminated=0;self.killed=0;self.waited=[]
    def poll(self):
        if self.unknown:raise OSError('fixture handle unavailable')
        return self.code
    def terminate(self):
        self.terminated+=1
        if not self.slow:self.code=0
    def wait(self,timeout):
        self.waited.append(timeout)
        if self.code is None:raise subprocess.TimeoutExpired('fixture',timeout)
        return self.code
    def kill(self):self.killed+=1;self.code=-1

def expected_closed_pipe_write(exc,platform):
    # Test-only: Stage97 Windows Python 3.13.7 reproduced plain EINVAL five
    # times after a disposable pipe's reader was closed. Do not treat EINVAL
    # as a general broken-pipe runtime rule or allow unrelated OS failures.
    return ((isinstance(exc,BrokenPipeError) and exc.errno==errno.EPIPE)
            or (platform=='nt' and type(exc) is OSError and exc.errno==errno.EINVAL
                and getattr(exc,'winerror',None) is None))

def confirm(state):
    return {'nonce':state['nonce'],'confirm':True}

class NativeLaunchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'source';self.source.mkdir()
        shutil.copyfile(Path(__file__).with_name('hover_native_composer.py'),self.source/'hover_native_composer.py')
        self.assertEqual(hashlib.sha256((self.source/'hover_native_composer.py').read_bytes()).hexdigest(),COMPOSER_SHA256)
        (self.source/'own_dependency.py').write_text('# fixture only\n')
        self.exe=self.source/'python.exe';self.exe.write_bytes(b'Never executable fixture')
        self.work=self.root/'workspaces';self.work.mkdir();(self.work/'demo').mkdir()
        self.models=LocalReady();self.app=LocalFirst(self.work,self.models)
        self.frame=lambda token:readiness_frame(token);self.writer=None;self.calls=[];self.children=[];self.slow=False;self.raise_spawn=False;self.now=[100.0]
        self.env={'SystemRoot':'C:\\Windows','TEMP':'C:\\Temp','LOCALFIRST_GATEWAY_KEY':'DO_NOT_COPY',
                  'PYTHONPATH':'DO_NOT_COPY','HTTPS_PROXY':'DO_NOT_COPY','AZURE_SECRET':'DO_NOT_COPY','PATH':'DO_NOT_COPY'}
        self.managers=[]
    def tearDown(self):
        if self.writer is not None:os.close(self.writer);self.writer=None
        for manager in self.managers:
            manager.shutdown()
            if manager.ready_pipe is not None:manager.ready_pipe.done.wait(1)
        self.assertEqual(self.models.calls,[]);self.temp.cleanup()
    def popen(self,args,**kwargs):
        self.calls.append((args,kwargs))
        if self.raise_spawn:raise OSError('fixture launch outcome unknown')
        if self.frame is None:
            read,write=os.pipe();self.writer=write;pipe=os.fdopen(read,'rb')
        else:pipe=io.BytesIO(self.frame(args[-1]))
        child=Child(slow=self.slow,stdout=pipe);self.children.append(child);return child
    def manager(self,port=18766,**kwargs):
        options={'platform':'win32','executable':self.exe,'popen':self.popen,
                 'tk_present':lambda:True,'clock':lambda:self.now[0],'environ':self.env}
        options.update(kwargs)
        result=NativeComposerLauncher(self.source,port,self.app,**options)
        self.managers.append(result);return result
    def ready(self,m):
        state=m.status();self.assertEqual(state['state'],'ready',state)
        self.assertTrue(state['launch_enabled']);self.assertFalse(state['window_verified'])
        self.assertFalse(state['close_enabled']);return state
    def launch(self,m):
        result=m.launch(confirm(self.ready(m)));self.assertTrue(result['ok'],result)
        self.assertFalse(result['window_verified']);
        if self.frame is not None:self.assertTrue(m.ready_pipe.done.wait(1))
        return result
    def test_native_inventory_injected_windows_creation_time_difference(self):
        from unittest.mock import patch
        import hover_file_identity as fi
        from test_hover_file_identity import modified
        indexes={p.lstat().st_ino for p in self.source.iterdir() if p.is_file()}
        original=os.fstat
        def fstat(fd):
            info=original(fd)
            if info.st_ino in indexes:return modified(info,st_ctime_ns=info.st_ctime_ns+100)
            return info
        with patch.object(fi,'WINDOWS',True),patch('os.fstat',side_effect=fstat):
            self.test_status_never_launch_and_exact_fixed_spawn()
    def test_status_never_launch_and_exact_fixed_spawn(self):
        m=self.manager();self.ready(m);self.ready(m);self.assertEqual(self.calls,[])
        r=self.launch(m);self.assertIn('launch request submitted',r['text'])
        args,options=self.calls[0]
        self.assertEqual(args[:7],[str(self.exe),'-E','-s','-S','-B','-X',args[6]])
        self.assertRegex(args[6],r'^pycache_prefix=.*[.]hover-native-no-cache-[a-f0-9]{32}$')
        self.assertEqual(args[7:-1],[str(self.source/'hover_native_composer.py'),'--port','18766','--ready-token'])
        self.assertRegex(args[-1],r'^[0-9a-f]{32}$')
        self.assertFalse(Path(args[6].split('=',1)[1]).exists())
        self.assertEqual(options['cwd'],str(self.source));self.assertIs(options['shell'],False)
        self.assertEqual(options['creationflags'],getattr(subprocess,'CREATE_NO_WINDOW',0x08000000))
        self.assertEqual(options['stdin'],subprocess.DEVNULL)
        self.assertEqual(options['stdout'],subprocess.PIPE)
        self.assertIs(options['close_fds'],True)
        self.assertEqual(options['stderr'],subprocess.DEVNULL)
        self.assertNotIn('DO_NOT_COPY',str(options['env']))
        self.assertEqual(set(options['env']),{'SystemRoot','TEMP','PATH'})
        s=m.status();self.assertEqual(s['state'],'active');self.assertTrue(s['close_enabled'])
        self.assertFalse(s['launch_enabled']);self.assertFalse(s['window_verified'])
        self.assertEqual(s['composer_readiness'],'self_reported');self.assertIn('not independently verified',s['message'])
        self.assertNotIn(args[-1],str(s))
    def test_expired_rotated_wrong_schema_and_repeated_click_refused(self):
        m=self.manager();first=self.ready(m);second=self.ready(m)
        self.assertFalse(m.launch(confirm(first))['ok'])
        self.assertFalse(m.launch({**confirm(second),'path':'other.exe'})['ok'])
        self.assertFalse(m.launch({'nonce':second['nonce'],'confirm':1})['ok'])
        self.now[0]+=NONCE_TTL;self.assertFalse(m.launch(confirm(second))['ok'])
        self.assertEqual(self.calls,[])
        fresh=self.ready(m);self.assertTrue(m.launch(confirm(fresh))['ok'])
        self.assertFalse(m.launch(confirm(fresh))['ok'])
        close_state=m.status();self.assertFalse(m.launch(confirm(close_state))['ok'])
        self.assertEqual(len(self.calls),1)
    def test_platform_port_tk_no_model_and_stopped_refused(self):
        for m in (self.manager(platform='linux'),self.manager(port=8888),self.manager(tk_present=lambda:False)):
            state=m.status();self.assertFalse(state['launch_enabled'])
            self.assertFalse(m.launch({'nonce':'0'*32,'confirm':True})['ok'])
        m=self.manager();self.models.ready=False;self.assertEqual(m.status()['state'],'ready');self.assertIn('disabled',m.status()['message'])
        self.models.ready=True;self.models.name='remote-cloud:1b';self.assertEqual(m.status()['state'],'ready');self.assertIn('disabled',m.status()['message'])
        self.models.name='fixture:1b';self.models.destination='http://elsewhere';self.assertEqual(m.status()['state'],'ready');self.assertIn('disabled',m.status()['message'])
        self.models.destination='http://127.0.0.1:11435'
        s=self.ready(m);self.app.stop()
        self.assertFalse(m.launch(confirm(s))['ok']);self.assertEqual(m.status()['state'],'stopped')
        self.assertEqual(self.calls,[])
    def test_reviewed_port_18768_opens_own_control(self):
        m=self.manager(port=18768);self.launch(m)
        self.assertEqual(self.calls[-1][0][-3:-1],['18768','--ready-token'])
    def test_model_identity_and_disconnected_refused(self):
        m=self.manager();s=self.ready(m);self.models.name='different:1b'
        self.assertFalse(m.launch(confirm(s))['ok'])
        s=self.ready(m);self.assertFalse(m.launch(confirm(s),connected=lambda:False)['ok'])
        self.assertEqual(self.calls,[])
    def test_source_drift_interpreter_change_and_pinned_composer(self):
        m=self.manager();s=self.ready(m);(self.source/'own_dependency.py').write_text('# changed fixture\n')
        self.assertFalse(m.launch(confirm(s))['ok']);self.assertEqual(self.calls,[])
        m=self.manager();s=self.ready(m);self.exe.write_bytes(b'changed fixture interpreter')
        self.assertFalse(m.launch(confirm(s))['ok'])
        (self.source/'hover_native_composer.py').write_text('# wrong source')
        m=self.manager();self.assertEqual(m.status()['state'],'unavailable')
        self.assertEqual(self.calls,[])
    def test_shadowing_and_existing_cache_scope_refused(self):
        m=self.manager();state=self.ready(m)
        cache=self.source/('.hover-native-no-cache-'+state['nonce']);cache.mkdir()
        self.assertFalse(m.launch(confirm(state))['ok']);self.assertEqual(self.calls,[])
        cache.rmdir()
        state=self.ready(m);(self.source/'json.py').write_text('# unexpected shadow')
        self.assertFalse(m.launch(confirm(state))['ok']);self.assertEqual(self.calls,[])
        self.assertEqual(self.manager().status()['state'],'unavailable')
    def test_explicit_close_only_owned_and_natural_exit(self):
        m=self.manager();self.launch(m);first=self.children[0]
        close=m.status();self.assertFalse(m.close({**confirm(close),'pid':99})['ok'])
        self.assertFalse(m.close(confirm(close),connected=lambda:False)['ok'])
        self.assertEqual(first.terminated,0)
        state=m.status();self.assertTrue(m.close(confirm(state))['ok'])
        self.assertEqual(first.terminated,1);self.assertEqual(first.killed,0)
        self.assertFalse(m.close(confirm(state))['ok'])
        self.launch(m);second=self.children[1];second.code=0
        state=self.ready(m);self.assertIn('Previous composer process exited',state['message'])
        self.launch(m);third=self.children[2];m.global_stop()
        self.assertEqual((first.terminated,second.terminated,third.terminated),(1,0,1))
        self.assertEqual(len(self.calls),3)
    def test_close_timeout_only_own_handle_and_unknown_status(self):
        self.slow=True;m=self.manager();self.launch(m);child=self.children[0]
        s=m.status();self.assertTrue(m.close(confirm(s))['ok'])
        self.assertEqual((child.terminated,child.killed,child.waited),(1,1,[1.0,1.0]))
        self.slow=False;self.launch(m);child=self.children[-1];child.unknown=True
        self.assertEqual(m.status()['state'],'unconfirmed')
        self.assertFalse(m.global_stop()['ok']);self.assertEqual(child.terminated,0)
        self.assertEqual(len(self.calls),2)
    def test_spawn_uncertainty_no_automatic_or_manual_retry(self):
        self.raise_spawn=True;m=self.manager();s=self.ready(m)
        self.assertFalse(m.launch(confirm(s))['ok'])
        self.assertEqual(m.status()['state'],'unconfirmed')
        self.assertFalse(m.launch(confirm(s))['ok'])
        self.assertEqual(len(self.calls),1)
        self.assertFalse(m.global_stop()['ok'])
    def test_shutdown_revokes_and_only_owned(self):
        m=self.manager();self.launch(m);child=self.children[0]
        s=m.status();self.assertTrue(m.shutdown()['ok'])
        self.assertEqual(child.terminated,1);self.assertFalse(m.close(confirm(s))['ok'])
        self.assertEqual(m.status()['state'],'unavailable')
    def finish_pipe(self,data):
        os.write(self.writer,data);os.close(self.writer);self.writer=None

    def test_actual_pipe_partial_and_exact_eof(self):
        self.frame=None;m=self.manager();self.launch(m);token=self.calls[-1][0][-1]
        raw=readiness_frame(token);os.write(self.writer,raw[:8])
        self.assertEqual(m.status()['composer_readiness'],'waiting')
        self.finish_pipe(raw[8:]);self.assertTrue(m.ready_pipe.done.wait(1))
        out=m.status();self.assertEqual(out['composer_readiness'],'self_reported');self.assertFalse(out['window_verified'])
        self.assertNotIn(token,str(out));self.assertEqual(m.status()['composer_readiness'],'self_reported')

    def test_malformed_duplicate_wrong_token_and_oversize_refused(self):
        for fn in (lambda t:b'',lambda t:b'bad',lambda t:readiness_frame(t)*2,
                   lambda t:readiness_frame('0'*32),lambda t:b'x'*1024,
                   lambda t:readiness_frame(t)+b'extra'):
            self.frame=fn;m=self.manager();self.launch(m)
            out=m.status();self.assertEqual(out['composer_readiness'],'refused');self.assertFalse(out['window_verified'])
            m.shutdown()

    def test_closed_pipe_error_only_exact_observed_platform_variants(self):
        for platform in ('posix','nt'):
            self.assertTrue(expected_closed_pipe_write(BrokenPipeError(errno.EPIPE,'closed'),platform))
            for code in (errno.EBADF,errno.ENOSPC,errno.EIO,errno.EACCES):
                self.assertFalse(expected_closed_pipe_write(OSError(code,'unexpected'),platform))
        observed=OSError(errno.EINVAL,'closed-reader fixture')
        self.assertFalse(expected_closed_pipe_write(observed,'posix'))
        self.assertTrue(expected_closed_pipe_write(observed,'nt'))
        unrelated=OSError(errno.EINVAL,'other native error')
        unrelated.winerror=123
        self.assertFalse(expected_closed_pipe_write(unrelated,'nt'))
        self.assertFalse(expected_closed_pipe_write(OSError(),'nt'))
        self.assertFalse(expected_closed_pipe_write(BrokenPipeError(errno.EINVAL,'unexpected type'),'nt'))

    def test_late_readiness_timeout_and_no_retry_until_pipe_drained(self):
        self.frame=None;m=self.manager();self.launch(m);token=self.calls[-1][0][-1]
        self.now[0]+=READY_TTL+1
        self.assertEqual(m.status()['composer_readiness'],'timed_out')
        m.global_stop()
        self.assertTrue(m.ready_pipe.done.wait(1))
        # Timed-out parent closes its own reader; delayed child writes cannot
        # enqueue readiness, even when an inheriting writer remains open.
        # This is still our valid owned writer and a valid nonempty byte
        # frame, after the parent signalled that its reader was drained.
        os.fstat(self.writer)
        frame=readiness_frame(token)
        self.assertTrue(frame)
        with self.assertRaises(OSError) as caught:
            os.write(self.writer,frame)
        self.assertTrue(expected_closed_pipe_write(caught.exception,os.name),
                        repr(caught.exception))
        os.close(self.writer);self.writer=None
        s=m.status();self.assertEqual(s['state'],'ready');self.assertEqual(s['composer_readiness'],'not_requested')
        self.assertEqual(len(self.calls),1)
        self.assertFalse(s['window_verified'])

    def test_exited_child_and_stop_invalidate_queued_report(self):
        m=self.manager();self.launch(m);self.children[-1].code=0
        self.assertEqual(m.status()['composer_readiness'],'not_requested')
        self.launch(m);m.global_stop();self.assertEqual(m.status()['composer_readiness'],'not_requested')

    def test_old_launch_token_not_reusable(self):
        m=self.manager();self.launch(m);old=self.calls[-1][0][-1];m.global_stop()
        self.frame=lambda _:readiness_frame(old);self.launch(m)
        self.assertNotEqual(old,self.calls[-1][0][-1]);self.assertEqual(m.status()['composer_readiness'],'refused')

    def test_reporter_waits_for_own_viewable_nontrivial_window_once(self):
        class Root:
            mapped=False;viewable=False;width=1;height=1;scheduled=[]
            def winfo_exists(self):return 1
            def winfo_ismapped(self):return self.mapped
            def winfo_viewable(self):return self.viewable
            def winfo_width(self):return self.width
            def winfo_height(self):return self.height
            def after(self,ms,fn):self.scheduled.append((ms,fn))
        root=Root();written=[];closed=[];now=[5.]
        reporter=ChildReadinessReporter(root,'a'*32,write=lambda fd,data:written.append((fd,data)),
              close=lambda fd:closed.append(fd),clock=lambda:now[0])
        reporter.check();self.assertEqual(written,[]);self.assertEqual(root.scheduled[0][0],50)
        root.mapped=root.viewable=True;reporter.check();self.assertEqual(written,[])
        root.width=370;root.height=72;reporter.check();reporter.check();reporter.finish()
        self.assertEqual(written,[(1,readiness_frame('a'*32))]);self.assertEqual(closed,[1])
        self.assertTrue(own_window_ready(root))

    def test_reporter_timeout_and_linux_main_refusal(self):
        from unittest.mock import patch
        class Root:
            def winfo_exists(self):return False
            def after(self,ms,fn):pass
        writes=[];closed=[];now=[5.]
        reporter=ChildReadinessReporter(Root(),'b'*32,write=lambda *a:writes.append(a),
              close=lambda fd:closed.append(fd),clock=lambda:now[0])
        now[0]+=8;reporter.check();reporter.finish(True)
        self.assertEqual(writes,[]);self.assertEqual(closed,[1])
        with patch('hover_native_composer.sys.platform','linux'):
            self.assertEqual(main(['--port','18766','--ready-token','a'*32]),2)
        with self.assertRaises(ValueError):readiness_frame('invalid')

    def test_real_http_auth_origin_exact_payload_global_stop_and_shutdown(self):
        def factory(_project,port,_assistant):
            return self.manager(port,allowed_ports=(port,))
        server=LocalServer(0,self.app,native_factory=factory)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def call(path,body=None,token=None,origin=None,host=None):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            headers={}
            if body is not None:headers['Content-Type']='application/json'
            if token is not None:headers['X-LocalFirst-Token']=token
            if origin is not None:headers['Origin']=origin
            if host is not None:headers['Host']=host
            try:
                conn.request('POST' if body is not None else 'GET',path,
                             body=json.dumps(body).encode() if body is not None else None,headers=headers)
                response=conn.getresponse();return response.status,response.read()
            finally:conn.close()
        def getstate():
            status,raw=call('/api/native-composer',token=server.token)
            self.assertEqual(status,200);return json.loads(raw)
        def action(path,data,token=server.token,origin=server.origin):
            status,raw=call(path,data,token,origin);return status,json.loads(raw)
        try:
            self.assertEqual(call('/api/native-composer')[0],403)
            self.assertEqual(call('/api/native-composer',token=server.token,host='evil.test')[0],403)
            self.assertEqual(call('/api/native-composer',token=server.token,origin='https://evil.test')[0],403)
            state=getstate();self.assertEqual(state['state'],'ready')
            self.assertEqual(action('/api/native-composer-launch',confirm(state),token='wrong')[0],403)
            self.assertEqual(action('/api/native-composer-launch',confirm(state),origin='https://evil.test')[0],403)
            self.assertEqual(action('/api/native-composer-launch',{**confirm(state),'args':['anything']})[1]['ok'],False)
            self.assertEqual(self.calls,[])
            r=action('/api/native-composer-launch',confirm(state))[1];self.assertTrue(r['ok'],r)
            self.assertFalse(r['window_verified']);self.assertEqual(len(self.calls),1)
            self.assertFalse(action('/api/native-composer-launch',confirm(state))[1]['ok'])
            self.assertTrue(self.managers[-1].ready_pipe.done.wait(1))
            reported=getstate();self.assertEqual(reported['state'],'active')
            self.assertEqual(reported['composer_readiness'],'self_reported');self.assertFalse(reported['window_verified'])
            self.assertNotIn(self.calls[0][0][-1],str(reported))
            owned=self.children[0]
            r=action('/api/stop',{})[1];self.assertTrue(r['stopped'])
            self.assertEqual(owned.terminated,1);self.assertEqual(getstate()['state'],'stopped')
            self.assertTrue(action('/api/resume',{})[1]['ok'])
            state=getstate();self.assertTrue(action('/api/native-composer-launch',confirm(state))[1]['ok'])
            self.assertTrue(self.managers[-1].ready_pipe.done.wait(1))
            close=getstate();self.assertTrue(action('/api/native-composer-close',confirm(close))[1]['ok'])
            self.assertEqual(self.children[1].terminated,1)
            self.assertTrue(action('/api/native-composer-launch',confirm(getstate()))[1]['ok'])
            self.assertEqual(len(self.calls),3)
        finally:server.shutdown();server.server_close();thread.join(2)
        self.assertEqual(self.children[2].terminated,1)

if __name__=='__main__':unittest.main()
