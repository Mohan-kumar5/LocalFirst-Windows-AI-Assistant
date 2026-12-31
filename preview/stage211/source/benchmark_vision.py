"""Optional local-only vision test on synthetic colored rectangles; no user screen."""
import argparse,base64,io,json,statistics,time
from localfirst_models import LoopbackModels,ModelError

def run():
    from PIL import Image,ImageDraw
    m=LoopbackModels(local_model="minicpm-v4.6:1b",vision_model="minicpm-v4.6:1b",offline_confirmed=True,timeout=60)
    if not m.status().get("vision_available"):raise ModelError("Configure and install local model before benchmark; no automatic download")
    # The operator must confirm Ollama was configured to disable cloud use.
    cases=[]
    for color in ("red","blue","green"):
        im=Image.new("RGB",(400,240),"white");d=ImageDraw.Draw(im)
        d.rectangle((65,55,335,185),fill=color)
        b=io.BytesIO();im.save(b,format="JPEG",quality=85)
        t=time.perf_counter()
        try:
            r=m.vision(base64.b64encode(b.getvalue()).decode(),"What color is the large rectangle? Answer with only one color word.")
            cases.append({"expected":color,"answer":r.text.strip()[:200],"exact":r.text.strip().casefold().strip(".")==color,"latency_ms":round((time.perf_counter()-t)*1000,2)})
        except ModelError as e:cases.append({"expected":color,"error":str(e),"exact":False,"latency_ms":round((time.perf_counter()-t)*1000,2)})
    return {"evidence":"Synthetic color recognition only, not desktop capture","model":"minicpm-v4.6:1b","tests":cases,"exact_count":sum(x["exact"] for x in cases),"median_ms":statistics.median(x["latency_ms"] for x in cases)}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--offline-confirmed",action="store_true",help="Confirm local Ollama is configured with cloud features disabled")
    if not p.parse_args().offline_confirmed:p.error("Explicit --offline-confirmed is required")
    print(json.dumps(run(),indent=2))