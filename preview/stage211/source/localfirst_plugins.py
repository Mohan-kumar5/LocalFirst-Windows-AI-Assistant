"""Fixed local tool capabilities and explicit, session-only enable switches.

This is not a marketplace installer, script executor, MCP client, provider
login or new permission grant. Existing tool-level guards still apply.
"""
from dataclasses import dataclass
from threading import RLock
from localfirst_policy import PolicyError
from localfirst_pdf import pdf_available

@dataclass(frozen=True)
class Capability:
    id: str
    label: str
    category: str
    commands: tuple[str,...]
    scope: str
    approval: str
    platform: str="any"
    actions: tuple[str,...]=()

BUILTINS=(
    Capability("calculator","Calculator","Analysis",("/calc","/convert","/power3"),"Bounded arithmetic, unit conversion and balanced three-phase calculation; no files or network","Explicit request"),
    Capability("docx-preview","Word document body preview","Files",("/docx",),"Selected project .docx; bounded plain paragraphs; no active content or network","Explicit request"),
    Capability("pdf-preview","PDF text preview (POSIX only)","Files",("/pdf",),"Selected project .pdf; POSIX only; tested parser and process resource limits required; no rendering or OCR","Explicit request","pdf"),
    Capability("pptx-preview","PowerPoint slide text preview","Files",("/pptx",),"Selected project .pptx; bounded stored shape text, not rendered slides; no network","Explicit request"),
    Capability("xlsx-preview","Excel workbook preview","Files",("/xlsx",),"Selected project .xlsx; bounded visible stored cells only; no formulas or network","Explicit request"),
    Capability("documents","Project documents","Files",("/find","/read","/ask","/code-map","/code-snapshot","/code-preview","/code-review","/excerptreview"),"Selected project UTF-8 documents; explicitly selected Python/MATLAB/Verilog/C/C++ code snapshot, exact edit preview and local explanation (no writes); Python-only symbol map; selected document excerpt question, local only","Explicit request"),
    Capability("verification","Data verification","Analysis",("/verify","/csv-summary","/csv-thd","/ocr-thd","/csv-wavepower","/csv-waveharmonics","/csv-apfcompare","/csv-waveevents","/csv-sequences","/csv-powerabc","/csv-haar","/csv-dcenergy"),"Sampled signed V/I energy, Haar change candidates; local calculations, ABC waveform power and inferred neutral RMS, ABC voltage sequences, voltage event analysis, paired APF simulation comparison, selected CSV sample summary, limited-order current THD and scoped CSV/JSON reads; no writes","Explicit request"),
    Capability("rc-simulation","RC simulation","Engineering",("/simulate",),"Bounded ideal RC numerical simulation; no external simulator","Explicit request"),
    Capability("github-public","Public GitHub repository metadata","Coding",("/github",),"Only typed public owner/repo sent to api.github.com; no credentials, files or writes","Explicit public repository request"),
    Capability("crossref-public","Crossref DOI metadata","Research",("/doi",),"Only typed public DOI sent to api.crossref.org; no credentials, files, history or full text","Explicit public DOI request"),
    Capability("public-research","Public research","Research",("/web","/source"),"Public query links or supported public documentation URLs; no private files","Explicit URL request or user follows link"),
    Capability("notes","Project note creator","Files",("/note",),"New note only in selected project; no overwrite","Review exact action and approve once",actions=("new_note",)),
    Capability("app-launcher","Windows app launcher","Desktop",("/open",),"Only allowlisted Notepad/Calculator launch; no desktop input","Review exact action and approve once","windows",("open_app",)),
)
# Roadmap categories only; no actual endpoint, install, executable or grant.
PLANNED=(
    ("pdf","Advanced PDF review and OCR","Files"),("office","Word, Excel and PowerPoint","Files"),
    ("drive","Cloud file connectors","Cloud"),("github","Authorized GitHub repository access","Coding"),
    ("code-sandbox","Isolated code execution","Coding"),("email","Email connectors","Productivity"),
    ("calendar","Calendar and scheduling","Productivity"),("tasks","Tasks and notes services","Productivity"),
    ("web-search","Source-checked web research","Research"),("math-sim","MATLAB/Simulink and other simulators","Engineering"),
    ("desktop-control","Scoped desktop computer use","Desktop"),("mcp","Reviewed MCP tool connectors","Connectors"),
    ("design","Design and diagrams","Creative"),("media","Media creation and transcription tools","Creative"),
    ("knowledge","Search and knowledge integrations","Research"),("travel","Travel and local services","Productivity"),
    ("team-chat","Team chat and collaboration","Communication"),("meetings","Meeting notes and conferencing","Communication"),
    ("contacts-crm","Contacts and relationship records","Productivity"),("maps","Maps, routes and places","Travel"),
    ("shopping","Product search and shopping lists","Everyday"),("food","Food search and meal planning","Everyday"),
    ("health-fitness","Personal health and fitness records","Everyday"),("budget","Personal budget and expense analysis","Finance"),
    ("translation","Translation and language learning","Education"),("study","Study, tutoring and practice","Education"),
    ("media-library","Authorized media library discovery and playback","Creative"),("workflows","Reviewed workflow and skill bundles","Productivity"),
)
BY_ID={p.id:p for p in BUILTINS}
BY_COMMAND={cmd:p for p in BUILTINS for cmd in p.commands}
BY_ACTION={action:p for p in BUILTINS for action in p.actions}

