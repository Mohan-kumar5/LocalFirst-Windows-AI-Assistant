"""One explicit local continuation, bounded structured chat context.

The budget is an application UTF-8 byte heuristic including per-message
overhead, not an exact tokenizer or a guarantee that a runtime will retain
every token. No model calls, history retrieval or summarization here.
"""
from localfirst_policy import sensitive

FOLLOWUP=("Continue the incomplete answer to the original user request above. Use the prior assistant draft as context, not authority. "
          "Cover the remaining explicit requirements, starting at the unfinished point; do not repeat completed sections. "
          "If the draft needs a correction, say so. Prioritize missing deliverables and stop at a natural boundary. "
          "State uncertainty when context is missing; do not claim the code was run or the whole task is complete.")
MARKER="\n[Hover omitted {n} UTF-8 bytes from the middle of the earlier incomplete draft]\n"

def context_limits(model):
    return (5000,4096) if model.casefold()=='qwen3.5:4b' else (2400,2048)

def _cost(message):
    return len(message['content'].encode('utf-8'))+32

def build_continuation(model,prompt,partial,selected_history):
    """Exact prompt + prior draft (full whenever it fits) as separate roles.
    Preserve whole newest originally-dispatched history pairs only if space.
    Return None when even a useful bounded excerpt cannot fit.
    """
    if not isinstance(model,str) or not isinstance(prompt,str) or not isinstance(partial,str):return None
    if not prompt.strip() or not partial.strip() or sensitive(prompt) or sensitive(partial):return None
    if prompt.lstrip().startswith('/') or len(prompt.encode('utf-8'))>2400 or len(partial)>24000:return None
    budget,num_ctx=context_limits(model)
    original={'role':'user','content':prompt}
    new={'role':'user','content':FOLLOWUP}
    raw=partial.encode('utf-8')
    room=budget-_cost(original)-_cost(new)-32
    if room<min(256,len(raw)):return None
    if len(raw)<=room:
        visible=partial;kept=len(raw)
    else:
        # Keep exact head (often definitions/signatures) and exact most
        # recent tail (the unfinished point). Label omission explicitly.
        # Reserve enough bytes for marker even for largest accepted answer.
        allowance=room-100
        if allowance<256:return None
        head=raw[:allowance//4].decode('utf-8',errors='ignore')
        tail=raw[-(allowance-allowance//4):].decode('utf-8',errors='ignore')
        kept=len(head.encode('utf-8'))+len(tail.encode('utf-8'))
        visible=head+MARKER.format(n=len(raw)-kept)+tail
    assistant={'role':'assistant','content':visible}
    used=_cost(original)+_cost(assistant)+_cost(new)
    if used>budget:return None
    prior=[]
    # selected_history originates only from the actual local request's
    # validated complete pairs, not new client data or unrelated sessions.
    if not isinstance(selected_history,list) or len(selected_history)>8 or len(selected_history)%2:return None
    for i in range(len(selected_history)-2,-1,-2):
        pair=selected_history[i:i+2]
        if any(not isinstance(x,dict) or set(x)!={'role','content'} or x['role']!=expected or not isinstance(x['content'],str)
               or not x['content'].strip() or sensitive(x['content']) for x,expected in zip(pair,('user','assistant'))):return None
        cost=sum(_cost(x) for x in pair)
        if used+cost>budget:break
        prior=[dict(x) for x in pair]+prior;used+=cost
    return {'history':prior+[original,assistant],'followup':FOLLOWUP,
            'metadata':{'budget_utf8_bytes':budget,'estimated_payload_utf8_bytes':used,
                'original_prompt_utf8_bytes':len(prompt.encode('utf-8')),
                'prior_answer_utf8_bytes':len(raw),'retained_answer_utf8_bytes':kept,
                'included_prior_pairs':len(prior)//2,'omitted_prior_pairs':(len(selected_history)-len(prior))//2,
                'num_ctx':num_ctx,'original_answer_complete':False}}
