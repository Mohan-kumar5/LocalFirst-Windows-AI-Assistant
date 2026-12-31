"""Separate operator-only native sign-in candidate, not a Hover server route."""
import argparse,hashlib,json,os,re,stat,sys,time
from pathlib import Path,PurePosixPath

class OperatorError(ValueError):pass

def _regular(path):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,'st_file_attributes',0)&0x400:
        raise OperatorError('Linked or invalid release file')
    return st

def _directory(path):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or getattr(st,'st_file_attributes',0)&0x400:
        raise OperatorError('Linked or invalid isolated directory')

def verify_release(root,manifest_sha,*,source_dir=None):
    root=Path(root)
    if not root.is_absolute() or not re.fullmatch(r'hover-siwc-isolated-[A-Za-z0-9-]{1,80}',root.name):
        raise OperatorError('Use a separate explicitly named isolated release root')
    for parent in reversed(root.parents):_directory(parent)
    _directory(root)
    source=root/'source';_directory(source)
    expected_source=Path(__file__).absolute().parent if source_dir is None else Path(source_dir).absolute()
    if source!=expected_source:
        raise OperatorError('Run the reviewed source from its isolated release root')
    manifest=root/'source-manifest.json';st=_regular(manifest)
    if not 0<st.st_size<=100000 or not re.fullmatch(r'[a-f0-9]{64}',manifest_sha):
        raise OperatorError('Exact external release manifest SHA256 required')
    raw=manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest_sha:raise OperatorError('Release manifest digest mismatch')
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise OperatorError('Duplicate release manifest field')
            d[k]=v
        return d
    index=json.loads(raw.decode('utf-8'),object_pairs_hook=pairs)
    if type(index) is not dict:raise OperatorError('Invalid release manifest')
    if not 198<=len(index)<=500 or not {'hover_siwc_operator.py','localfirst_siwc_coordinator.py','localfirst_windows_vault.py','localfirst_siwc_browser.py','localfirst_siwc_identity.py','localfirst_siwc_issuer.py','localfirst_siwc_https.py'}.issubset(index):
        raise OperatorError('Incomplete reviewed release manifest')
    for name,digest in index.items():
        p=PurePosixPath(name)
        if p.is_absolute() or not p.parts or any(not re.fullmatch(r'[A-Za-z0-9_.-]+',x) or x in ('.','..') for x in p.parts) or not re.fullmatch(r'[a-f0-9]{64}',digest):
            raise OperatorError('Invalid release manifest entry')
        f=source.joinpath(*p.parts)
        for parent in f.parents:
            if parent==source:break
            _directory(parent)
        st=_regular(f)
        if st.st_size>10_000_000 or hashlib.sha256(f.read_bytes()).hexdigest()!=digest:
            raise OperatorError('Reviewed source differs')
    # Refuse untracked import shadowing or stale source files. Only exact
    # release inventory is accepted; keep all proof/vault data outside source.
    actual=set()
    for base,dirs,files in os.walk(source,followlinks=False):
        for d in dirs:_directory(Path(base)/d)
        for n in files:
            f=Path(base)/n;_regular(f);actual.add(f.relative_to(source).as_posix())
    if actual!=set(index):raise OperatorError('Unexpected or missing release files')
    return root

def _native_backend(root,slot):
    from localfirst_siwc_coordinator import _prepare_native_operator_candidate
    return _prepare_native_operator_candidate(root/'protected-account-store',slot=slot,operator_confirmed=True)