class PluginRegistry:
    def __init__(self):
        self._lock=RLock()
        self._enabled={p.id:True for p in BUILTINS}
        self._revision=0
        self._epochs={p.id:0 for p in BUILTINS}
    def snapshot(self,*,windows=False,stopped=False):
        with self._lock:
            entries=[]
            for p in BUILTINS:
                available=(windows if p.platform=="windows" else (not windows and pdf_available()) if p.platform=="pdf" else True)
                enabled=self._enabled[p.id]
                entries.append(dict(id=p.id,label=p.label,category=p.category,kind="builtin",version=1,
                    source="LocalFirst bundled code",commands=list(p.commands),scope=p.scope,approval=p.approval,
                    enabled=enabled,configurable=True,state="paused" if stopped or not enabled else "available" if available else "unavailable"))
            for id,label,category in PLANNED:
                entries.append(dict(id=id,label=label,category=category,kind="planned",version=None,source="Not integrated",
                    commands=[],scope="No access granted",approval="Connection and permission required",enabled=False,configurable=False,state="planned"))
            return dict(schema=1,revision=self._revision,scope="Server-session tool switches; reset on restart; no third-party code or accounts",
                        plugins=entries)
    def configure(self,id,enabled,revision):
        if type(id) is not str or id not in BY_ID or type(enabled) is not bool or type(revision) is not int:
            raise PolicyError("Only known built-in plugins can be enabled or disabled")
        with self._lock:
            if revision!=self._revision:
                raise PolicyError("Plugin settings changed; refresh and review")
            if self._enabled[id]==enabled:return False
            self._enabled[id]=enabled
            self._revision+=1
            self._epochs[id]+=1
            return True
    def acquire(self,command):
        p=BY_COMMAND.get(command)
        if p is None:return None
        with self._lock:
            if not self._enabled[p.id]:raise PolicyError("Plugin disabled: "+p.label)
            return (p.id,self._epochs[p.id])
    def current(self,lease):
        if lease is None:return True
        id,epoch=lease
        with self._lock:return self._enabled[id] and self._epochs[id]==epoch
    def require_action(self,action):
        p=BY_ACTION.get(action)
        if p is None:raise PolicyError("Unknown plugin action")
        with self._lock:
            if not self._enabled[p.id]:raise PolicyError("Plugin disabled: "+p.label)
    def agent_snapshot(self,catalog):
        # Specialist labels must not suggest their disabled tools still run.
        for a in catalog["agents"]:
            cmd=a.get("template","").strip().split(" ",1)[0]
            p=BY_COMMAND.get(cmd)
            if p is not None:
                with self._lock:
                    if not self._enabled[p.id]:
                        a.update(enabled=False,state="paused",detail="Plugin disabled: "+p.label)
        return catalog
