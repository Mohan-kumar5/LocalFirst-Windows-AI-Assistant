"""Original official OpenAI issuer discovery/JWKS transport candidate.

Only two fixed public unauthenticated GETs. No tokens, query parameters,
redirects, proxy, automatic retry, caching, or live account route.
"""
from localfirst_siwc_response import read_bounded_response
import http.client
import re
import socket
import ssl
import threading
import time
from localfirst_siwc import AUTHORIZE,TOKEN_ENDPOINT,ExchangeCandidate
from localfirst_siwc_identity import ISSUER,JWKS_URI,IdentityError,_json_object,_dependencies,verify_identity,verify_access_binding

HOST='auth.openai.com'
DISCOVERY_PATH='/.well-known/openid-configuration'
JWKS_PATH='/.well-known/jwks.json'
REVOCATION=ISSUER+'/api/accounts/oauth/revoke'
DISCOVERY_CAP=65536
JWKS_CAP=262144

def _validate_discovery(raw):
    d=_json_object(raw,DISCOVERY_CAP)
    expected={'issuer':ISSUER,'jwks_uri':JWKS_URI,'authorization_endpoint':AUTHORIZE,
              'token_endpoint':TOKEN_ENDPOINT,'revocation_endpoint':REVOCATION}
    if any(d.get(k)!=v for k,v in expected.items()):
        raise IdentityError('Official issuer discovery endpoints changed; review required')
    requirements={'response_types_supported':'code','code_challenge_methods_supported':'S256',
                  'grant_types_supported':'authorization_code','id_token_signing_alg_values_supported':'RS256',
                  'token_endpoint_auth_methods_supported':'none'}
    for field,value in requirements.items():
        values=d.get(field)
        if type(values) is not list or not 1<=len(values)<=64 or any(type(x) is not str or not 0<len(x)<=128 for x in values) or value not in values:
            raise IdentityError('Official issuer discovery capabilities changed; review required')
    return True

class ExactIssuerMetadataTransport:
    """Direct TLS transport with total bounded deadline for two fixed paths."""
    def __init__(self,*,_connection_factory=http.client.HTTPSConnection,_clock=time.monotonic):
        self._connection_factory=_connection_factory;self._clock=_clock
    def _get(self,path,cap,deadline):
        if (path,cap) not in ((DISCOVERY_PATH,DISCOVERY_CAP),(JWKS_PATH,JWKS_CAP)):
            raise IdentityError('Official issuer path refused')
        conn=None;timer=None;peer=None;res=None;expired=threading.Event()
        def remaining():
            left=deadline-self._clock()
            if expired.is_set() or left<=0:raise IdentityError('Issuer metadata deadline exceeded')
            return left
        def abort():
            expired.set()
            try:
                s=peer or (conn.sock if conn is not None else None)
                if s is not None:s.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        try:
            ctx=ssl.create_default_context()
            if ctx.check_hostname is not True or ctx.verify_mode!=ssl.CERT_REQUIRED:
                raise IdentityError('Issuer TLS verification unavailable')
            conn=self._connection_factory(HOST,443,timeout=remaining(),context=ctx)
            timer=threading.Timer(remaining(),abort);timer.daemon=True;timer.start()
            conn.connect();peer=conn.sock
            if peer is None:raise IdentityError('Issuer TLS socket unavailable')
            peer.settimeout(remaining());conn.auto_open=0
            # No URL supplied by a token or discovery field. No credentials,
            # authorization header, cookie, client ID or subject transmitted.
            conn.request('GET',path,headers={'Accept':'application/json','Accept-Encoding':'identity','Connection':'close'})
            peer.settimeout(remaining());res=conn.getresponse();remaining()
            if type(res.status) is not int or res.status!=200:
                raise IdentityError('Issuer metadata HTTP response refused')
            lengths=res.headers.get_all('Content-Length') or []
            transfers=res.headers.get_all('Transfer-Encoding') or []
            if transfers and (transfers!=['chunked'] or lengths):raise IdentityError('Ambiguous issuer metadata framing')
            if lengths and (len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,9}',lengths[0]) or int(lengths[0])>cap):
                raise IdentityError('Issuer metadata size refused')
            enc=res.headers.get_all('Content-Encoding') or []
            if enc and enc!=['identity']:raise IdentityError('Issuer metadata encoding refused')
            types=res.headers.get_all('Content-Type') or []
            if len(types)!=1 or not re.fullmatch(r'application/json(?:\s*;\s*charset\s*=\s*"?utf-8"?)?',types[0],re.I):
                raise IdentityError('Issuer metadata media type refused')
            data=read_bounded_response(res,peer,remaining,cap,lengths,IdentityError,'Issuer metadata size refused','Issuer metadata incomplete')
            return bytes(data)
        except IdentityError:raise
        except Exception:raise IdentityError('Issuer metadata transport unavailable') from None
        finally:
            if timer:timer.cancel()
            if res is not None:
                try:res.close()
                except Exception:pass
            if conn is not None:
                try:conn.close()
                except Exception:pass
    def fetch(self):
        deadline=self._clock()+10
        _validate_discovery(self._get(DISCOVERY_PATH,DISCOVERY_CAP,deadline))
        jwks=self._get(JWKS_PATH,JWKS_CAP,deadline)
        d=_json_object(jwks,JWKS_CAP);keys=d.get('keys')
        if not isinstance(keys,list) or not 1<=len(keys)<=64 or any(not isinstance(k,dict) for k in keys):
            raise IdentityError('Invalid issuer signing key set')
        return jwks

