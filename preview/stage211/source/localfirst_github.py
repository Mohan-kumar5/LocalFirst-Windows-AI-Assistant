"""One explicit public GitHub repository metadata read; no accounts or writes."""
import collections
import http.client
import json
import re
import ssl
import os
from pathlib import Path
import subprocess
import threading
import time
from localfirst_policy import PolicyError

HOST = "api.github.com"
LIMIT = 128 * 1024
HEADERS = {"Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2026-03-10",
           "User-Agent": "LocalFirst-Public-Repo-Preview",
           "Accept-Encoding": "identity"}

def slug(arg):
    s=arg.strip()
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}",s):
        raise PolicyError("Use /github owner/repo for a public repository only")
    if s.split("/")[1] in (".",".."):
        raise PolicyError("Invalid repository name")
    return s

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("Duplicate response field")
        result[k]=v
    return result

def parse_public_metadata(body, repo):
    if not isinstance(body,bytes) or len(body)>LIMIT:
        raise PolicyError("GitHub response exceeds local preview limit")
    try:
        data=json.loads(body.decode("utf-8"),object_pairs_hook=unique)
        if (not isinstance(data,dict) or data.get("private") is not False or
            data.get("visibility")!="public" or not isinstance(data.get("full_name"),str) or
            data["full_name"].casefold()!=repo.casefold()):
            raise ValueError()
        facts=[]
        for field,label in (("stargazers_count","Stars"),("forks_count","Forks"),
                            ("open_issues_count","Open issues and pull requests")):
            val=data[field]
            if type(val) is not int or not 0<=val<=10**12:raise ValueError()
            facts.append(f"{label}: {val}")
        for field,label in (("archived","Archived"),("fork","Fork")):
            if type(data[field]) is not bool:raise ValueError()
            facts.append(f"{label}: {'yes' if data[field] else 'no'}")
        license_info=data.get("license")
        spdx=license_info.get("spdx_id") if isinstance(license_info,dict) else None
        if isinstance(spdx,str) and re.fullmatch(r"[A-Za-z0-9.+-]{1,60}",spdx):
            facts.append("Reported license identifier: "+spdx)
        else:facts.append("Reported license identifier: unavailable")
        lang=data.get("language")
        if isinstance(lang,str) and re.fullmatch(r"[A-Za-z0-9 +#._-]{1,40}",lang):
            facts.append("Primary language: "+lang)
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise PolicyError("GitHub response did not verify as the requested public repository")
    # No description, README, arbitrary links, owner details or instructions.
    return "Public GitHub metadata: "+repo+"\n"+"\n".join(facts)+"\nMetadata only; no code, tests or license review performed."

class PublicGitHub:
    def __init__(self):
        self.lock=threading.Lock()
        self.requests=collections.deque()
        self.blocked_until=0.0

    def fetch(self,arg,*,should_continue=lambda:True):
        repo=slug(arg)
        if not self.lock.acquire(blocking=False):
            raise PolicyError("Another public repository request is running")
        conn=None
        try:
            if not should_continue():raise PolicyError("GitHub preview stopped")
            now=time.monotonic()
            while self.requests and now-self.requests[0]>=3600:self.requests.popleft()
            if now<self.blocked_until or len(self.requests)>=60:
                raise PolicyError("Public GitHub requests paused for rate limits; try later")
            if self.requests and now-self.requests[-1]<2:
                raise PolicyError("Wait before another public GitHub request")
            self.requests.append(now)
            # No auth, environment proxy, redirect, cookies or user-defined URL.
            conn=http.client.HTTPSConnection(HOST,timeout=8,context=ssl.create_default_context())
            if not should_continue():raise PolicyError("GitHub preview stopped")
            conn.request("GET","/repos/"+repo,headers=HEADERS.copy())
            response=conn.getresponse()
            if response.status in (403,429) or response.getheader("X-RateLimit-Remaining")=="0":
                delay=3600
                retry=response.getheader("Retry-After","")
                reset=response.getheader("X-RateLimit-Reset","")
                if re.fullmatch(r"[0-9]{1,12}",retry):delay=max(delay,int(retry))
                if re.fullmatch(r"[0-9]{1,12}",reset):delay=max(delay,int(reset)-time.time())
                self.blocked_until=time.monotonic()+delay
            if response.status in (403,429):raise PolicyError("GitHub refused the request or rate limit reached; paused, no retry")
            if response.status!=200:
                raise PolicyError("Public repository unavailable; no redirect, sign-in or retry")
            if not should_continue():raise PolicyError("GitHub preview stopped")
            if (response.getheader("Content-Type","").split(";")[0].strip().lower() not in
                ("application/json","application/vnd.github+json") or
                response.getheader("Content-Encoding","identity").lower()!="identity"):
                raise PolicyError("Unsupported GitHub response")
            body=response.read(LIMIT+1)
            if not should_continue():raise PolicyError("GitHub preview stopped")
            return parse_public_metadata(body,repo)
        except (OSError,http.client.HTTPException,ssl.SSLError):
            raise PolicyError("Public GitHub connection unavailable; no retry")
        finally:
            try:
                if conn is not None:conn.close()
            finally:self.lock.release()

