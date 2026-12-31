#!/usr/bin/env python3
"""Offline development regression runner; loopback proxy exception is child-only.

No packages are installed, no native tools launched, no real provider calls.
Optional dependency presence is reported, never treated as native readiness.
"""
import argparse
import collections
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import urllib.request
from urllib.parse import urlsplit

ROOT = Path(os.path.abspath(__file__)).parent

def exact_loopback_host(host):
    """Only these literal names/IPs; not a wildcard, suffix, DNS resolution or subnet."""
    if not isinstance(host, str) or not host or any(c.isspace() for c in host) or any(c in host for c in "/?#@"):
        return False
    # urllib passes a host[:port], brackets for IPv6 where a port is present.
    if host == "::1":
        return True
    try:
        part = urlsplit("//" + host)
        if part.username is not None or part.password is not None or part.path or part.query or part.fragment:
            return False
        _ = part.port
        return part.hostname in ("127.0.0.1", "localhost", "::1")
    except ValueError:
        return False

def scoped_bypass(original):
    def bypass(host):
        if exact_loopback_host(host):
            return True
        return original(host)
    return bypass

class CountResult(unittest.TextTestResult):
    """Count methods once; preserve failure/skip/subtest records independently."""
    def __init__(self,*args,**kw):
        super().__init__(*args,**kw)
        self.outcomes={}
        self.partial_skips=set()
    def startTest(self,test):
        super().startTest(test)
        self.outcomes[test.id()]="pass"
    def _parent(self,test):
        return getattr(test,"test_case",test)
    def _set(self,test,state):
        test=self._parent(test)
        name=test.id()
        if name not in self.outcomes:
            # setUpClass/Module errors: not an executed test method.
            return
        prior=self.outcomes[name]
        priority={"pass":0,"skip":1,"expected_failure":2,"unexpected_success":3,"failure":4,"error":5}
        if priority[state]>=priority[prior]:
            self.outcomes[name]=state
    def addSkip(self,test,reason):
        super().addSkip(test,reason)
        if self._parent(test) is test:self._set(test,"skip")
        else:self.partial_skips.add(self._parent(test).id())
    def addFailure(self,test,err):
        super().addFailure(test,err);self._set(test,"failure")
    def addError(self,test,err):
        super().addError(test,err);self._set(test,"error")
    def addExpectedFailure(self,test,err):
        super().addExpectedFailure(test,err);self._set(test,"expected_failure")
    def addUnexpectedSuccess(self,test):
        super().addUnexpectedSuccess(test);self._set(test,"unexpected_success")
    def addSubTest(self,test,subtest,err):
        super().addSubTest(test,subtest,err)
        if err is not None:
            self._set(test,"failure" if issubclass(err[0],test.failureException) else "error")
    def report(self,discovered):
        counts=collections.Counter(self.outcomes.values())
        # A method with any skipped subtest is not an unconditional full pass.
        partial=sum(1 for m in self.partial_skips if self.outcomes.get(m)=="pass")
        counts["pass"]-=partial
        return dict(discovered=discovered,started=self.testsRun,passed=counts["pass"],skipped=counts["skip"],
                    partial_skip=partial,failed=counts["failure"],errors=counts["error"],
                    expected_failures=counts["expected_failure"],unexpected_successes=counts["unexpected_success"],
                    unstarted=max(0,discovered-self.testsRun),failure_records=len(self.failures),
                    error_records=len(self.errors),skip_records=len(self.skipped),
                    skip_reasons=dict(collections.Counter(reason for _,reason in self.skipped)),
                    ok=self.wasSuccessful())

def dependencies():
    pairs={"PyJWT":"jwt","cryptography":"cryptography","cffi":"cffi","pycparser":"pycparser",
           "windows-capture":"windows_capture","pywinauto":"pywinauto","numpy":"numpy",
           "Pillow":"PIL","faster-whisper":"faster_whisper","sounddevice":"sounddevice"}
    out={}
    for package,module in pairs.items():
        try: version=importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:version=None
        try: discoverable=importlib.util.find_spec(module) is not None
        except (ImportError,ValueError,AttributeError):discoverable=False
        out[package]={"metadata_version":version,"module_discoverable":discoverable}
    return out

def worker():
    # Isolated test child only: retain actual proxy behavior for every other
    # hostname. Existing explicit no-proxy production adapters unchanged.
    original=urllib.request.proxy_bypass
    urllib.request.proxy_bypass=scoped_bypass(original)
    try:
        suite=unittest.defaultTestLoader.discover(str(ROOT),pattern="test_*.py",top_level_dir=str(ROOT))
        discovered=suite.countTestCases()
        result=unittest.TextTestRunner(stream=sys.stderr,verbosity=1,resultclass=CountResult).run(suite)
        print(json.dumps(result.report(discovered),ensure_ascii=True))
        return 0 if result.wasSuccessful() else 1
    finally:
        urllib.request.proxy_bypass=original

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-only",action="store_true",help="Explicitly omit Node synthetic UI tests")
    parser.add_argument("--preflight",action="store_true",help="Only report dependency/platform availability; do not test")
    parser.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.worker:return worker()
    node=shutil.which("node")
    report={"python_version":sys.version.split()[0],"platform":sys.platform,
            "ambient_proxy_configured":bool(urllib.request.getproxies()),
            "proxy_policy":"exact loopback bypass in isolated Python test worker; other hosts unchanged",
            "dependencies":dependencies(),"node_available_on_path":bool(node),
            "native_validation":"not performed","real_model_or_provider_validation":"not performed"}
    if args.preflight:
        report.update(python={"status":"not_run"},synthetic_ui={"status":"not_run"})
        print(json.dumps(report,indent=2,ensure_ascii=True));return 0
    # No environment mutation or proxy value logging; child inherits policy.
    proc=subprocess.run([sys.executable,"-B",str(ROOT / "run_offline_tests.py"),"--worker"],cwd=ROOT,stdout=subprocess.PIPE,text=True,encoding="utf-8",errors="replace")
    # Some legacy tests print to stdout. The final line alone is runner JSON.
    try:python=json.loads(proc.stdout.splitlines()[-1])
    except (IndexError,json.JSONDecodeError):python={"ok":False,"runner_error":"missing valid test summary"}
    ui={"status":"not_requested" if args.python_only else "unavailable","checks":None}
    ui_ok=args.python_only
    if not args.python_only and node:
        try:
            run=subprocess.run([node,"ui_state_check.js"],cwd=ROOT,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=120)
            checks=json.loads(run.stdout)
            if not isinstance(checks,dict) or not checks:raise ValueError("empty/non-object UI summary")
            ui_ok=run.returncode==0 and all(v=="pass" for v in checks.values())
            ui={"status":"pass" if ui_ok else "fail","checks":len(checks),"passed":sum(v=="pass" for v in checks.values()),"exit_code":run.returncode}
        except (OSError,ValueError,subprocess.TimeoutExpired):ui={"status":"fail","checks":None,"error":"UI runner unavailable or invalid output"}
    report.update(python=python,synthetic_ui=ui)
    print(json.dumps(report,indent=2,ensure_ascii=True))
    return 0 if proc.returncode==0 and python.get("ok") and ui_ok else 1

if __name__=="__main__":
    raise SystemExit(main())
