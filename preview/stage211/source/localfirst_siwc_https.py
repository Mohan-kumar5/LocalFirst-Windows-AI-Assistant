"""Exact endpoint HTTPS transport candidate, not enabled by Hover runtime.

No generic URL or credential store. No redirects, proxy, token logging or retry.
The public exchange_live gate remains disabled until reviewed native storage,
identity dependencies, user authorization, and end-to-end review are ready.
Tests inject a fake HTTPSConnection; no real provider traffic is performed.
"""
from localfirst_siwc_response import read_bounded_response
import http.client
import re
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl
from localfirst_siwc import TOKEN_ENDPOINT,RESOURCE
from localfirst_siwc_exchange import ExchangeRequest,ExchangeResponse,ExchangeError

HOST='auth.openai.com'
PATH='/api/accounts/oauth/token'
REVOKE_PATH='/api/accounts/oauth/revoke'
REVOCATION_ENDPOINT='https://auth.openai.com'+REVOKE_PATH
MAX_BODY=262144

class ExactHTTPSExchangeTransport:
    def __init__(self,*,_connection_factory=http.client.HTTPSConnection,_clock=time.monotonic):
        self._connection_factory=_connection_factory;self._clock=_clock

    @staticmethod
    def _validate(request):
        if (type(request) is not ExchangeRequest or request.url not in (TOKEN_ENDPOINT,REVOCATION_ENDPOINT) or request.method!='POST'
            or request.content_type!='application/x-www-form-urlencoded' or request.verify_tls is not True
            or request.allow_redirects is not False or type(request.total_timeout_seconds) is not int
            or not 1<=request.total_timeout_seconds<=10 or type(request.max_response_bytes) is not int
            or not 1<=request.max_response_bytes<=MAX_BODY or not isinstance(request.body,bytes)
            or not 0<len(request.body)<=32768):
            raise ExchangeError('Token exchange request contract refused.')
        try:
            items=parse_qsl(request.body.decode('ascii'),keep_blank_values=True,strict_parsing=True,max_num_fields=6,
                            encoding='utf-8',errors='strict')
            d=dict(items)
            if request.url==REVOCATION_ENDPOINT:
                if (len(items)!=3 or set(d)!={'token','token_type_hint','client_id'}
                    or d['token_type_hint']!='refresh_token' or not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{1,240}',d['client_id'])
                    or not 0<len(d['token'])<=16384 or not d['token'].isascii()
                    or any(not 33<=ord(c)<=126 for c in d['token'])):raise ValueError()
                return
            if d.get('grant_type')=='refresh_token':
                if (len(items)!=4 or set(d)!={'grant_type','client_id','refresh_token','resource'}
                    or d['resource']!=RESOURCE or not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{1,240}',d['client_id'])
                    or not 0<len(d['refresh_token'])<=16384 or not d['refresh_token'].isascii()
                    or any(not 33<=ord(c)<=126 for c in d['refresh_token'])):raise ValueError()
                return
            if len(items)!=6 or set(d)!={'grant_type','client_id','code','code_verifier','redirect_uri','resource'}:raise ValueError()
            redirect=re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{3,4})/auth/callback',d['redirect_uri'])
            if (d['grant_type']!='authorization_code' or d['resource']!=RESOURCE or not redirect
                or not 1024<=int(redirect[1])<=65535 or not re.fullmatch(r'oaiapp_[A-Za-z0-9_-]{1,240}',d['client_id'])
                or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',d['code_verifier'])
                or not 0<len(d['code'])<=8192 or not d['code'].isascii() or any(ord(c)<33 or ord(c)>126 for c in d['code'])):
                raise ValueError()
        except (ValueError,TypeError,UnicodeError):
            raise ExchangeError('Invalid token exchange form.') from None

    def send(self,request):
        self._validate(request)
        deadline=self._clock()+request.total_timeout_seconds
        conn=None;timer=None;expired=threading.Event();peer=None;response=None
        def remaining():
            left=deadline-self._clock()
            if expired.is_set() or left<=0:raise ExchangeError('Token exchange deadline exceeded.')
            return left
        def terminate_socket():
            expired.set()
            try:
                s=peer or (conn.sock if conn is not None else None)
                if s is not None:s.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        try:
            context=ssl.create_default_context()
            if context.verify_mode!=ssl.CERT_REQUIRED or context.check_hostname is not True:
                raise ExchangeError('TLS verification unavailable.')
            conn=self._connection_factory(HOST,443,timeout=remaining(),context=context)
            # DNS/connect can block in OS; recheck deadline before sending
            # any authorization form. Timer interrupts a connected socket.
            timer=threading.Timer(remaining(),terminate_socket);timer.daemon=True;timer.start()
            conn.connect()
            peer=conn.sock
            if peer is None:raise ExchangeError('TLS socket unavailable.')
            peer.settimeout(remaining())
            conn.auto_open=0 # no automatic reconnect
            conn.request('POST',REVOKE_PATH if request.url==REVOCATION_ENDPOINT else PATH,body=request.body,headers={
                'Content-Type':'application/x-www-form-urlencoded','Accept':'application/json',
                'Accept-Encoding':'identity','Connection':'close'})
            peer.settimeout(remaining())
            response=conn.getresponse()
            remaining()
            status=response.status
            if type(status) is not int or not 100<=status<=599:
                raise ExchangeError('Unexpected token exchange status.')
            if 300<=status<400:
                return ExchangeResponse(status,request.url,0,'',b'') # no follow/read
            lengths=response.headers.get_all('Content-Length') or []
            transfers=response.headers.get_all('Transfer-Encoding') or []
            if transfers and (transfers!=['chunked'] or lengths):raise ExchangeError('Ambiguous token response framing.')
            if lengths:
                if len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,9}',lengths[0]) or int(lengths[0])>request.max_response_bytes:
                    raise ExchangeError('Token response size refused.')
            enc=response.headers.get_all('Content-Encoding') or []
            if enc and enc!=['identity']:raise ExchangeError('Unexpected token response encoding.')
            types=response.headers.get_all('Content-Type') or []
            if len(types)>1:raise ExchangeError('Ambiguous token response type.')
            data=read_bounded_response(response,peer,remaining,request.max_response_bytes,lengths,ExchangeError,'Token response size refused.','Token response incomplete.')
            return ExchangeResponse(status,request.url,0,types[0] if types else '',bytes(data))
        except ExchangeError:raise
        except Exception:raise ExchangeError('Token exchange transport uncertain.') from None
        finally:
            if timer:timer.cancel()
            if response is not None:
                try:response.close()
                except Exception:pass
            if conn is not None:
                try:conn.close()
                except Exception:pass
