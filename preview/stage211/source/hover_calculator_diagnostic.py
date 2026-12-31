#!/usr/bin/env python3
"""Developer-only selected Calculator fresh-session read-only diagnostic.

Requires explicit local interactive consent and a reviewed separate source
copy. Never launches apps, invokes controls, reads microphone, saves images,
uses a model or accesses a provider. Outputs only a redacted JSON report.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import sys
import threading
import time
from types import SimpleNamespace

ROOT=Path(os.path.abspath(__file__)).parent
CONSENT="I CONSENT TO READ-ONLY CALCULATOR CAPTURE"
MAX_PHASE_SECONDS=8.0
MAX_ATTEMPTS=6
RUNTIME_PINS={'seyvi_native_capture.py': 'd8b0395611778c8621b8f38cfc472a4705f6059a43ced3cabcdbf31f46b53395', 'hover_calculator_action.py': 'bb881ad4830d29e7502551e32be97e291df1940f87ee957b70ce393ba1c1b1ed', 'hover_uia_calculator.py': '6840a34aac63cdf8c730fbbf48e0b8156ea5bd7cdba4a7013360ec2b658bc5c1', 'hover_capture_types.py': 'e60e45a509b3655ba75ac1e149190243d5accdf59fea77fc9f5b9265e0ed0d39', 'hover_screen_settle.py': '7cb68e14eade2473775102786d3f853dc9303eedb411c2c0d499b334bee0a121', 'hover_dpi_context.py': '351b7c68d356b0bbd4e5b1809ecc02bebcef43b4aeec2f45f99a87b6cf62aab1', 'hover_fresh_capture.py': '6944c86417537fdfd9c5529467b9c57ae68b8482e3c80e168d6737ced6a986d2'}
REPARSE=getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)

def _plain(info,regular):
    return (stat.S_ISREG(info.st_mode) if regular else stat.S_ISDIR(info.st_mode)) and not (
        getattr(info,"st_file_attributes",0)&REPARSE) and (not regular or info.st_nlink==1)

def _identity(info):
    return info.st_dev,info.st_ino,info.st_nlink,info.st_size,info.st_mtime_ns

def verify_runtime_sources(root):
    """Verify only explicitly pinned same-root regular files, not parent folders."""
    try:
        root=Path(root)
        if not root.is_absolute() or root.is_symlink() or not _plain(root.lstat(),False):return False
        if not RUNTIME_PINS:return False
        for name,sha in RUNTIME_PINS.items():
            path=root/name
            before=path.lstat()
            if path.is_symlink() or not _plain(before,True) or not before.st_ino or not before.st_dev or not 0<before.st_size<=1000000:return False
            with path.open("rb") as fh:
                opened=os.fstat(fh.fileno())
                if not _plain(opened,True) or _identity(before)!=_identity(opened):return False
                data=fh.read(1000001)
                again=os.fstat(fh.fileno())
                if not _plain(again,True) or _identity(opened)!=_identity(again) or opened.st_ctime_ns!=again.st_ctime_ns:return False
            after=path.lstat()
            if (not _plain(after,True) or _identity(before)!=_identity(after) or before.st_ctime_ns!=after.st_ctime_ns or
                len(data)!=before.st_size or hashlib.sha256(data).hexdigest()!=sha):return False
        return True
    except Exception:return False

def clean_source_imports(root):
    """Fresh source-only copy, no stale/precompiled local bytecode."""
    try:
        cache=root/"__pycache__"
        if cache.exists() or cache.is_symlink():return False
        return all(not (root/(Path(name).stem+".pyc")).exists() and
                   not (root/(Path(name).stem+".pyc")).is_symlink() for name in RUNTIME_PINS)
    except Exception:return False

def verified_module_origins(root,names):
    try:
        for name in names:
            module=sys.modules.get(Path(name).stem)
            origin=getattr(module,"__file__",None)
            if (not isinstance(origin,str) or os.path.normcase(os.path.abspath(origin))!=
                os.path.normcase(os.path.abspath(root/name))):return False
        return True
    except Exception:return False

def _ms(seconds):
    return round(seconds*1000,3) if math.isfinite(seconds) and seconds>=0 else None

def report_template():
    return {"schema":"hover.calculator-fresh-readonly.v1","status":"refused","reason":"not_started",
        "source_pins_verified":False,"native_windows":False,"isolated_python":False,
        "bytecode_writes_disabled":False,"source_cache_absent":False,"loaded_runtime_origins_verified":False,"interactive_consent":False,
        "physical_pmv2":False,"physical_pmv2_retained":False,"scope_failure":None,
        "pinned_native_dependencies":False,"selected_calculator":False,
        "timestamp_contract":"expected_windows_qpc_100ns","user_interrupted":False,
        "physical_geometry_verified":False,"metadata_verified":False,"metadata_ms":None,
        "two_independent_frames":False,"stable_pair":False,"changed_pair":False,
        "native_pair_delta_ms":None,"semantic_read_verified":False,"semantic_read_ms":None,
        "display_is_zero":False,"display_is_seven":False,"scope_retained":False,
        "cleanup_confirmed":None,"capture_attempts":[],"elapsed_ms":None,"action_performed":False,
        "media_saved":False,"model_or_provider_used":False}

def load_runtime(root,report):
    """Native-only loader. Must follow verified source and human consent."""
    from importlib.metadata import version
    if not clean_source_imports(root) or not sys.dont_write_bytecode:raise RuntimeError("fresh_source_required")
    # No preloaded local runtime modules from a site hook or another copy.
    if any(Path(name).stem in sys.modules for name in RUNTIME_PINS):raise RuntimeError("runtime_preloaded")
    sys.path.insert(0,str(root))
    from hover_dpi_context import initialize_physical_dpi,require_physical_dpi
    if not verified_module_origins(root,("hover_dpi_context.py","hover_capture_types.py")):
        raise RuntimeError("source_origin_unverified")
    if not initialize_physical_dpi():raise RuntimeError("dpi_unavailable")
    report["physical_pmv2"]=True
    if version("windows-capture")!="2.0.1" or version("pywinauto")!="0.6.9":
        raise RuntimeError("dependencies_unavailable")
    from windows_capture import WindowsCapture
    from seyvi_native_capture import WinWindows,encode_frame
    from hover_fresh_capture import FreshSelectedCapture,FreshPhase,FreshCaptureReview
    from hover_uia_calculator import (candidate,valid_rect,preflight_calculator,inspect_calculator_fresh,
                                      WindowsReadOnlyUIA,Preflight)
    from hover_calculator_action import native_uia_thread
    require_physical_dpi()
    if (not verified_module_origins(root,RUNTIME_PINS) or not verify_runtime_sources(root) or not clean_source_imports(root)):
        raise RuntimeError("source_changed")
    report["loaded_runtime_origins_verified"]=True
    report["pinned_native_dependencies"]=True
    return SimpleNamespace(windows=WinWindows(),factory=WindowsCapture,encode=encode_frame,
        capture_class=FreshSelectedCapture,phase_class=FreshPhase,review_class=FreshCaptureReview,
        candidate=candidate,valid_rect=valid_rect,preflight=preflight_calculator,
        read_fresh=inspect_calculator_fresh,reader_class=WindowsReadOnlyUIA,com=native_uia_thread,
        preflight_type=Preflight,dpi_check=require_physical_dpi)

def run_readonly(runtime,report,*,clock=time.monotonic,sleep=time.sleep):
    """One manual foreground selection; exact production capture/read classes."""
    start=clock();deadline=start+MAX_PHASE_SECONDS
    service=None;scope_lost=False;target=None;rect=None;generation=1;scope_lock=threading.Lock()
    def dpi_valid():
        try:return runtime.dpi_check() is True
        except Exception:return False
    def scope():
        nonlocal scope_lost
        with scope_lock:
            if scope_lost or target is None or rect is None:return False
        reason=None
        try:
            if clock()>=deadline:reason="elapsed_deadline"
            elif not dpi_valid():reason="physical_dpi_unverified"
            elif runtime.windows.foreground()!=target.hwnd:reason="selected_focus_changed"
            elif runtime.windows.identity(target.hwnd)!=target:reason="selected_identity_changed"
            elif runtime.windows.geometry(target.hwnd)!=rect:reason="physical_geometry_changed"
            elif clock()>=deadline:reason="elapsed_deadline"
        except Exception:reason="native_scope_unavailable"
        with scope_lock:
            if reason is not None:
                if reason=="physical_dpi_unverified":report["physical_pmv2_retained"]=False
                if not scope_lost:report["scope_failure"]=reason
                scope_lost=True
            # Another capture/worker thread may have lost scope while these
            # Win32 checks ran. Never re-enable it in this diagnostic.
            return not scope_lost
    try:
        if not dpi_valid():
            report["reason"]="physical_dpi_unverified";return 2
        report["physical_pmv2_retained"]=True
        # No window listing, launch or focus-changing API. The human selected
        # an already open Calculator by manual foreground focus.
        hwnd=runtime.windows.foreground()
        if type(hwnd) is not int or hwnd<=0:
            report["reason"]="no_selected_calculator";return 2
        target=runtime.windows.identity(hwnd)
        if not runtime.candidate(target) or target.hwnd!=hwnd:
            report["reason"]="no_selected_calculator";return 2
        report["selected_calculator"]=True
        rect=runtime.windows.geometry(hwnd)
        if not runtime.valid_rect(rect) or not scope():
            report["reason"]="physical_geometry_or_scope_unavailable";return 2
        report["physical_geometry_verified"]=True
        # Actual package/read-only metadata verification FIRST, before a
        # capture session is requested. An ambiguous/spoofed target refuses.
        with runtime.com():
            if not scope():report["reason"]="scope_changed";return 2
            reader=runtime.reader_class()
            t=clock()
            metadata=runtime.preflight(target,runtime.windows.identity,runtime.windows.foreground,
                  runtime.windows.geometry,reader.preflight,cancelled=lambda:not scope(),clock=clock)
            report["metadata_ms"]=_ms(clock()-t)
            if (type(metadata) is not runtime.preflight_type or metadata.reason!="unique scoped metadata found; values not inspected"
                or metadata.buttons!=1 or metadata.results!=1 or not scope()):
                report["reason"]="metadata_unverified";return 2
            report["metadata_verified"]=True
            service=runtime.capture_class(runtime.factory,runtime.encode,runtime.windows.identity,runtime.windows.geometry,
                lambda who,gen:who==target and gen==generation and scope(),clock=clock)
            def observe(end,guard):
                if len(report["capture_attempts"])>=MAX_ATTEMPTS or not scope():return None
                evidence=runtime.review_class();begin=clock()
                row=None
                try:
                    row=service.capture(target,generation,rect,guard,end,review=evidence)
                    return row
                finally:
                    item=evidence.snapshot()
                    item["elapsed_ms"]=_ms(clock()-begin)
                    # No absolute timestamp, image, handle, hash, title or PID.
                    item["fresh_source"]=bool(row is not None and row[1].source=="fresh-session")
                    item["cleanup_ready"]=bool(service.ready())
                    report["capture_attempts"].append(item)
            phase=runtime.phase_class(generation,rect,observe,lambda:service.latest(target,generation),scope,
                deadline,clock=clock,sleep=sleep)
            report["reason"]="fresh_observations_unavailable"
            first=phase.take()
            sleep(.04)
            second=phase.take()
            report["native_pair_delta_ms"]=_ms((second.native_stamp-first.native_stamp)/10000000)
            if second.timestamp-first.timestamp<.04 or second.native_stamp-first.native_stamp<400000:
                report["reason"]="pair_separation_unverified";return 2
            report["two_independent_frames"]=True
            if second.jpeg!=first.jpeg:
                report["changed_pair"]=True;report["status"]="inconclusive"
                report["reason"]="image_changed_between_fresh_sessions";return 3
            report["stable_pair"]=True
            report["reason"]="semantic_read_unverified";t=clock()
            result=runtime.read_fresh(target,phase,runtime.windows.identity,reader.read,reader.process,runtime.windows.geometry)
            report["semantic_read_ms"]=_ms(clock()-t)
            if (not scope() or phase.current() is None or result.frame_source!="fresh-session" or
                result.target!=target or result.generation!=generation or result.display not in ("0","7")):
                return 2
            report["scope_retained"]=bool(scope())
            if not report["scope_retained"]:return 2
            report["semantic_read_verified"]=True
            report["display_is_zero"]=result.display=="0";report["display_is_seven"]=result.display=="7"
            report["status"]="verified_readonly";report["reason"]="stable_selected_calculator_readback"
            return 0
    except KeyboardInterrupt:
        with scope_lock:scope_lost=True
        report["user_interrupted"]=True;report["status"]="interrupted";report["reason"]="user_interrupted";return 4
    except Exception:
        # Only fixed stage reason, never exception contents, titles, IDs, or
        # sensitive payloads. A refused/changed observation is not an action.
        with scope_lock:lost=scope_lost
        if lost:report["reason"]="scope_changed"
        elif report["reason"]=="not_started":report["reason"]="native_readonly_unavailable"
        return 2
    finally:
        if service is not None:
            service.revoke()
            attempts=report["capture_attempts"]
            requested=[a for a in attempts if a["session_requested"] is True]
            if requested or not service.ready():
                report["cleanup_confirmed"]=bool(service.ready() and all(a["cleanup_confirmed"] is True for a in requested))
                if not report["cleanup_confirmed"]:
                    report["status"]="inconclusive";report["reason"]="native_cleanup_unconfirmed"
        report["elapsed_ms"]=_ms(clock()-start)

def main(argv=None,*,root=ROOT,platform=sys.platform,isolated=None,bytecode_disabled=None,interactive=None,input_fn=input,
         stdout=None,stderr=None,runtime_loader=load_runtime,clock=time.monotonic,sleep=time.sleep):
    stdout=stdout or sys.stdout;stderr=stderr or sys.stderr
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root",required=True,help="Exact absolute path of this reviewed isolated source copy")
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify-source",action="store_true",help="Only verify pinned runtime files; no native operations")
    mode.add_argument("--read-only-calculator",action="store_true",help="Interactive existing Calculator read-only test")
    args=parser.parse_args(argv)
    report=report_template();report["native_windows"]=platform=="win32"
    report["isolated_python"]=bool(sys.flags.isolated if isolated is None else isolated)
    report["bytecode_writes_disabled"]=bool(sys.dont_write_bytecode if bytecode_disabled is None else bytecode_disabled)
    exit_code=2
    try:
        requested=Path(args.source_root)
        if (not requested.is_absolute() or ".." in requested.parts or os.path.normcase(os.path.abspath(requested))!=
            os.path.normcase(os.path.abspath(root)) or not verify_runtime_sources(root)):
            report["reason"]="reviewed_source_unverified";return exit_code
        report["source_pins_verified"]=True
        report["source_cache_absent"]=clean_source_imports(root)
        if args.verify_source:
            report["status"]="verified_source_only";report["reason"]="no_native_test";return 0
        if not report["native_windows"] or not report["isolated_python"] or not report["bytecode_writes_disabled"]:
            report["reason"]="windows_isolated_python_required";return exit_code
        if not report["source_cache_absent"]:
            report["reason"]="fresh_source_without_bytecode_required";return exit_code
        if not (sys.stdin.isatty() if interactive is None else interactive):
            report["reason"]="interactive_consent_required";return exit_code
        print("Developer diagnostic only. Use a separate verified source copy; do not run alongside another desktop-control test.",file=stderr)
        print("Only an already-open Calculator selected by your manual focus will be inspected. No app start, mouse/keys, mic, image saving, model or account. Switch away to stop.",file=stderr)
        print("Type exactly: "+CONSENT,file=stderr,flush=True)
        if input_fn().strip()!=CONSENT:
            report["reason"]="consent_not_given";return exit_code
        report["interactive_consent"]=True
        try:runtime=runtime_loader(root,report)
        except Exception:
            report["reason"]="native_dependencies_or_dpi_unavailable";return exit_code
        if not report["physical_pmv2"] or not report["pinned_native_dependencies"] or not report["loaded_runtime_origins_verified"]:
            report["reason"]="native_prerequisites_unverified";return exit_code
        print("Within 3 seconds, manually focus the already-open Calculator, then leave it unchanged. Focus loss stops the diagnostic.",file=stderr,flush=True)
        sleep(3.0)
        exit_code=run_readonly(runtime,report,clock=clock,sleep=sleep)
        if report["cleanup_confirmed"] is False:return 4
        return exit_code
    except (KeyboardInterrupt,EOFError):
        report["user_interrupted"]=True;report["status"]="interrupted";report["reason"]="user_interrupted";return 4
    except Exception:
        report["reason"]="diagnostic_unavailable";return 2
    finally:
        print(json.dumps(report,indent=2,ensure_ascii=True),file=stdout,flush=True)

if __name__=="__main__":
    raise SystemExit(main())
