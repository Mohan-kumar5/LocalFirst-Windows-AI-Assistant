"""Explicit agent/profile catalog and local in-memory preference settings.

Definitions describe actual existing tool routes or clearly unavailable future
connectors. A preference is never credential storage, account failover, consent,
or authorization to call a provider. No automatic multi-agent execution.
"""
from threading import RLock
from localfirst_policy import PolicyError

# Manual, unconnected preference slots only: 5 each for the first three,
# 3 each for Antigravity and Copilot, and one for the other providers. No account isolation or
# credential/entitlement switching is implemented.
PROVIDERS = (
    ("claude", "Claude / Anthropic", 5),
    ("gpt", "GPT / OpenAI", 5),
    ("gemini", "Gemini / Google", 5),
    ("groq", "Groq", 1),
    ("openrouter", "OpenRouter", 1),
    ("mistral", "Mistral", 1),
    ("deepseek", "DeepSeek", 1),
    ("kimi", "Kimi / Moonshot", 1),
    ("antigravity", "Google Antigravity", 3),
    ("copilot", "GitHub Copilot", 3),
)
# Each specialist has a distinct existing function. Templates are editable,
# never automatically sent or executed. "preview" for local vision is separate.
SPECIALISTS = (
    ("calculator","Calculation","Local bounded arithmetic","/calc ","offline","always"),
    ("find","Document finder","Search scoped project files","/find ","offline","always"),
    ("reader","Document reader","Read a scoped UTF-8 project file","/read ","offline","always"),
    ("grounded","Document Q&A","Find project evidence; local model if available","/ask ","auto","always"),
    ("verify","Verification","Read-only checks against exact expectations",'/verify [{"check":"calc","expression":"17*23","equals":391}]',"offline","always"),
    ("csv","CSV analyst","Verify CSV rows and aggregates; edit sample",'/verify [{"check":"csv_rows","file":"results.csv","equals":200}]',"offline","always"),
    ("source","Public source reader","Read supported public documentation URL","/source ","offline","always"),
    ("research","Research handoff","Prepare public search links, not automated research","/web ","offline","always"),
    ("note","Note drafter","Propose new project note; approval required","/note Title | ","offline","always"),
    ("launch","App launcher","Propose allowlisted app launch; approval required","/open calculator","offline","windows"),
    ("screen","Hover screen Q&A","Local analysis of explicitly shared screen","/screen ","local","vision"),
    ("show","Hover visual guidance","Predict target location in live preview","/show ","local","vision"),
    ("local-chat","Local model chat","Local installed model text generation","","local","local"),
)
PROVIDER_DETAILS={
    "antigravity":"Manual preference only. ACP v1 offline protocol fixture; real CLI, sign-in, free allowance and account isolation unverified. No provider requests.",
    "copilot":"Three manual preference slots only. Official Copilot SDK per-session authorization and eligible allowance unverified; no ambient login fallback, tools or provider requests.",
}
DEFAULT_PREFERENCES=("claude","gpt","gemini","seyvi","free-gateway")
AGENT_IDS=frozenset([p[0] for p in PROVIDERS]+[s[0] for s in SPECIALISTS]+["seyvi","free-gateway"])

class AgentRegistry:
    def __init__(self):
        self._lock=RLock()
        self._preferences=DEFAULT_PREFERENCES
        self._profiles={p[0]:1 for p in PROVIDERS}
        self._limits={p[0]:p[2] for p in PROVIDERS}

    def configure(self,preferences,profiles):
        """Validate the entire preference update before applying it atomically."""
        if (type(preferences) is not list or not 1<=len(preferences)<=5 or
            any(type(x) is not str or x not in AGENT_IDS for x in preferences) or
            len(set(preferences))!=len(preferences)):
            raise PolicyError("Choose 1–5 distinct known agents")
        if type(profiles) is not dict or set(profiles)!=set(self._limits):
            raise PolicyError("Select one profile slot per provider; refresh the catalog if it changed")
        for provider,slot in profiles.items():
            if type(slot) is not int or not 1<=slot<=self._limits[provider]:
                raise PolicyError("Invalid profile slot")
        with self._lock:
            self._preferences=tuple(preferences)
            self._profiles=dict(profiles)
        # Profile slots do not have credentials and cannot change any model route.
        return {"ok":True,"text":"Local session preferences updated; no provider sign-in or request performed."}

    def snapshot(self,models,*,windows=False,stopped=False):
        with self._lock:
            preferences=list(self._preferences)
            selected=dict(self._profiles)
        providers=[];agents=[]
        for key,name,count in PROVIDERS:
            # Official integrations are not connected. No browser auto-login.
            providers.append({"id":key,"label":name,"slots":[{"slot":i,"state":"unconnected"}
                for i in range(1,count+1)],"selected_slot":selected[key],"state":"unconnected"})
            agents.append({"id":key,"label":name,"kind":"provider","state":"unconnected",
                 "detail":PROVIDER_DETAILS.get(key,"Official account integration pending; no microphone, files or prompts sent."),
                 "provider":key,"enabled":False})
        agents.append({"id":"seyvi","label":"Hover / Our AI","kind":"local","state":"paused" if stopped else "available",
              "detail":"Local-first tools; installed local model when available. Never sends to gateway.",
              "enabled":not stopped,"mode":"auto","template":"","remote_allowed":False})
        ready=bool(models.get("gateway_configured")) and models.get("gateway_ready",True) is not False
        agents.append({"id":"free-gateway","label":"Authorized free gateway","kind":"gateway",
              "state":"paused" if stopped else "configured" if ready else "unavailable",
              "detail":"Existing scoped maus-free route, per-message remote consent; not live provider proof.",
              "enabled":ready and not stopped,"mode":"gateway","template":""})
        for key,label,detail,template,mode,requires in SPECIALISTS:
            allowed=(requires=="always" or (requires=="windows" and windows) or
                 (requires=="vision" and models.get("vision_available")) or
                 (requires=="local" and models.get("local_available")))
            agents.append({"id":key,"label":label,"kind":"specialist",
                "state":"paused" if stopped else "available" if allowed else "unavailable",
                "detail":detail,"enabled":bool(allowed and not stopped),"mode":mode,"template":template})
        return {"schema":1,"scope":"Server-session preferences only; no connected external accounts",
                "preferences":preferences,"providers":providers,"agents":agents}