class AuthorizedGitHub:
    """Manual, one-repository metadata read via machine-installed official gh.

    No credentials are read by Hover; no environment-token fallback, sign-in,
    account switching, model context, arbitrary command, write or retry.
    """
    def __init__(self):
        self.lock=threading.Lock()
        self.last_started=-float("inf")
        self.blocked=False

    @staticmethod
    def executable():
        if os.name!="nt":
            raise PolicyError("Authorized GitHub preview requires Windows and the official GitHub CLI.")
        root=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))
        path=root/"GitHub CLI"/"gh.exe"
        if not root.is_absolute() or not path.is_file() or path.resolve()!=path:
            raise PolicyError("Install the official GitHub CLI in Program Files and sign in yourself before using this preview.")
        return str(path)

    @staticmethod
    def environment():
        # Only ordinary OS/profile settings needed by the installed CLI.
        # Never inherit GH_TOKEN, GITHUB_TOKEN, proxy/debug or config overrides.
        keys={"SYSTEMROOT","WINDIR","PROGRAMFILES","PROGRAMFILES(X86)","USERPROFILE","HOME",
              "APPDATA","LOCALAPPDATA","TEMP","TMP","HOMEDRIVE","HOMEPATH","SYSTEMDRIVE"}
        env={k:v for k,v in os.environ.items() if k.upper() in keys}
        env.update(GH_PROMPT_DISABLED="1",GH_NO_UPDATE_NOTIFIER="1",
                   GH_NO_EXTENSION_UPDATE_NOTIFIER="1",NO_COLOR="1")
        return env

    def fetch(self,arg,*,should_continue=lambda:True):
        try:repo=slug(arg)
        except PolicyError:raise PolicyError("Enter one valid repository owner/name.") from None
        if not self.lock.acquire(blocking=False):
            raise PolicyError("An authorized GitHub preview is still running.")
        release=True
        try:
            if not should_continue():raise PolicyError("GitHub preview stopped.")
            if self.blocked:raise PolicyError("GitHub preview paused after a failed request; review your CLI connection before restarting Hover.")
            now=time.monotonic()
            if now-self.last_started<5:raise PolicyError("Wait before another GitHub preview.")
            cli=self.executable()
            # Fixed output projection excludes descriptions, URLs, identities,
            # issue text, source contents and credentials from the response.
            query="{full_name,private,visibility,stargazers_count,forks_count,open_issues_count,archived,fork,license:{spdx_id:.license.spdx_id},language}"
            if not should_continue():raise PolicyError("GitHub preview stopped.")
            self.last_started=now
            p=subprocess.Popen([cli,"api","--hostname","github.com","--method","GET",
                "repos/"+repo,"--jq",query],shell=False,stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=self.environment(),
                cwd=str(Path(cli).parent),
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0)
            try:
                output,_=p.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                self.blocked=True
                # Do not kill a CLI potentially updating its own auth state.
                # Wait/reap in the background, holding the single-flight lock.
                def reap():
                    try:p.communicate()
                    finally:self.lock.release()
                threading.Thread(target=reap,daemon=True).start()
                release=False
                raise PolicyError("GitHub CLI has not finished; preview paused. No retry or account switch.")
            if p.returncode!=0:
                self.blocked=True
                raise PolicyError("GitHub CLI did not complete the authorized read. Check your own CLI sign-in and repository access; no retry.")
            if not should_continue():raise PolicyError("GitHub preview stopped; result discarded.")
            return parse_authorized_metadata(output,repo)
        except OSError:
            self.blocked=True
            raise PolicyError("Official GitHub CLI could not run; no retry.") from None
        finally:
            if release:self.lock.release()


def parse_authorized_metadata(body, repo):
    if not isinstance(body,bytes) or len(body)>LIMIT:
        raise PolicyError("GitHub response exceeds preview limit.")
    try:
        data=json.loads(body.decode("utf-8"),object_pairs_hook=unique)
        if not isinstance(data,dict) or type(data.get("private")) is not bool:
            raise ValueError()
        visibility=data.get("visibility")
        if visibility not in ("public","private","internal") or data["private"]!=(visibility!="public"):
            raise ValueError()
        # Reuse strict identity/count/field validation, with display separated.
        verified={**data,"private":False,"visibility":"public"}
        result=parse_public_metadata(json.dumps(verified).encode(),repo)
    except (ValueError,TypeError,UnicodeError,RecursionError):
        raise PolicyError("GitHub did not verify the requested repository.") from None
    return result.replace("Public GitHub metadata:",f"Authorized GitHub metadata ({visibility}):",1)