def run_operator(*,root,slot,timeout,backend,read,write,clock=time.monotonic,sleep=time.sleep,_fixture_opener=None,read_final=None):
    """Only trusted dependency injection for offline tests; never CLI flags."""
    if type(slot) is not int or not 1<=slot<=5 or type(timeout) is not int or not 30<=timeout<=300:
        raise OperatorError('Exact slot and bounded callback wait required')
    phrase='AUTHORIZE CHATGPT SLOT '+str(slot)
    write('Selected ChatGPT '+str(slot)+'; official external browser sign-in only.')
    write('Requests eligible plan permission; usage limits and possible charges apply. No inference will be sent.')
    write('Native protected-storage tests and public issuer metadata check precede browser launch. No password, cookie or token in this console.')
    try:answer=read('Type '+phrase+' to continue, or anything else to cancel: ')
    except (KeyboardInterrupt,EOFError):answer=''
    if answer!=phrase:
        write('Cancelled; no storage, provider or browser operation.');return 2
    flow=None
    try:
        flow=backend(root,slot)
        if bool(flow._fixture_transport)!=bool(_fixture_opener):
            raise OperatorError('Synthetic and native authorization paths must remain separate')
        if not flow.status()['storage_ready']:raise OperatorError('Protected storage unavailable')
        # New/returning registration binding is kept inside coordinator.
        start=flow.begin(slot,confirmed=True,plan_permission_confirmed=True)
        flow.request_browser_handoff(start,confirmed=True,plan_permission_confirmed=True,_fixture_opener=_fixture_opener)
        write('Browser launch requested; complete authorization yourself in your browser. Ctrl+C cancels. No browser-open proof.')
        deadline=clock()+timeout
        while clock()<deadline:
            state=flow.pending_status()
            if state=='callback_received':
                # Explicitly acknowledge the received callback before token exchange.
                prompt='Callback received. Type '+phrase+' to verify and save this selected registration: '
                answer=read(prompt) if read_final is None else read_final(prompt,deadline)
                if answer!=phrase or clock()>=deadline:
                    write('Cancelled; no token exchange.');return 2
                status=flow.finish()
                if status=='fixture_record_saved':
                    write('Selected protected '+('synthetic ' if flow._fixture_transport else '')+'authorization record saved. No inference or active app route enabled.')
                    return 0
                if status=='fixture_record_saved_enrollment_cleanup_pending':
                    write('Protected record saved; enrollment cleanup not confirmed. Inspect protected status before any further authorization. No inference; no retry.');return 1
                write('Authorization not confirmed or storage refused. No automatic retry.');return 1
            if state!='waiting':
                write('Authorization denied, cancelled, or expired. No automatic retry.');return 1
            sleep(.2)
        write('Authorization timed out. No automatic retry.');return 2
    except (KeyboardInterrupt,EOFError):
        write('Cancelled; any request already submitted cannot be recalled.');return 2
    except Exception:
        write('Native authorization preparation or selected operation refused. No automatic retry.');return 1
    finally:
        if flow is not None:
            try:flow.cancel()
            except Exception:pass

def _timed_windows_confirmation(prompt,deadline):
    # Interactive Windows console only; no background input thread that
    # could outlive the authorization timeout or capture later input.
    import msvcrt
    print(prompt,end='',flush=True);chars=[]
    while time.monotonic()<deadline:
        if not msvcrt.kbhit():time.sleep(.05);continue
        ch=msvcrt.getwch()
        if ch=='\x03':raise KeyboardInterrupt
        if ch in ('\r','\n'):print();return ''.join(chars)
        if ch=='\b':
            if chars:chars.pop();print('\b \b',end='',flush=True)
        elif ch in ('\x00','\xe0'):
            if msvcrt.kbhit():msvcrt.getwch()
        elif len(chars)<64 and ch.isascii() and (ch.isupper() or ch.isdigit() or ch==' '):
            chars.append(ch);print(ch,end='',flush=True)
    print();return ''

def _review_status(root):
    # Separate local review workspace. No gateway/model configuration inherited,
    # no browser launch or provider account authorization. Operator opens URL.
    from hover_siwc_enrollment_status import _native_existing_reader
    from localfirst_server import LocalServer
    from localfirst_core import LocalFirst
    from localfirst_models import LoopbackModels
    adapter=_native_existing_reader(root/'protected-account-store')
    workspace=root/'review-workspace'
    if workspace.exists():_directory(workspace)
    else:workspace.mkdir()
    assistant=LocalFirst(workspace,models=LoopbackModels(local_model='',vision_model='',key='',offline_confirmed=False))
    with LocalServer(0,assistant,siwc_status=adapter) as server:
        print('Read-only protected account status review: '+server.origin+'/',flush=True)
        print('Open this local URL yourself; Settings > Agent logins > ChatGPT > select slot > Inspect. Ctrl+C stops.')
        try:server.serve_forever()
        except KeyboardInterrupt:pass
    return 0

def _review_existing_pair(root,gpt_store,gemini_store):
    # Exact explicit existing roots only; no native init, account browser,
    # provider request or writing to either root. Ephemeral workspace unrelated
    # to protected stores, no model/gateway config inherited.
    from hover_account_record_review import native_existing_account_review
    from localfirst_server import LocalServer
    from localfirst_core import LocalFirst
    from localfirst_models import LoopbackModels
    from tempfile import TemporaryDirectory
    adapter=native_existing_account_review(gpt_store,gemini_store,operator_confirmed=True)
    with TemporaryDirectory(prefix='hover-existing-review-') as directory:
        assistant=LocalFirst(Path(directory),models=LoopbackModels(local_model='',vision_model='',key='',offline_confirmed=False))
        with LocalServer(0,assistant,account_record_review=adapter) as server:
            print('Isolated read-only account review: '+server.origin+'/',flush=True)
            print('Open the exact local URL yourself. Settings > Agent logins > Inspect both existing protected records. No provider requests. Ctrl+C stops.')
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    return 0

