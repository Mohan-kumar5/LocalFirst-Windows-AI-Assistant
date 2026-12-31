"""Redacted real-provider *connection readiness* view, not mock connections.

Stage101 official transport foundations exist, but native protected storage,
identity/credential acquisition and eligible models are not connected to this
HTTP application. Never probe vaults, read credentials or call provider APIs
here. A future reviewed server-owned handler must replace this explicit
disabled contract; UI cannot elevate it.
"""
from hover_provider_adapters import MODELS

PRIMARY=('claude','gpt','gemini')
METHODS={
    'claude':('native-api-key','Official Claude Console API key','https://api.anthropic.com',
              'Eligible user-owned Console developer key, scoped to one workspace; consumer plans do not automatically grant API access. A saved key is not a verified identity, model entitlement or billing status.'),
    'gpt':('siwc','Sign in with ChatGPT (official browser consent)','https://auth.openai.com',
           'Eligible SIWC plan and user approval; no password, cookies, imported chat history or API key.'),
    'gemini':('native-api-key','Official Gemini AI Studio / Cloud API key','https://generativelanguage.googleapis.com',
              'Eligible AI Studio/Cloud project key; consumer Gemini plans do not automatically grant API access.'),
}
def connection_readiness(agent_snapshot,stopped=False):
    """No identity or credential accepted from caller; preferences only."""
    by_id={p['id']:p for p in agent_snapshot['providers']}
    out=[]
    for provider in PRIMARY:
        p=by_id[provider];method,label,destination,eligibility=METHODS[provider]
        gates=[
            {'id':'native-storage','state':'not-verified'},
            {'id':'protected-user-authorization','state':'not-enabled'},
            {'id':'live-credential-verification','state':'not-verified'},
            {'id':'eligible-models','state':'not-verified'},
            {'id':'manual-active-route','state':'not-enabled'},
        ]
        if provider=='gpt':gates.insert(1,{'id':'signed-identity-and-crypto','state':'not-verified'})
        out.append({'provider':provider,'method':method,'method_label':label,
                    'destination':destination,'eligibility':eligibility,
                    'preferences_only':True,'preferred_slot':p['selected_slot'],
                    'active_slot':None,'active_model':None,
                    'candidate_models':sorted(MODELS.get(provider,())),
                    'models_verified':False,'gates':gates,
                    'slots':[{'slot':i,'state':'empty','identity':None,'connected':False}
                             for i in range(1,6)],
                    'can_connect':False,'can_select':False,'can_signout':False,
                    'cost':'API/eligible account usage limits and possible charges apply. No free or unlimited allowance is guaranteed.'})
    return {'schema':1,'kind':'real-provider-readiness','stopped':bool(stopped),'provider_requests':0,
            'authorization_enabled':False,'active':None,'providers':out}
