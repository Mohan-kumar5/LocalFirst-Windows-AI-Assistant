"""Trusted pending-attempt Windows system-browser handoff; no renderer URL."""
import os,re,hmac
from urllib.parse import urlsplit,parse_qsl
from localfirst_siwc import AUTHORIZE,RESOURCE,SCOPES,APP_NAME,_host_id,_client_id
from localfirst_siwc_profiles import PendingSelection,ProfileFlowError

def _exact_authorization(start,listener,host,issued):
    # Start is generated in trusted backend; compare the complete string with
    # the listener-owned attempt before examining its fixed contract.
    if (type(start) is not PendingSelection or start.slot!=listener.start.slot
            or start.redirect_uri!=listener.start.redirect_uri
            or type(start.authorization_url) is not str
            or not 0<len(start.authorization_url)<=8192
            or not start.authorization_url.isascii()
            or not hmac.compare_digest(start.authorization_url,listener.start.authorization_url)):
        raise ProfileFlowError('Selected authorization handoff refused')
    url=start.authorization_url
    if any(ord(c)<33 or ord(c)>126 for c in url) or re.search(r'%(?![0-9A-Fa-f]{2})',url):
        raise ProfileFlowError('Authorization URI refused')
    try:
        u=urlsplit(url)
        if (u.scheme,u.netloc,u.path,u.fragment)!=('https','auth.openai.com','/api/accounts/authorize','') or not url.startswith(AUTHORIZE+'?'):
            raise ValueError()
        pairs=parse_qsl(u.query,strict_parsing=True,max_num_fields=11,encoding='utf-8',errors='strict')
        q=dict(pairs)
        expected={'client_id','ext_agent_host_id','response_type','redirect_uri','scope','resource','state','nonce','code_challenge_method','code_challenge'}
        if issued is None:expected.add('agent_name_hint')
        if len(pairs)!=len(q) or set(q)!=expected:raise ValueError()
        if (q['client_id']!=(issued or 'dynamic_agent_client') or (issued is not None and not _client_id(issued))
                or (issued is None and q['agent_name_hint']!=APP_NAME)
                or q['ext_agent_host_id']!=_host_id(host)
                or q['response_type']!='code' or q['scope']!=SCOPES or q['resource']!=RESOURCE
                or q['redirect_uri']!=start.redirect_uri or q['code_challenge_method']!='S256'
                or any(not re.fullmatch(r'[A-Za-z0-9_-]{43}',q[k]) for k in ('state','nonce','code_challenge'))):
            raise ValueError()
        redirect=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{3,4})/auth/callback',start.redirect_uri)
        if not redirect or not 1024<=int(redirect[1])<=65535 or int(redirect[1])!=listener._server.server_port:
            raise ValueError()
    except (ValueError,UnicodeError,TypeError,KeyError):
        raise ProfileFlowError('Authorization URI refused') from None
    return url

def _windows_system_open(url):
    # os.startfile calls the Windows ShellExecute default association.
    # Never invoke cmd/powershell or pass a generic external URL.
    if type(url) is not str or not url.startswith(AUTHORIZE+'?') or not url.isascii() or any(ord(c)<33 or ord(c)>126 for c in url) or '#' in url:
        raise ProfileFlowError('System browser URL refused')
    if os.name!='nt' or not callable(getattr(os,'startfile',None)):
        raise ProfileFlowError('Windows system browser unavailable')
    try:os.startfile(url,'open')
    except Exception:raise ProfileFlowError('System browser launch request refused') from None
    return True # request submitted, not independent browser-open proof

def handoff_selected(flow,start,*,confirmed,plan_permission_confirmed,opener,active=lambda:True):
    if confirmed is not True or plan_permission_confirmed is not True or not callable(opener) or not callable(active):
        raise ProfileFlowError('Explicit selected browser consent required')
    inner=flow._flow
    with inner._lock:
        p=inner._pending
        if (p is None or inner._busy or type(start) is not PendingSelection or start.slot!=p[0]
                or inner._epoch!=p[-1] or flow._handoff_epoch==p[-1]
                or p[2].status()!='waiting' or not inner._attempts.is_pending(p[0]) or not active()
                or inner._vault.load_registration(p[0])!=p[1]):
            raise ProfileFlowError('Selected browser attempt stale or cancelled')
        issued=p[1].client_id if p[1] else inner._issued(p[0])
        url=_exact_authorization(start,p[2],inner._enrollment.host(),issued)
        # Mark consumed before calling OS. A failed or uncertain opener cannot
        # be retried with the same attempt. Stop cannot retract an OS request
        # already passed to the native opener.
        flow._handoff_epoch=p[-1]
        try:
            if not active() or opener(url) is not True:
                raise ProfileFlowError('System browser launch request refused')
        except Exception:
            inner.cancel()
            raise ProfileFlowError('System browser launch request refused') from None
        return 'browser_launch_requested'