def _review_existing_triple(root,gpt_store,gemini_store,claude_store):
    # Separate developer-only launcher, explicit three existing roles; never
    # searches for accounts, initializes a store or launches a provider page.
    from hover_account_record_review import native_existing_triple_account_review
    from localfirst_server import LocalServer
    from localfirst_core import LocalFirst
    from localfirst_models import LoopbackModels
    from tempfile import TemporaryDirectory
    adapter=native_existing_triple_account_review(gpt_store,gemini_store,claude_store,operator_confirmed=True)
    with TemporaryDirectory(prefix='hover-existing-triple-review-') as directory:
        assistant=LocalFirst(Path(directory),models=LoopbackModels(local_model='',vision_model='',key='',offline_confirmed=False))
        with LocalServer(0,assistant,account_record_review=adapter) as server:
            print('Isolated read-only three-provider account review: '+server.origin+'/',flush=True)
            print('Open the exact local URL yourself. Settings > Agent logins > Inspect three existing protected records. No provider request. Ctrl+C stops.')
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    return 0


def _account_ui(root,gemini=False,openrouter=False,groq=False,claude=False,claude_existing=False):
    # Developer launches isolated app; all account consent is in the UI,
    # no user terminal input, no credentials or automatic provider browser.
    from hover_siwc_account_ui import native_account_ui
    from localfirst_server import LocalServer
    from localfirst_core import LocalFirst
    from localfirst_models import LoopbackModels
    import webbrowser
    if groq:
        from hover_groq_account_ui import native_groq_account_ui
        adapter=native_groq_account_ui(root)
    elif openrouter:
        from hover_openrouter_account_ui import native_openrouter_account_ui
        adapter=native_openrouter_account_ui(root)
    elif claude or claude_existing:
        from hover_claude_account_ui import native_claude_account_ui
        adapter=native_claude_account_ui(root,existing_only=claude_existing)
    elif gemini:
        from hover_gemini_account_ui import native_gemini_account_ui
        adapter=native_gemini_account_ui(root)
    else:
        adapter=native_account_ui(root)
        from hover_siwc_ui_launcher import run_account_ui
        return run_account_ui(adapter)
    workspace=root/'account-ui-workspace'
    if workspace.exists():_directory(workspace)
    else:workspace.mkdir()
    assistant=LocalFirst(workspace,models=LoopbackModels(local_model='',vision_model='',key='',offline_confirmed=False))
    with LocalServer(0,assistant,siwc_account_ui=adapter) as server:
        print('Isolated Hover account UI: '+server.origin+'/',flush=True)
        webbrowser.open(server.origin+'/',new=1)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
    return 0