class SelectedIssuerVerifier:
    """Backend selected-registration candidate; not an OAuth or user-facing route.

    Explicit caller consent and exact selected slot/client are mandatory.
    The public verifier additionally binds nonce, signed subject, claims and
    token-response granted scope; stable account selection is caller's lease.
    No second fetch on unknown kid or verification failure.
    """
    def __init__(self,slot,client_id,*,confirmed,transport=None):
        if (confirmed is not True or type(slot) is not int or not 1<=slot<=5 or type(client_id) is not str
                or not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{1,240}',client_id)):
            raise IdentityError('Explicit selected registration required')
        self._slot=slot;self._client=client_id
        self._transport=transport if transport is not None else ExactIssuerMetadataTransport()
    def __call__(self,candidate,id_token,*,granted_scope,expected_subject=None):
        if (type(candidate) is not ExchangeCandidate or candidate.slot!=self._slot or candidate.client_id!=self._client
                or not isinstance(id_token,str) or not 0<len(id_token)<=65536
                or not isinstance(granted_scope,str) or len(granted_scope)>4096
                or (candidate.returning and (not isinstance(expected_subject,str) or not expected_subject))
                or (not candidate.returning and expected_subject is not None)):
            raise IdentityError('Selected registration verification refused')
        _dependencies() # no metadata traffic if reviewed libraries missing
        raw=self._transport.fetch()
        return verify_identity(candidate,id_token,issuer_jwks_json=raw,granted_scope=granted_scope,expected_subject=expected_subject)

    def verify_grant(self,candidate,tokens,*,expected_subject=None,now):
        # Shared fresh trusted key set for BOTH signatures; no extra request.
        from dataclasses import replace
        from localfirst_siwc_vault import TokenBundle
        if (type(candidate) is not ExchangeCandidate or candidate.slot!=self._slot
                or candidate.client_id!=self._client or type(tokens) is not TokenBundle):
            raise IdentityError('Selected grant verification refused')
        _dependencies()
        raw=self._transport.fetch()
        identity=verify_identity(candidate,tokens.id_token,issuer_jwks_json=raw,
            granted_scope=tokens.granted_scope,expected_subject=expected_subject)
        expiry=verify_access_binding(tokens.access_token,raw,client_id=candidate.client_id,
            subject=identity.subject,granted_scope=tokens.granted_scope,saved_at=tokens.saved_at,
            expires_at=tokens.access_expires_at,now=now)
        return identity,replace(tokens,access_expires_at=expiry)
