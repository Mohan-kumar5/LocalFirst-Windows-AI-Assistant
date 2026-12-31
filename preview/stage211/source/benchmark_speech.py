"""Evaluate a user-authorized existing WAV locally with no network or audio output."""
import argparse,base64,json,statistics,unicodedata
from pathlib import Path
from localfirst_speech import LocalSpeech

def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFC',text).lower()
                   if unicodedata.category(c)[0] not in ('P','S')).strip()

def distance(a,b):
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        curr=[i]
        for j,y in enumerate(b,1):curr.append(min(curr[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
        prev=curr
    return prev[-1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--wav',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True,help='UTF-8 reference transcript')
    p.add_argument('--lang',choices=['en-IN','en-US','ta-IN','auto'],required=True)
    p.add_argument('--runs',type=int,default=3)
    args=p.parse_args()
    if not 1<=args.runs<=5:raise SystemExit('Choose 1–5 runs')
    if args.wav.stat().st_size>384044:raise SystemExit('Use a canonical 16 kHz mono PCM WAV, <=12 seconds')
    encoded=base64.b64encode(args.wav.read_bytes()).decode()
    reference=norm(args.reference.read_text(encoding='utf-8'))
    if not reference:raise SystemExit('Empty reference')
    model=LocalSpeech()
    rows=[]
    for i in range(args.runs):
        r=model.transcribe(encoded,args.lang,True)
        actual=norm(r['text'])
        a,b=reference.split(),actual.split()
        ac,bc=''.join(a),''.join(b)
        rows.append({'run':i+1,'latency_ms':r['latency_ms'],
                     'word_error_rate':round(distance(a,b)/max(1,len(a)),4),
                     'codepoint_character_error_rate':round(distance(ac,bc)/max(1,len(ac)),4)})
    print(json.dumps({'language':args.lang,'runs':rows,'median_latency_ms':statistics.median(r['latency_ms'] for r in rows)},indent=2))
if __name__=='__main__':main()