def main(argv=None):
    p=argparse.ArgumentParser(description='Isolated operator-only ChatGPT authorization, status or one explicit request; no production activation.')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--authorize',action='store_true',help='explicitly request one operator authorization (interactive consent still required)')
    group.add_argument('--review-status',action='store_true',help='isolated read-only selected status review; no login or inference')
    group.add_argument('--review-existing-triple',action='store_true',help='read-only three explicitly provided existing protected roots; no account login or inference')
    group.add_argument('--review-existing-pair',action='store_true',help='read-only two explicitly provided existing protected roots; no account login or inference')
    group.add_argument('--groq-account-ui',action='store_true',help='isolated Groq API-key card; no inference')
    group.add_argument('--openrouter-account-ui',action='store_true',help='isolated OpenRouter OAuth account card; no inference')
    group.add_argument('--claude-existing-ui',action='store_true',help='read-only existing Claude developer-key status; no save or removal')
    group.add_argument('--claude-account-ui',action='store_true',help='isolated Claude developer key storage only; no inference')
    group.add_argument('--gemini-account-ui',action='store_true',help='isolated Gemini API-key account card; no inference')
    group.add_argument('--account-ui',action='store_true',help='isolated developer-launched account UI; user consent in Hover')
    group.add_argument('--catalog',action='store_true',help='one selected existing account catalog request')
    group.add_argument('--send-one',action='store_true',help='selected existing account catalog and one explicit text request')
    p.add_argument('--root',type=Path)
    p.add_argument('--manifest-sha256')
    p.add_argument('--slot',type=int,choices=range(1,6))
    p.add_argument('--existing-gpt-store')
    p.add_argument('--existing-gemini-store')
    p.add_argument('--existing-claude-store')
    p.add_argument('--timeout',type=int,default=180,choices=range(30,301),metavar='30..300')
    args=p.parse_args(argv)
    if (not (args.authorize or args.review_status or args.review_existing_pair or args.review_existing_triple or args.catalog or args.send_one or args.account_ui or args.gemini_account_ui or args.claude_account_ui or args.claude_existing_ui or args.openrouter_account_ui or args.groq_account_ui) or args.root is None or args.manifest_sha256 is None or ((args.authorize or args.catalog or args.send_one) and args.slot is None)
            or sys.platform!='win32' or (not (args.account_ui or args.gemini_account_ui or args.claude_account_ui or args.claude_existing_ui or args.openrouter_account_ui or args.groq_account_ui) and not sys.stdin.isatty())):
        print('Isolated interactive Windows authorization is disabled by default. No operation.');return 2
    if args.review_existing_triple:
        if not args.existing_gpt_store or not args.existing_gemini_store or not args.existing_claude_store or args.slot is not None:
            print('Exact three existing protected store paths required; no review.');return 2
    elif args.review_existing_pair:
        if not args.existing_gpt_store or not args.existing_gemini_store or args.existing_claude_store is not None or args.slot is not None:
            print('Exact two existing protected store paths required; no review.');return 2
    elif any(x is not None for x in (args.existing_gpt_store,args.existing_gemini_store,args.existing_claude_store)):
        print('Existing root arguments are permitted only for explicit read-only review.');return 2
    try:root=verify_release(args.root,args.manifest_sha256)
    except Exception:
        print('Exact isolated release verification refused. No operation.');return 1
    sys.path.insert(0,str(root/'source')) # exact inventory verified, isolated Python -I supported
    if args.account_ui or args.gemini_account_ui or args.claude_account_ui or args.claude_existing_ui or args.openrouter_account_ui or args.groq_account_ui:
        try:return _account_ui(root,gemini=args.gemini_account_ui,openrouter=args.openrouter_account_ui,groq=args.groq_account_ui,claude=args.claude_account_ui,claude_existing=args.claude_existing_ui)
        except Exception:print('Isolated account UI unavailable.');return 1
    if args.catalog or args.send_one:
        from hover_siwc_dispatch_operator import run_dispatch_operator,_native_existing_dispatch
        return run_dispatch_operator(root=root,slot=args.slot,catalog_only=args.catalog,backend=_native_existing_dispatch,read=input,write=print)
    if args.review_existing_triple:
        try:
            approved=input('Type REVIEW EXISTING CHATGPT GEMINI AND CLAUDE RECORDS to inspect only these three existing roots: ')== 'REVIEW EXISTING CHATGPT GEMINI AND CLAUDE RECORDS'
        except (KeyboardInterrupt,EOFError):approved=False
        if not approved:return 2
        try:return _review_existing_triple(root,args.existing_gpt_store,args.existing_gemini_store,args.existing_claude_store)
        except Exception:print('Existing protected three-provider review unavailable. No initialization or provider request.');return 1
    if args.review_existing_pair:
        try:
            approved=input('Type REVIEW EXISTING CHATGPT AND GEMINI RECORDS to inspect only these existing roots: ')== 'REVIEW EXISTING CHATGPT AND GEMINI RECORDS'
        except (KeyboardInterrupt,EOFError):approved=False
        if not approved:return 2
        try:return _review_existing_pair(root,args.existing_gpt_store,args.existing_gemini_store)
        except Exception:print('Existing protected pair review unavailable. No initialization or provider request.');return 1
    if args.review_status:
        try:approved=input('Type REVIEW CHATGPT RECORDS to open isolated local status review: ')== 'REVIEW CHATGPT RECORDS'
        except (KeyboardInterrupt,EOFError):approved=False
        if not approved:return 2
        try:return _review_status(root)
        except Exception:print('Protected status review unavailable.');return 1
    return run_operator(root=root,slot=args.slot,timeout=args.timeout,backend=_native_backend,read=input,write=print,read_final=_timed_windows_confirmation)

if __name__=='__main__':raise SystemExit(main())
