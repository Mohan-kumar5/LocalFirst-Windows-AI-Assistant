// Actual Node Fetch/ReadableStream plus precisely the production app.js decoder.
// No browser DOM/renderer, model inference, or real private data.
"use strict";
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const source=fs.readFileSync("app.js","utf8");
const start=source.indexOf("async function readChatStream("),end=source.indexOf("async function streamChat(",start);
assert.ok(start>=0&&end>start);
const decoder=vm.runInNewContext(source.slice(start,end)+"\nreadChatStream",{TextDecoder,Uint8Array,Error,JSON,Array,Object,Promise});
(async()=>{
 const base=process.env.LF_FIXTURE_ORIGIN,token=process.env.LF_FIXTURE_TOKEN;
 if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(base)||!token)throw Error("Local fixture only");
 const cases=[];
 for(let i=0;i<5;i++){
  const t=performance.now(),events=[];
  const response=await fetch(base+"/api/chat-stream",{method:"POST",headers:{"X-LocalFirst-Token":token,"Origin":base,"Content-Type":"application/json"},body:JSON.stringify({project:"demo",prompt:"synthetic parser transport",mode:"local"})});
  const final=await decoder(response,()=>true,text=>events.push({text,at:performance.now()-t}));
  const total=performance.now()-t;
  assert.equal(final.text,"FIRST SECOND");assert.equal(final.ok,true);assert.deepEqual(events.map(e=>e.text),["FIRST ","FIRST SECOND"]);assert.ok(total-events[0].at>=150);
  cases.push({first_fragment_ms:+events[0].at.toFixed(2),final_result_ms:+total.toFixed(2)});
 }
 // Cancel after real first fragment. Node aborts fetch; never infer provider cancellation.
 const abort=new AbortController();const seen=[];
 const response=await fetch(base+"/api/chat-stream",{method:"POST",signal:abort.signal,headers:{"X-LocalFirst-Token":token,"Origin":base,"Content-Type":"application/json"},body:JSON.stringify({project:"demo",prompt:"synthetic cancel transport",mode:"local"})});
 await assert.rejects(decoder(response,()=>!abort.signal.aborted,text=>{seen.push(text);abort.abort()}),err=>err.name==="AbortError");
 assert.deepEqual(seen,["FIRST "]);
 console.log(JSON.stringify({abort_after_delta:"pass",fixture:"real Node Fetch and production decoder over two loopback HTTP hops; fake delayed model; no browser",correct:cases.length,cases},null,2));
})().catch(e=>{console.error(e.message);process.exitCode=1});
