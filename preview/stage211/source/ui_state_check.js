"use strict";
// Dependency-free state regression checks, synthetic DOM/MediaStream only.
// This complements (does not replace) the real Chromium browser integration test.
const vm=require("node:vm"), fs=require("node:fs"), assert=require("node:assert/strict"), {webcrypto,createHash}=require("node:crypto");
class Element{
 constructor(id=""){this.id=id;this.hidden=false;this.disabled=false;this.checked=false;this.value="";this.textContent="";this.children=[];this.attributes={};this.dataset={};this.style={};this.videoWidth=640;this.videoHeight=360;this.readyState=4;this.srcObject=null;
  const cls=new Set;this.classList={toggle:(n,v)=>{if(v===undefined)v=!cls.has(n);v?cls.add(n):cls.delete(n);return v},contains:n=>cls.has(n),add:n=>cls.add(n),remove:n=>cls.delete(n)};
 }
 setAttribute(k,v){this.attributes[k]=String(v)}
 removeAttribute(k){delete this.attributes[k]}
 getAttribute(k){return this.attributes[k]??null}
 append(...v){for(const child of v)child.parent=this;this.children.push(...v);if(this.id==="project"&&!this.value&&this.children.length)this.value=this.children[0].value}
 replaceChildren(...v){for(const child of this.children)child.parent=null;for(const child of v)child.parent=this;this.children=v;if(this.id==="project")this.value=v[0]?.value||""}
 get firstElementChild(){return this.children[0]}
 get options(){return this.children}
 cloneNode(){const e=new Element;return e}
 querySelector(){return null}
 requestVideoFrameCallback(cb){this.frameCount=(this.frameCount||0)+1;const n=this.frameCount;return setTimeout(()=>cb(performance.now(),{presentationTime:performance.now(),presentedFrames:n}),1)}
 cancelVideoFrameCallback(id){clearTimeout(id)}
 addEventListener(){}
 remove(){if(this.parent){this.parent.children=this.parent.children.filter(c=>c!==this);this.parent=null}}
 focus(){}
 getBoundingClientRect(){return this.rect||{left:0,top:0,width:640,height:360}}
 setPointerCapture(id){this.capturedPointer=id}
 hasPointerCapture(id){return this.capturedPointer===id}
 releasePointerCapture(id){if(this.capturedPointer===id)this.capturedPointer=null}
 getContext(){return {fillRect(){},fillText(){},drawImage:(source,...args)=>{this.drawArgs=args}}}
 captureStream(){return makeStream()}
 toDataURL(){captureCanvases.push({canvas:this,width:this.width,height:this.height,drawArgs:this.drawArgs});return "data:"+captureMime+";base64,"+frameValue}
}
function makeStream(){const track={readyState:"live",stop(){this.readyState="ended"},addEventListener(){}};return{getTracks:()=>[track],getVideoTracks:()=>[track],getAudioTracks:()=>[track],track}}
let frameValue="synthetic", captureMime="image/jpeg",captureCanvases=[], visionText="Synthetic image", nextVision=null, nextTranscribe=null, chatReplies=[], approvalReplies=[];
const encodeEvent=e=>new TextEncoder().encode(JSON.stringify(e)+"\n");
function streamResponse(chunks){
 const body=new ReadableStream({start(c){for(const chunk of chunks)c.enqueue(typeof chunk==="string"?new TextEncoder().encode(chunk):chunk);c.close()}});
 return {ok:true,status:200,headers:{get:n=>n==="content-type"?"application/x-ndjson; charset=utf-8":null},body};
}
function finalResponse(result){return streamResponse([encodeEvent({type:"final",result})])}

const elements={};const get=id=>elements[id]??=new Element(id);get("messages").append(new Element("welcome"));get("toolsMenu").hidden=true;get("agentPanel").hidden=true;get("cloudWarning").hidden=true;get("drawer").hidden=true;get("seyviWidget").hidden=true;
const docEvents={};const doc={getElementById:get,elementFromPoint:()=>get("ocrRegionLayer"),querySelector:()=>({content:"synthetic-session"}),createElement:tag=>Object.assign(new Element,{tagName:tag}),addEventListener:(n,f)=>{docEvents[n]=f}};
let status={projects:["demo"],models:{vision_available:true},stopped:false,audit:[]};let requests=[];let pickerResolve,micResolve;let rejectAgentPrefs=false,rejectPluginPrefs=false,nextGithubPreview=null;
const store=new Map, window={addEventListener(){}};
let nativeFixtureState={schema:1,state:"unsupported",message:"Windows-only fixture",port:18766,
 launch_enabled:false,close_enabled:false,nonce:null,expires_ms:0,window_verified:false,composer_readiness:"not_requested"};
let nextNativeStatus=null,nextNativeAction=null;

let nativeCalcTransport=null,slotLabelTransport=null;
let mockTransport=null,nextConnectionStatus=null,siwcFixtureTransport=null,siwcStatusTransport=null,siwcAccountTransport=null,acpTransport=null,pairReviewTransport=null;
const connectionFixture=JSON.parse(fs.readFileSync("provider_connection_ui_fixture.json","utf8"));
const ctx={document:doc,window,navigator:{mediaDevices:{getDisplayMedia:()=>new Promise(r=>{pickerResolve=r}),getUserMedia:()=>new Promise(r=>{micResolve=r})}},localStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},crypto:webcrypto,TextEncoder,TextDecoder,Uint8Array,Date,performance,AbortController,URL,btoa,clearTimeout,setTimeout,
 setInterval:()=>1,clearInterval(){},fetch:async (path,opt)=>{requests.push({path,body:opt.body});let result=status;if(path.startsWith("/api/native-calculator-")){assert.ok(nativeCalcTransport);result=await nativeCalcTransport(path,JSON.parse(opt.body))}if(path==="/api/slot-labels"){assert.ok(slotLabelTransport);result=await slotLabelTransport(opt.body?JSON.parse(opt.body):null)}if(path==="/api/provider-connections"){const f=nextConnectionStatus;nextConnectionStatus=null;result=f?await f():{...connectionFixture,stopped:status.stopped,providers:connectionFixture.providers.map(p=>({...p,preferred_slot:status.agents?.providers?.find(x=>x.id===p.provider)?.selected_slot??p.preferred_slot}))}}if(path==="/api/acp-discovery"){assert.ok(acpTransport);result=await acpTransport(JSON.parse(opt.body))}if(path==="/api/siwc-account-ui"){assert.ok(siwcAccountTransport);result=await siwcAccountTransport(JSON.parse(opt.body))}if(path==="/api/siwc-enrollment-status"){assert.ok(siwcStatusTransport);result=await siwcStatusTransport(JSON.parse(opt.body))}if(path==="/api/account-record-review"){assert.ok(pairReviewTransport);result=await pairReviewTransport(JSON.parse(opt.body))}if(path==="/api/siwc-fixture"){assert.ok(siwcFixtureTransport);result=await siwcFixtureTransport(JSON.parse(opt.body))}if(path==="/api/mock-selector"){assert.ok(mockTransport);result=await mockTransport(JSON.parse(opt.body))}if(path==="/api/plugin-preferences"){const body=JSON.parse(opt.body);const plugin=status.plugins?.plugins.find(p=>p.id===body.id);
 if(rejectPluginPrefs||!plugin||plugin.kind!=="builtin"||body.revision!==status.plugins.revision||status.stopped)result={ok:false,text:"fixture rejected"};
 else{status.plugins={...status.plugins,revision:status.plugins.revision+1,plugins:status.plugins.plugins.map(p=>p.id===body.id?{...p,enabled:body.enabled,state:body.enabled?(p.id==="app-launcher"?"unavailable":"available"):"paused"}:p)};result={ok:true,plugins:status.plugins}}
 }if(path==="/api/agent-preferences"){const body=JSON.parse(opt.body);if(rejectAgentPrefs)result={ok:false,text:"fixture rejected"};else{status.agents={...status.agents,preferences:body.preferences,providers:status.agents.providers.map(p=>({...p,selected_slot:body.profiles[p.id]}))};result={ok:true}}}if(path==="/api/github-account-preview"){const f=nextGithubPreview;nextGithubPreview=null;result=f?await f(opt):{ok:true,text:"Authorized GitHub metadata (private): user/repo"}}if(path==="/api/gateway-check"){assert.deepEqual(JSON.parse(opt.body),{});result={ok:true,text:"OmniRoute is reachable; no AI request sent."}}if(path==="/api/native-composer"){const f=nextNativeStatus;nextNativeStatus=null;result=f?await f():nativeFixtureState}
 if(path==="/api/native-composer-launch"||path==="/api/native-composer-close"){const f=nextNativeAction;nextNativeAction=null;result=f?await f(opt):{ok:false,text:"No native action fixture",window_verified:false}}
 if(path==="/api/chat"||path==="/api/chat-stream"){const reply=chatReplies.shift();if(reply)result=await reply(opt);else result={ok:true,text:"Default reply",route:"local Ollama synthetic",latency_ms:1}}if(path==="/api/approval"){const reply=approvalReplies.shift();if(reply)result=await reply(opt);else result={ok:false,text:"No approval fixture"}}if(path==="/api/stop"){status={...status,stopped:true};result={ok:true}}if(path==="/api/resume"){status={...status,stopped:false};result={ok:true}}if(path==="/api/transcribe"&&nextTranscribe){const f=nextTranscribe;nextTranscribe=null;result=await f(opt)}if(path==="/api/vision"){if(nextVision){const f=nextVision;nextVision=null;await f()}result={ok:true,text:visionText,latency_ms:1,route:"local vision only"}};if(path==="/api/chat-stream")return result?.body?result:finalResponse(result);return {ok:true,json:async()=>result}}};
ctx.globalThis=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync("app.js","utf8"),ctx);
const run=js=>vm.runInContext(js,ctx);run("globalThis.originalVoiceAvailability=voiceAvailability");const settle=()=>new Promise(r=>setImmediate(r));
(async()=>{
 await settle();
 if(process.env.LF_STREAM_AUDIT_ORIGIN){
  const base=process.env.LF_STREAM_AUDIT_ORIGIN,token=process.env.LF_STREAM_AUDIT_TOKEN;
  assert.match(base,/^http:\/\/127\.0\.0\.1:\d+$/);assert.ok(token);
  const fixture=JSON.parse(process.env.LF_STREAM_AUDIT_FIXTURE);
  status={...status,models:{local_available:true,local_model:"qwen3.5:4b",local_destination:"http://127.0.0.1:11435",gateway_configured:false}};
  await run("refresh()");get("mode").value="local";
  const actual=opt=>fetch(base+"/api/chat-stream",{method:"POST",headers:{"X-LocalFirst-Token":token,"Origin":base,"Content-Type":"application/json"},body:opt.body,signal:opt.signal});
  const rows=[];
  for(const [name,expected] of [["complete",fixture.long],["length",fixture.cut],["malformed",fixture.cut]]){
   chatReplies.push(actual);const history=run("chatHistory.length"),beforeRecords=run("(currentSessionChat()?.records||[]).filter(r=>r.result.text=== "+JSON.stringify(expected)+").length");
   await run("send("+JSON.stringify(fixture.prompt)+")");
   const cards=get("messages").children;
   if(name==="complete"){assert.equal(run("chatHistory.at(-1).content"),expected);assert.equal(run("latestReply"),expected)}
   else if(name==="length"){assert.equal(run("chatHistory.length"),history);assert.equal(run("latestReply"),"");assert.match(cards.at(-1).className,/incomplete/)}
   else{
    assert.equal(run("chatHistory.length"),history);assert.equal(run("localContinuation"),null);
    const held=cards.at(-1);assert.equal(held.children[2]?.textContent,expected,"Accepted DWT prefix disappeared after malformed upstream reply");
    assert.ok(held,"Accepted DWT prefix disappeared after malformed upstream reply");
    assert.match(held.children[0].textContent,/unconfirmed/i);assert.equal(held.children[2].textContent,expected);held.children[3].onclick();assert.equal(cards.includes(held),true);assert.equal(get("messages").children.includes(held),false);
    assert.equal(run("currentSessionChat().records.filter(r=>r.result.text=== "+JSON.stringify(expected)+").length"),beforeRecords);
   }
   rows.push({case:name,expected_chars:expected.length,local_http:true});
  }
  const count=run("chatHistory.length");chatReplies.push(actual);
  const delayed=run("send("+JSON.stringify(fixture.prompt)+")");
  const deadline=performance.now()+3000;while(get("keepPartialReply").hidden&&performance.now()<deadline)await new Promise(r=>setTimeout(r,5));
  assert.equal(get("keepPartialReply").hidden,false);get("keepPartialReply").onclick();await delayed;
  const kept=get("messages").children.at(-1);assert.match(kept.children[0].textContent,/Cancelled/);assert.equal(kept.children[2].textContent,fixture.cut);
  await new Promise(r=>setTimeout(r,900));assert.equal(run("chatHistory.length"),count);assert.equal(run("chatRequest"),null);
  assert.equal(kept.children[2].textContent,fixture.cut);rows.push({case:"explicit_stop_keep_late",expected_chars:fixture.cut.length,local_http:true});
  chatReplies.push(actual);await run('send("Fresh independent question")');assert.equal(run("latestReply"),"Fresh independent reply.");
  const sent=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);assert.ok(!JSON.stringify(sent).includes("LATE UNWANTED COMPLETION"));
  assert.equal(run("chatHistory.at(-1).content"),"Fresh independent reply.");rows.push({case:"fresh_after_stop",local_http:true});
  console.log(JSON.stringify({synthetic_dom:true,actual_local_http:true,checks:rows}));return;
 }
 assert.equal(get("toggleSidebar").attributes["aria-expanded"],"true");
 get("toggleSidebar").onclick();assert.equal(store.get("localfirst.sidebar-expanded"),"false");get("toggleSidebar").onclick();assert.equal(store.get("localfirst.sidebar-expanded"),"true");
 // Explicit native entry point: profile navigation opens only existing
 // Live controls/readiness. No audio/screen/Popen fixture call until click.
 {
  const nativeCalls=()=>requests.filter(r=>r.path==="/api/native-composer-launch"||r.path==="/api/native-composer-close");
  const checks=()=>requests.filter(r=>r.path==="/api/native-composer");
  assert.equal(nativeCalls().length,0);assert.equal(checks().length,0);
  const ready=nonce=>({schema:1,state:"ready",message:"Local text model ready; native window unverified",port:18766,
    launch_enabled:true,close_enabled:false,nonce:nonce.repeat(32),expires_ms:28000,window_verified:false,composer_readiness:"not_requested"});
  const active=nonce=>({schema:1,state:"active",message:"Owned process active; window visibility unverified",port:18766,
    launch_enabled:false,close_enabled:true,nonce:nonce.repeat(32),expires_ms:28000,window_verified:false,composer_readiness:"waiting"});
  nativeFixtureState={...ready("a"),port:18768};get("showNativeControl").onclick();await settle();
  assert.equal(get("seyviDetails").hidden,false);assert.equal(checks().length,1);assert.equal(nativeCalls().length,0);
  assert.equal(get("nativeComposerLaunch").disabled,false);assert.equal(get("nativeComposerClose").disabled,true);
  assert.equal(get("preview").srcObject,null);assert.equal(Boolean(pickerResolve),false);
  run("nativeComposerDeadline=performance.now()-1");
  await get("nativeComposerLaunch").onclick();assert.equal(nativeCalls().length,0);
  assert.match(get("nativeComposerStatus").textContent,/expired or changed/);
  nativeFixtureState=ready("b");await get("nativeComposerRefresh").onclick();
  let release;
  nextNativeAction=()=>new Promise(r=>release=r);
  const launching=get("nativeComposerLaunch").onclick();await settle();
  assert.equal(nativeCalls().length,1);assert.equal(get("nativeComposerLaunch").disabled,true);
  assert.deepEqual(JSON.parse(nativeCalls()[0].body),{nonce:"b".repeat(32),confirm:true});
  await get("nativeComposerLaunch").onclick();assert.equal(nativeCalls().length,1);
  nativeFixtureState=active("c");release({ok:true,text:"Launch request submitted; window not verified.",window_verified:false});
  await launching;assert.equal(get("nativeComposerLaunch").disabled,true);assert.equal(get("nativeComposerClose").disabled,false);
  assert.match(get("nativeComposerStatus").textContent,/Launch request submitted; window not verified/);
  assert.match(get("nativeComposerStatus").textContent,/Owned process active; window visibility unverified/);
  nativeFixtureState={...active("c"),composer_readiness:"self_reported",message:"Own Tk startup report received."};
  await get("nativeComposerRefresh").onclick();
  assert.match(get("nativeComposerStatus").textContent,/Startup report only; the window was not independently seen/);
  assert.equal(get("nativeComposerClose").disabled,false);
  nativeFixtureState={...ready("d"),composer_readiness:"self_reported"};
  await get("nativeComposerRefresh").onclick();assert.equal(get("nativeComposerLaunch").disabled,true);
  nativeFixtureState={...active("c"),composer_readiness:"timed_out",message:"Owned report timed out; window remains unverified."};
  await get("nativeComposerRefresh").onclick();assert.match(get("nativeComposerStatus").textContent,/timed out/);
  assert.equal(get("nativeComposerClose").disabled,false);
  nextNativeAction=async()=>{nativeFixtureState=ready("d");return {ok:true,text:"Owned composer exited; provider may continue",window_verified:false}};
  await get("nativeComposerClose").onclick();
  assert.equal(nativeCalls().length,2);assert.deepEqual(JSON.parse(nativeCalls()[1].body),{nonce:"c".repeat(32),confirm:true});
  assert.equal(nativeCalls()[1].path,"/api/native-composer-close");assert.equal(get("nativeComposerClose").disabled,true);
  assert.match(get("nativeComposerStatus").textContent,/Owned composer exited/);
  // Malformed readiness never enables launch, including a false verified-window claim.
  // Shared Stop before a delayed startup report invalidates the UI result.
  let releaseLateReport;nextNativeStatus=()=>new Promise(r=>releaseLateReport=r);
  const lateReport=get("nativeComposerRefresh").onclick();await settle();
  run("stopped=true");releaseLateReport({...active("e"),composer_readiness:"self_reported"});await lateReport;
  assert.equal(run("nativeComposerState"),null);assert.match(get("nativeComposerStatus").textContent,/Late native readiness discarded/);
  run("stopped=false");
  nativeFixtureState={...ready("e"),window_verified:true};await get("nativeComposerRefresh").onclick();
  assert.equal(get("nativeComposerLaunch").disabled,true);
  nativeFixtureState={...ready("f"),port:9999};await get("nativeComposerRefresh").onclick();
  assert.equal(get("nativeComposerLaunch").disabled,true);
  nextNativeStatus=()=>Promise.reject(Error("Disconnected"));
  await get("nativeComposerRefresh").onclick();assert.equal(get("nativeComposerLaunch").disabled,true);
  await get("nativeComposerLaunch").onclick();assert.equal(nativeCalls().length,2);
  // A readiness response arriving after panel closure must be discarded.
  let releaseStatus;
  nextNativeStatus=()=>new Promise(r=>releaseStatus=r);
  const checking=get("nativeComposerRefresh").onclick();await settle();
  get("seyviClose").onclick();releaseStatus(ready("a"));await checking;
  assert.equal(get("nativeComposerLaunch").disabled,true);assert.equal(run("nativeComposerState"),null);
  nativeFixtureState={schema:1,state:"unsupported",message:"Windows-only fixture",port:18766,
    launch_enabled:false,close_enabled:false,nonce:null,expires_ms:0,window_verified:false,composer_readiness:"not_requested"};
  assert.equal(nativeCalls().length,2);assert.equal(get("preview").srcObject,null);
 }
 // Plugins drawer reflects a generated server registry, no automatic installs/jobs.
 status.plugins=JSON.parse(fs.readFileSync("plugin_ui_fixture.json","utf8"));await run("refresh()");
 const pluginCalls=()=>requests.filter(r=>r.path==="/api/plugin-preferences").length;
 const pluginCard=id=>get("pluginBuiltins").children.find(c=>c.dataset.pluginId===id);
 const pluginToggle=id=>pluginCard(id).children.at(-1);
 const beforePlugin=pluginCalls();get("showPlugins").onclick();
 assert.equal(get("pluginsPanel").hidden,false);assert.equal(get("drawerTitle").textContent,"Plugins & connectors");
 assert.equal(get("pluginBuiltins").children.length,13);assert.equal(get("pluginPlanned").children.length,28);
 // Isolated preview quickstart only prepares exact local drafts. No API,
 // overwrite, or auto-send; wrong project and stopped states refuse.
 const savedPreviewProject=run("currentProject"),savedPreviewMode=get("mode").value,savedPreviewDraft=get("prompt").value,previewRequests=requests.length;
 run('currentProject="preview"');get("prompt").value="existing text";get("previewExampleCSV").onclick();
 assert.equal(get("prompt").value,"existing text");assert.match(get("previewExampleStatus").textContent,/Draft unchanged/);
 get("prompt").value="";get("mode").value="gateway";get("remoteConsent").checked=true;
 get("previewExampleCompare").onclick();
 assert.equal(get("prompt").value,'/csv-thd {"before_file":"before.csv","after_file":"after.csv","orders":[5,7]}');assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,previewRequests);
 get("prompt").value="";get("mode").value="gateway";get("remoteConsent").checked=true;
 run("busy=true");get("previewExampleWaveform").onclick();assert.equal(get("prompt").value,"");assert.equal(requests.length,previewRequests);run("busy=false");
 get("previewExampleWaveform").onclick();
 assert.equal(get("prompt").value,'/csv-wavepower {"file":"waveform.csv","expected_sha256":"4006567126454a86c3daf230b952f2f43d936b876ea83c029cecd919047fa3df"}');
 assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,previewRequests);
 get("prompt").value="existing";get("previewExampleWaveform").onclick();assert.equal(get("prompt").value,"existing");
 get("prompt").value="";run("stopped=true");get("previewExampleTHD").onclick();get("previewExampleWaveform").onclick();assert.equal(get("prompt").value,"");run("stopped=false");
 run('currentProject="other"');get("previewExampleCSV").onclick();get("previewExampleWaveform").onclick();assert.equal(get("prompt").value,"");assert.equal(requests.length,previewRequests);
 run('currentProject="preview"');get("prompt").value="existing";get("previewExampleWaveHarmonics50").onclick();assert.equal(get("prompt").value,"existing");
 get("prompt").value="";run("busy=true");get("previewExampleWaveHarmonics50").onclick();assert.equal(get("prompt").value,"");run("busy=false");
 run("stopped=true");get("previewExampleWaveHarmonics50").onclick();assert.equal(get("prompt").value,"");run("stopped=false");
 run('currentProject="other"');get("previewExampleWaveHarmonics50").onclick();assert.equal(get("prompt").value,"");run('currentProject="preview"');
 get("mode").value="gateway";get("remoteConsent").checked=true;get("previewExampleWaveHarmonics50").onclick();
 assert.equal(get("prompt").value,"/csv-waveharmonics {\"file\":\"waveform-harmonics-50.csv\",\"fundamental_hz\":50,\"orders\":[5,7],\"expected_sha256\":\"61fc8297a65ef5ea8f49083bcaff589879ff25c4869c3eb989276d7fc6fa2f14\"}");assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);
 assert.equal(requests.length,previewRequests);get("prompt").value="";
 run('currentProject="preview"');get("prompt").value="existing";get("previewExampleWaveHarmonics60").onclick();assert.equal(get("prompt").value,"existing");
 get("prompt").value="";run("busy=true");get("previewExampleWaveHarmonics60").onclick();assert.equal(get("prompt").value,"");run("busy=false");
 run("stopped=true");get("previewExampleWaveHarmonics60").onclick();assert.equal(get("prompt").value,"");run("stopped=false");
 run('currentProject="other"');get("previewExampleWaveHarmonics60").onclick();assert.equal(get("prompt").value,"");run('currentProject="preview"');
 get("mode").value="gateway";get("remoteConsent").checked=true;get("previewExampleWaveHarmonics60").onclick();
 assert.equal(get("prompt").value,"/csv-waveharmonics {\"file\":\"waveform-harmonics-60.csv\",\"fundamental_hz\":60,\"orders\":[5,7],\"expected_sha256\":\"aed1fd03d947775b957dc5d5385eeb64848783a1704c963ed5225b45c7d8a9cc\"}");assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);
 assert.equal(requests.length,previewRequests);get("prompt").value="";
 get("prompt").value="existing";get("previewExampleAPF").onclick();assert.equal(get("prompt").value,"existing");
 get("prompt").value="";run("stopped=true");get("previewExampleAPF").onclick();assert.equal(get("prompt").value,"");run("stopped=false");
 run("busy=true");get("previewExampleAPF").onclick();assert.equal(get("prompt").value,"");run("busy=false");
 run('currentProject="other"');get("previewExampleAPF").onclick();assert.equal(get("prompt").value,"");run('currentProject="preview"');
 get("mode").value="gateway";get("remoteConsent").checked=true;get("previewExampleAPF").onclick();
 assert.equal(get("prompt").value,'/csv-apfcompare {"file":"apf-prospective-public.csv","expected_sha256":"ef5a7bf071c23e7b4934ffd75d2ebe99b934c95a3ac30e836a7131901471676d"}');
 assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,previewRequests);get("prompt").value="";
 get("prompt").value="existing";get("previewExampleVoltageEvents").onclick();assert.equal(get("prompt").value,"existing");
 get("prompt").value="";run("stopped=true");get("previewExampleVoltageEvents").onclick();assert.equal(get("prompt").value,"");run("stopped=false");
 get("mode").value="gateway";get("remoteConsent").checked=true;get("previewExampleVoltageEvents").onclick();
 assert.equal(get("prompt").value,'/csv-waveevents {"file":"events.csv","fundamental_hz":50,"periods_per_window":1,"nominal_voltage_v":100,"lower_ratio":0.9,"upper_ratio":1.1,"expected_sha256":"2dc5e6d9ae5670ebe61a970624ffa762be3c2eb96ccc9ca4cbb27295f4933259"}');assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,previewRequests);get("prompt").value="";
 ctx.restorePreviewProject=savedPreviewProject;run("currentProject=restorePreviewProject");delete ctx.restorePreviewProject;get("mode").value=savedPreviewMode;get("prompt").value=savedPreviewDraft;run("updateAgentIndicator()");

 assert.ok(pluginCard("documents").children.some(x=>x.textContent.includes("/code-map")));
 assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-dcenergy")));assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-haar")));assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-powerabc")));assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-sequences")));assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-summary")));assert.ok(pluginCard("verification").children.some(x=>x.textContent.includes("/csv-thd")));assert.ok(fs.readFileSync("index.html","utf8").includes("Current THD from RMS harmonics"));assert.ok(fs.readFileSync("index.html","utf8").includes("Compare before/after current THD"));assert.ok(fs.readFileSync("index.html","utf8").includes("CSV sample summary &amp; RMS"));
 assert.ok(pluginCard("documents").children.some(x=>x.textContent.includes("/code-snapshot")&&x.textContent.includes("/code-preview")));
 const appCards=()=>get("appPluginList").children.flatMap(node=>node.children).filter(node=>node.dataset.appId);
 assert.equal(appCards().length,25);
 assert.ok(appCards().some(c=>c.dataset.appId==="github"));assert.ok(!appCards().some(c=>c.dataset.appId==="docx-preview"));
 get("availableApps").onclick();assert.equal(appCards().length,2);get("allApps").onclick();assert.equal(appCards().length,25);
 const beforeCrossref=requests.length,crossrefOldDraft=get("prompt").value,crossrefOldMode=get("mode").value,crossrefOldConsent=get("remoteConsent").checked;
 const crossref=()=>appCards().find(c=>c.dataset.appId==="crossref").children[2];
 get("prompt").value="keep existing draft";crossref().onclick();assert.equal(get("prompt").value,"keep existing draft");assert.equal(requests.length,beforeCrossref);
 get("prompt").value="";get("mode").value="gateway";get("remoteConsent").checked=true;crossref().onclick();
 assert.equal(get("prompt").value,"/doi ");assert.equal(get("mode").value,"offline");assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,beforeCrossref);
 get("prompt").value=crossrefOldDraft;get("mode").value=crossrefOldMode;get("remoteConsent").checked=crossrefOldConsent;run('setDrawer("plugins")');run("renderAppPlugins()");
 const beforeInfo=requests.length;appCards().find(c=>c.dataset.appId==="drive").children[2].onclick();
 assert.match(get("pluginNotice").textContent,/not connected/);assert.equal(requests.length,beforeInfo);

 const githubCalls=()=>requests.filter(r=>r.path==="/api/github-account-preview");
 const openGithub=()=>appCards().find(c=>c.dataset.appId==="github").children[2].children[1].onclick();
 openGithub();assert.equal(get("githubAccountPanel").hidden,false);assert.equal(githubCalls().length,0);
 get("githubAccountRepo").value="user/repo";get("githubAccountRepo").oninput();
 await get("githubAccountPreview").onclick();assert.equal(githubCalls().length,0);
 get("githubAccountConsent").checked=true;await get("githubAccountPreview").onclick();
 assert.deepEqual(JSON.parse(githubCalls()[0].body),{repo:"user/repo",consent:true});
 assert.equal(get("githubAccountConsent").checked,false);assert.match(get("githubAccountResult").textContent,/private/);
 assert.equal(get("messages").children.length,1);
 let resolveGitHub;nextGithubPreview=()=>new Promise(r=>{resolveGitHub=r});
 get("githubAccountConsent").checked=true;const ghPending=get("githubAccountPreview").onclick();
 await settle();get("githubAccountClose").onclick();resolveGitHub({ok:true,text:"private late response"});await ghPending;
 assert.equal(get("githubAccountResult").textContent,"");assert.equal(get("githubAccountRepo").value,"");
 assert.equal(githubCalls().length,2);
 assert.match(get("toolSummary").textContent,/13 built-in tool groups · 13 enabled · 28 planned/);
 assert.ok(pluginCard("xlsx-preview"));
 assert.ok(fs.readFileSync("index.html","utf8").includes('data-prompt=\'/power3 {"line_voltage_rms_v":415,"line_current_rms_a":10,"power_factor":0.8,"pf_type":"lagging"}\''));
 assert.ok(pluginCard("pdf-preview"));assert.match(pluginCard("pdf-preview").children.map(c=>c.textContent).join(" "),/POSIX only/);
 assert.ok(pluginCard("pptx-preview"));assert.ok(fs.readFileSync("index.html","utf8").includes('data-prompt=\'/pptx {"file":"slides.pptx"}\''));
 assert.ok(pluginCard("docx-preview"));assert.ok(fs.readFileSync("index.html","utf8").includes('data-prompt=\'/docx {"file":"report.docx"}\''));
 assert.ok(pluginCard("github-public"));assert.match(pluginCard("github-public").children.map(c=>c.textContent).join(" "),/api.github.com/);
 assert.ok(fs.readFileSync("index.html","utf8").includes('data-prompt="/github owner/repo"'));
 assert.match(fs.readFileSync("index.html","utf8"),/data-prompt='\/xlsx \{"file":"report.xlsx","sheet":1\}'/);
 assert.equal(get("pluginPlanned").children.some(c=>c.children.some(n=>n.tagName==="button")),false);
 for(const id of ["team-chat","meetings","contacts-crm","maps","shopping","food","health-fitness","budget","translation","study","media-library","workflows"])
  assert.ok(get("pluginPlanned").children.some(c=>c.dataset.pluginId===id));
 assert.equal(pluginCalls(),beforePlugin);
 get("pluginSearch").value="engineering";get("pluginSearch").oninput();
 assert.equal(get("pluginBuiltins").children.length,1);assert.equal(get("pluginPlanned").children.length,1);
 get("pluginSearch").value="";get("pluginSearch").oninput();
 assert.match(pluginCard("notes").children.map(c=>c.textContent).join(" "),/approve once/);
 const oldPluginButton=pluginToggle("calculator");
 await oldPluginButton.onclick();assert.equal(pluginCalls(),beforePlugin+1);
 let pluginBody=JSON.parse(requests.filter(r=>r.path==="/api/plugin-preferences").at(-1).body);
 assert.deepEqual(pluginBody,{id:"calculator",enabled:false,revision:0});
 assert.equal(pluginToggle("calculator").textContent,"Enable");
 assert.match(get("pluginNotice").textContent,/confirmed/);
 await oldPluginButton.onclick();assert.equal(pluginCalls(),beforePlugin+1); // stale card ignored
 rejectPluginPrefs=true;await pluginToggle("calculator").onclick();rejectPluginPrefs=false;
 assert.equal(pluginToggle("calculator").textContent,"Enable");assert.match(get("pluginNotice").textContent,/not confirmed/);
 // Another client changed revision before this click. Refresh truth, no retry.
 status.plugins={...status.plugins,revision:status.plugins.revision+1};
 const beforeStale=pluginCalls();await pluginToggle("calculator").onclick();assert.equal(pluginCalls(),beforeStale+1);
 assert.equal(pluginToggle("calculator").textContent,"Enable");assert.match(get("pluginNotice").textContent,/not confirmed/);
 await pluginToggle("calculator").onclick();assert.equal(pluginToggle("calculator").textContent,"Disable");
 // A pending action is removed once a disabled plugin is confirmed.
 run('showProposal({id:"fixture",digest:"fixture",action:"new_note",payload:{title:"synthetic"}})');
 await pluginToggle("notes").onclick();assert.equal(run("pending"),null);assert.equal(get("pending").hidden,true);
 await pluginToggle("notes").onclick();
 // Planned fake-ready or malformed schema fails closed; refresh removes controls.
 const goodPlugins=status.plugins;
 status.plugins={...goodPlugins,plugins:goodPlugins.plugins.map(p=>p.id==="github"?{...p,enabled:true,configurable:true,state:"available"}:p)};
 await run("refresh()");assert.equal(run("pluginCatalog"),null);assert.match(get("pluginSummary").textContent,/unavailable/i);
 assert.equal(get("pluginBuiltins").children.length,0);assert.equal(get("pluginPlanned").children.length,0);
 for(const badCommand of ["/power3;open","/3power","/power3 arg","/power_3"]){
  status.plugins={...goodPlugins,plugins:goodPlugins.plugins.map(p=>p.id==="calculator"?{...p,commands:[badCommand]}:p)};
  await run("refresh()");assert.equal(run("pluginCatalog"),null);
 }
 status.plugins=goodPlugins;await run("refresh()");
 // Stop disables the controls. Old clicks cannot change server settings.
 const oldStopPlugin=pluginToggle("calculator");await get("stopAll").onclick();
 assert.equal(pluginToggle("calculator").disabled,true);const stopPluginCount=pluginCalls();
 await oldStopPlugin.onclick();assert.equal(pluginCalls(),stopPluginCount);
 await get("resume").onclick();assert.equal(pluginToggle("calculator").disabled,false);
 get("closeDrawer").onclick();assert.equal(get("pluginsPanel").hidden,true);
 get("showLive").onclick();assert.equal(get("seyviWidget").hidden,false);assert.equal(get("drawer").hidden,true);get("seyviDetailsButton").onclick();get("seyviScreen").onclick();assert.equal(get("drawer").hidden,false);assert.equal(get("preview").srcObject,null);assert.equal(Boolean(pickerResolve),false);
 get("closeDrawer").onclick();assert.equal(get("drawer").hidden,true);
 get("seyviDetailsButton").onclick();await get("seyviArea").onclick();assert.equal(get("drawer").hidden,false);assert.equal(get("preview").srcObject,null);assert.equal(Boolean(pickerResolve),false);assert.match(get("ocrRegionStatus").textContent,/Choose a window first/);
 get("closeDrawer").onclick();assert.equal(get("drawer").hidden,true);
 get("seyviScreen").onclick();const selecting=get("share").onclick();assert.equal(get("captureBadge").textContent,"Picking");const late=makeStream();get("quickStopShare").onclick();pickerResolve(late);await selecting;assert.equal(late.track.readyState,"ended");assert.equal(get("preview").srcObject,null);assert.equal(get("captureBadge").hidden,true);
 get("demoStream").onclick();const stream=get("preview").srcObject;assert.equal(stream.track.readyState,"live");get("closeDrawer").onclick();assert.equal(get("captureBadge").hidden,false);assert.equal(get("seyviStop").hidden,false);get("seyviStop").onclick();assert.equal(stream.track.readyState,"ended");
 assert.equal(/id="taskMode"|id="chatMode"/.test(fs.readFileSync("index.html","utf8")),false);assert.match(fs.readFileSync("index.html","utf8"),/data-prompt="\/note Title/);
 get("toggleTools").onclick();assert.equal(get("toolsMenu").hidden,false);assert.equal(get("toggleTools").attributes["aria-expanded"],"true");
 get("showGatewayConsent").onclick();assert.equal(get("toolsMenu").hidden,true);assert.equal(get("cloudWarning").hidden,false);
 get("remoteConsent").checked=true;get("mode").value="offline";get("mode").onchange();assert.equal(get("cloudWarning").hidden,true);assert.equal(get("remoteConsent").checked,false);
 get("mode").value="gateway";get("mode").onchange();assert.equal(get("cloudWarning").hidden,false);assert.equal(get("remoteConsent").checked,false);
 get("mode").value="auto";get("mode").onchange();assert.equal(get("cloudWarning").hidden,true);
 get("profileMenu").hidden=true;get("profileButton").onclick();assert.equal(get("profileMenu").hidden,false);get("showSettings").onclick();assert.equal(get("drawerTitle").textContent,"Settings");get("closeDrawer").onclick();

 get("seyviScreen").onclick();get("demoStream").onclick();get("observe").checked=true;
 // Portrait & landscape captures preserve aspect ratio with both axes bounded.
 const pv=get("preview");pv.videoWidth=1080;pv.videoHeight=1920;
 assert.equal(run("currentFrame()"),"synthetic");
 assert.deepEqual([captureCanvases.at(-1).width,captureCanvases.at(-1).height],[540,960]);
 assert.equal(captureCanvases.at(-1).canvas.width,0);assert.equal(captureCanvases.at(-1).canvas.height,0);
 pv.videoWidth=3840;pv.videoHeight=2160;run("currentFrame()");
 assert.deepEqual([captureCanvases.at(-1).width,captureCanvases.at(-1).height],[960,540]);
 assert.equal(run("frameDimensions(2,1000)"),null);assert.equal(run("frameDimensions(5000,20000)"),null);
 pv.videoWidth=640;pv.videoHeight=360;pv.readyState=1;
 assert.throws(()=>run("currentFrame()"),/ready/);pv.readyState=4;
 const savedPreview=pv.srcObject;pv.srcObject=makeStream();
 assert.throws(()=>run("currentFrame()"),/ready/);pv.srcObject=savedPreview;
 captureMime="image/png";assert.throws(()=>run("currentFrame()"),/encoding/);captureMime="image/jpeg";
 assert.equal(captureCanvases.at(-1).canvas.width,0);
 frameValue="x".repeat(900001);assert.throws(()=>run("currentFrame()"),/large/);frameValue="synthetic";
 const stamp1=await run("captureDigest(captureFrame())");pv.videoWidth=1280;pv.videoHeight=720;
 const stamp2=await run("captureDigest(captureFrame())");assert.notEqual(stamp1,stamp2);
 pv.videoWidth=640;pv.videoHeight=360;
 await run("observeOnce()");await run("observeOnce()");assert.equal(requests.filter(r=>r.path==="/api/vision").length,1);
 assert.match(get("visionStatus").textContent,/unchanged/);
 assert.equal(run("observationStats.attempts"),2);assert.equal(run("observationStats.dispatched"),1);
 assert.equal(run("observationStats.duplicate"),1);assert.equal(run("observationStats.matched"),1);
 assert.equal(run("observationStats.capture.length"),2);assert.equal(run("observationStats.roundTrip.length"),1);
 assert.match(get("observationMetrics").textContent,/identical skipped 1/);
 // Change during a slow inference: the response is explicitly historical,
 // not mislabeled as a current-screen analysis. No concurrent request.
 frameValue="changed-one";let releaseObservation,enteredObservation;
 const entered=new Promise(r=>{enteredObservation=r});
 nextVision=()=>new Promise(r=>{releaseObservation=r;enteredObservation()});
 const inFlight=run("observeOnce()");await entered;
 const beforeConcurrent=requests.filter(r=>r.path==="/api/vision").length;
 await run("observeOnce()");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,beforeConcurrent);
 await new Promise(r=>setTimeout(r,35));
 frameValue="changed-two";releaseObservation();await inFlight;
 assert.equal(run("observationStats.historical"),1);assert.equal(run("observationStats.busyChecks"),1);
 assert.ok(run("observationStats.roundTrip.at(-1)")>=25);
 assert.equal(run("observationStats.recheck.length"),2);
 console.error(JSON.stringify({fixture:"35ms simulated transport hold",capture_hash_ms:run("observationStats.capture.at(-1)"),request_roundtrip_ms:run("observationStats.roundTrip.at(-1)"),recheck_ms:run("observationStats.recheck.at(-1)")}));
 assert.match(get("observationMetrics").textContent,/Not video FPS or model-only latency/);
 assert.match(get("visionStatus").textContent,/Earlier sampled frame/);
 const historicalStatus=get("visionStatus").textContent;
 await run("refresh()");assert.equal(get("visionStatus").textContent,historicalStatus);
 assert.match(get("visionText").textContent,/Age [0-9]+ ms/);
 await run("observeOnce()");
 assert.match(get("visionStatus").textContent,/Sample still matches/);
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,beforeConcurrent+1);
 // A transport failure pauses instead of silently retrying.
 frameValue="changed-three";nextVision=async()=>{throw Error("fixture transport failure")};
 await run("observeOnce()");assert.equal(get("observe").checked,false);
 assert.match(get("visionStatus").textContent,/paused after an error/);
 assert.equal(run("observationStats.errors"),1);
 // Numeric-only bounded counters: no raw media, no digest, no saved history.
 assert.equal(run("Object.values(observationStats).every(x=>typeof x==='number'||(Array.isArray(x)&&x.every(n=>typeof n==='number')))"),true);
 assert.equal(run("(()=>{const fake=newObservationStats();const original=observationStats;observationStats=fake;for(let i=0;i<40;i++)observeMetric(fake,'capture',i);const summary = [fake.capture.length,fake.capture[0],observationMedian(fake.capture)];observationStats=original;return summary.join(',')})()"),"32,8,24 ms");
 const beforeMetricsStore=JSON.stringify([...store]);
 assert.equal(beforeMetricsStore.includes("observationStats"),false);
 assert.equal(beforeMetricsStore.includes("changed-three"),false);
 // Drive the real self-scheduler with controlled fake timeout callbacks.
 let scheduled=new Map(),timerSerial=100;
 const realTimeout=ctx.setTimeout,realClear=ctx.clearTimeout;
 ctx.setTimeout=(fn,ms)=>{const id=++timerSerial;scheduled.set(id,{fn,ms});return id};
 ctx.clearTimeout=id=>scheduled.delete(id);
 get("observe").checked=true;get("observe").onchange();
 for(const deadline=performance.now()+2500;!scheduled.size&&performance.now()<deadline;)await new Promise(r=>setTimeout(r,5));
 assert.equal(scheduled.size,1);
 const [timer,scheduledStep]=[...scheduled][0];assert.ok(scheduledStep.ms>=750&&scheduledStep.ms<=2000);
 scheduled.delete(timer);frameValue="changed-four";scheduledStep.fn();
 for(const deadline=performance.now()+2500;!scheduled.size&&performance.now()<deadline;)await new Promise(r=>setTimeout(r,5));
 assert.equal(scheduled.size,1);
 // Adaptive idle pacing is a browser sample schedule, not video FPS. Only
 // three consecutive genuinely duplicate samples extend the delay.
 const waitForSample=async()=>{
  const deadline=performance.now()+2500;
  while(!scheduled.size&&performance.now()<deadline)await new Promise(r=>setTimeout(r,5));
  assert.equal(scheduled.size,1);
  return [...scheduled][0];
 };
 const tick=async()=>{const [id,step]=await waitForSample();scheduled.delete(id);step.fn();return (await waitForSample())[1].ms};
 const beforeIdle=requests.filter(r=>r.path==="/api/vision").length;
 const laps=[await tick(),await tick(),await tick()];
 assert.ok(laps.slice(0,2).every(ms=>ms>=750&&ms<=2000));
 assert.ok(laps[2]>3500&&laps[2]<=4000,"Three duplicate samples must back off");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,beforeIdle);
 frameValue="idle-change";const changedDelay=await tick();
 assert.ok(changedDelay>=750&&changedDelay<=2000,"Changed sample restores normal cadence");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,beforeIdle+1);
 const cancelled=[...scheduled][0][1].fn;
 get("observe").checked=false;get("observe").onchange();assert.equal(scheduled.size,0);
 const countBeforeStop=requests.filter(r=>r.path==="/api/vision").length;
 cancelled();await settle();assert.equal(requests.filter(r=>r.path==="/api/vision").length,countBeforeStop);
 assert.equal(scheduled.size,0);
 // A queued cancelled callback cannot clear a fresh generation's timer.
 get("observe").checked=true;get("observe").onchange();
 const [freshTimer,freshStep]=await waitForSample();
 assert.ok(freshStep.ms>=750&&freshStep.ms<=2000);
 const afterRestart=requests.filter(r=>r.path==="/api/vision").length;
 cancelled();await settle();
 assert.equal(run("observationTimer"),freshTimer,"Stale callback clobbered the new timer");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,afterRestart);
 get("observe").checked=false;get("observe").onchange();assert.equal(scheduled.size,0);
 freshStep.fn();await settle();assert.equal(scheduled.size,0);
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,afterRestart);
 console.error(JSON.stringify({fixture:"controlled scheduler",duplicate_delays_ms:laps,changed_delay_ms:changedDelay,idle_requests:0,changed_requests:1,stale_callback_refused:true}));
 ctx.setTimeout=realTimeout;ctx.clearTimeout=realClear;
 frameValue="synthetic";
 // User screen question supersedes background sample, but does not issue
 // a second model request until the first HTTP response settles.
 async function heldSample(value){
  frameValue=value;get("observe").checked=true;
  let entered,release;
  const ready=new Promise(r=>entered=r);
  nextVision=()=>new Promise(r=>{release=r;entered()});
  const task=run("observeOnce()");await ready;
  return {task,release}
 }
 const held=await heldSample("priority-old");
 const oldCount=requests.filter(r=>r.path==="/api/vision").length;
 const askPriority=run('send("/screen latest question")');await settle();
 assert.equal(get("observe").checked,false);
 assert.equal(get("visionText").textContent,"");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,oldCount);
 await new Promise(r=>setTimeout(r,35));
 frameValue="priority-new";held.release();await held.task;await askPriority;
 assert.ok(run("observationStats.userPauses")>=1);
 assert.ok(run("observationStats.drain.at(-1)")>=25);
 console.error(JSON.stringify({fixture:"35ms simulated user priority drain hold",pause_drain_ms:run("observationStats.drain.at(-1)")}));
 assert.ok(run("observationStats.superseded")>=1);
 const latestVision=requests.filter(r=>r.path==="/api/vision").at(-1);
 assert.equal(JSON.parse(latestVision.body).frame,"priority-new");
 assert.equal(JSON.parse(latestVision.body).prompt,"latest question");
 assert.equal(get("visionText").textContent,"");
 // The same priority applies to a user typed request. Cancellation while
 // draining never sends its message (nor a remote approval) afterwards.
 const heldChat=await heldSample("held-chat");
 const beforeChat=requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length;
 const queuedChat=run('send("cancel queued user chat")');await settle();
 assert.equal(get("observe").checked,false);assert.equal(get("cancelReply").hidden,false);
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,beforeChat);
 get("cancelReply").onclick();heldChat.release();await heldChat.task;await queuedChat;
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,beforeChat);
 // Fresh explicit message dispatches once when the predecessor finishes.
 const heldSend=await heldSample("held-send");
 const explicitSend=run('send("priority user chat")');await settle();
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,beforeChat);
 heldSend.release();await heldSend.task;await explicitSend;
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,beforeChat+1);
 // A manual request canceled by Stop during the drain must not capture
 // or dispatch even if the earlier HTTP reply arrives late.
 const heldStop=await heldSample("held-stop"),oldStopCount=requests.filter(r=>r.path==="/api/vision").length;
 const waitStop=run('send("/show a target")');await settle();
 get("stopShare").onclick();
 assert.equal(run("observationStats.attempts"),0);
 assert.match(get("observationMetrics").textContent,/Cleared/);
 // Reopen synthetic sharing before the old request resolves. Old callbacks
 // must not leak their numeric history into the new sharing session.
 get("demoStream").onclick();heldStop.release();await heldStop.task;await waitStop;
 assert.equal(run("observationStats.attempts"),0);assert.equal(run("observationStats.roundTrip.length"),0);
 assert.equal(run("observationStats.drain.length"),0);
 assert.match(get("observationMetrics").textContent,/Cleared/);
 get("stopShare").onclick();
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,oldStopCount);
 assert.equal(get("preview").srcObject,null);
 get("newChat").onclick();get("demoStream").onclick();frameValue="synthetic";
 // Manual answers are tied to their sampled frame, even if a slow response
 // arrives after source contents or dimensions change.
 await run('askScreen("stable screen")');
 assert.match(run("latestReply"),/Sample matched the last checked frame/);
 nextVision=async()=>{frameValue="manual change"};
 await run('askScreen("changing screen")');
 assert.match(run("latestReply"),/Earlier sampled frame/);
 assert.match(run("latestReply"),/Age at recheck [0-9]+ ms/);
 frameValue="manual same bytes";nextVision=async()=>{pv.videoWidth=1280;pv.videoHeight=720};
 await run('askScreen("resized screen")');assert.match(run("latestReply"),/Earlier sampled frame/);
 pv.videoWidth=640;pv.videoHeight=360;frameValue="synthetic";
 get("observe").checked=true;await run("observeOnce()");
 status.models.vision_available=false;await run("refresh()");
 assert.equal(get("observe").checked,false);assert.equal(get("visionText").textContent,"");
 assert.match(get("visionStatus").textContent,/unavailable; observation paused/);
 status.models.vision_available=true;await run("refresh()");
 assert.equal(get("observe").checked,false);
 get("newChat").onclick();get("demoStream").onclick();

 // Start a fake voice availability query, stop before it resolves, confirm no speech starts.
 run('voiceAvailability=()=>new Promise(r=>{globalThis.finishVoice=r})');
 const voice=get("listen").onclick();assert.equal(get("micBadge").hidden,false);
 await get("stopAll").onclick();run('finishVoice("available")');await voice;
 assert.equal(get("micBadge").hidden,true);assert.equal(get("send").disabled,true);
 assert.equal(get("captureBadge").hidden,true);await get("resume").onclick();assert.equal(get("send").disabled,false);
 // The WAV encoder outputs canonical 16k mono bytes, without playback or real audio.
 const encoded=run('wavFromChunks([new Float32Array([0,0.5,-0.5])],3)');
 const buffer=Buffer.from(encoded,'base64');assert.equal(buffer.toString('ascii',0,4),'RIFF');assert.equal(buffer.readUInt32LE(24),16000);assert.equal(buffer.readUInt32LE(40),6);assert.equal(buffer.readInt16LE(46),16384);assert.equal(buffer.readInt16LE(48),-16384);
 // Cancel a pending microphone-picker promise; any subsequently granted tracks stop.
 window.AudioContext=function(){};window.AudioWorkletNode=function(){};
 run('voiceAvailability=async()=>"whisper"');
 const pendingMic=get("seyviMic").onclick();await settle();assert.equal(typeof micResolve,"function");
 get("seyviStop").onclick();const lateMic=makeStream();micResolve(lateMic);await pendingMic;assert.equal(lateMic.track.readyState,"ended");
 // Exercise the actual microphone worklet callback with a synthetic, local stream.
 class FakeAudioContext{constructor(){this.sampleRate=16000;this.audioWorklet={addModule:async()=>{}};this.destination={}}
   createMediaStreamSource(){return {connect(){},disconnect(){}}}createGain(){return {gain:{value:1},connect(){},disconnect(){}}}async resume(){}async close(){}}
 class FakeAudioWorkletNode{constructor(){this.port={onmessage:null}}connect(){}disconnect(){}}
 ctx.AudioContext=window.AudioContext=FakeAudioContext;ctx.AudioWorkletNode=window.AudioWorkletNode=FakeAudioWorkletNode;
 const mockMic=get("seyviMic").onclick();await settle();const syntheticMic=makeStream();micResolve(syntheticMic);await mockMic;
 assert.equal(get("seyviWave").hidden,false);assert.equal(get("seyviStop").hidden,false);
 run('seyviLastMeter=-1000;dictation.node.port.onmessage({data:new Float32Array(128).fill(.5)})');
 assert.equal(get("seyviBar4").attributes["data-level"],"5");
 get("seyviClose").onclick();assert.equal(get("seyviWidget").hidden,false);
 docEvents.keydown({key:"Escape",preventDefault(){}});
 assert.equal(syntheticMic.track.readyState,"ended");assert.equal(get("seyviWave").hidden,true);
 assert.equal(get("seyviBar4").attributes["data-level"],"0");
 // Artificial concurrent media tracks: screen remains authorized and
 // observation can run while explicitly recording. Audio never enters vision.
 let speechCalls=0,cancelSpeechCalls=0,utterance=null;
 window.speechSynthesis={getVoices:()=>[{name:"Fixture",lang:"en-IN",localService:true}],cancel(){cancelSpeechCalls++},speak(u){speechCalls++;utterance=u}};
 ctx.SpeechSynthesisUtterance=function(text){this.text=text};
 run('tts=window.speechSynthesis.getVoices();latestReply="Synthetic spoken reply"');
 get("voice").value="0";get("speak").onclick();assert.equal(speechCalls,1);
 assert.match(get("ttsStatus").textContent,/queued/);assert.equal(get("seyviStopSpeech").disabled,false);assert.match(get("seyviState").textContent,/Speech pending/);
 const lateStart=utterance.onstart,lateEnd=utterance.onend;utterance.onstart();assert.match(get("ttsStatus").textContent,/reports local reply speech started/);
 get("seyviStopSpeech").onclick();assert.equal(run("replySpeech"),null);assert.equal(get("seyviStopSpeech").disabled,true);
 const stoppedSpeechStatus=get("ttsStatus").textContent;lateStart();lateEnd();assert.equal(get("ttsStatus").textContent,stoppedSpeechStatus);
 get("speak").onclick();assert.equal(speechCalls,2);const secondUtterance=utterance;lateEnd();assert.equal(run("replySpeech.utterance")===secondUtterance,true);
 get("voice").onchange();assert.equal(run("replySpeech"),null);
 get("speak").onclick();assert.equal(speechCalls,3);utterance.onstart();
 get("speak").onclick();assert.equal(run("replySpeech"),null);
 // Deterministic queued timeout: invoke the exact scheduled callback.
 const realSpeechTimeout=ctx.setTimeout,realSpeechClear=ctx.clearTimeout;let speechTimeout=null;
 ctx.setTimeout=(fn,ms)=>{assert.equal(ms,3000);speechTimeout=fn;return 4242};ctx.clearTimeout=id=>{assert.equal(id,4242)};
 get("speak").onclick();assert.equal(speechCalls,4);assert.ok(speechTimeout);speechTimeout();assert.equal(run("replySpeech"),null);assert.match(get("ttsStatus").textContent,/did not start within three seconds/);
 ctx.setTimeout=realSpeechTimeout;ctx.clearTimeout=realSpeechClear;
 get("speak").onclick();assert.equal(speechCalls,5);
 get("demoStream").onclick();const simultaneousScreen=get("preview").srcObject;
 get("seyviStopSpeech").onclick();assert.equal(simultaneousScreen.track.readyState,"live");
 get("speak").onclick();assert.equal(speechCalls,6);
 const simultaneousMicStart=get("seyviMic").onclick();assert.ok(cancelSpeechCalls>=2);
 await settle();const simultaneousMic=makeStream();micResolve(simultaneousMic);await simultaneousMicStart;
 assert.equal(get("seyviMuteMic").disabled,false);assert.equal(get("seyviStopScreen").disabled,false);
 assert.equal(simultaneousScreen.track.readyState,"live");assert.equal(simultaneousMic.track.readyState,"live");
 get("speak").onclick();assert.equal(speechCalls,6);assert.match(get("voiceStatus").textContent,/paused while/);
 frameValue="concurrent-observation";get("observe").checked=true;
 await run("observeOnce()");
 const simultaneousVision=JSON.parse(requests.filter(r=>r.path==="/api/vision").at(-1).body);
 assert.deepEqual(Object.keys(simultaneousVision).sort(),["allow_local","frame","prompt"]);
 assert.equal(simultaneousMic.track.readyState,"live");
 get("seyviMuteMic").onclick();assert.equal(simultaneousMic.track.readyState,"ended");
 assert.equal(simultaneousScreen.track.readyState,"live");assert.equal(get("observe").checked,true);
 // Stop screen independently while another mic session is active; finish
 // dictation preserves existing typed text and presents an explicit append.
 get("prompt").value="typed draft";
 const secondMicStart=get("seyviMic").onclick();await settle();const secondMic=makeStream();micResolve(secondMic);await secondMicStart;
 get("seyviStopScreen").onclick();assert.equal(simultaneousScreen.track.readyState,"ended");assert.equal(secondMic.track.readyState,"live");
 run("dictation.node.port.onmessage({data:new Float32Array(5000).fill(.2)})");
 nextTranscribe=async()=>({ok:true,text:"local spoken text"});
 const chatCountBeforeTranscript=requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length;
 await get("seyviMic").onclick();
 assert.equal(secondMic.track.readyState,"ended");assert.equal(get("prompt").value,"typed draft");
 assert.equal(get("transcriptReview").hidden,false);assert.equal(get("transcriptText").textContent,"local spoken text");
 get("appendTranscript").onclick();assert.equal(get("prompt").value,"typed draft\nlocal spoken text");
 assert.equal(get("transcriptReview").hidden,true);
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,chatCountBeforeTranscript);
 const finishedId=JSON.parse(requests.filter(r=>r.path==="/api/transcribe").at(-1).body).request_id;
 assert.match(finishedId,/^[0-9a-f]{32}$/);
 // A canceled transcribe carries its exact ID, and its late result never
 // replaces a new recording or draft. No global speech-cancel payload.
 const thirdMicStart=get("seyviMic").onclick();await settle();const thirdMic=makeStream();micResolve(thirdMic);await thirdMicStart;
 run("dictation.node.port.onmessage({data:new Float32Array(5000).fill(.2)})");
 let oldVoiceFinish;nextTranscribe=()=>new Promise(r=>{oldVoiceFinish=r});
 const heldVoice=get("seyviMic").onclick();while(!oldVoiceFinish)await settle();
 const canceledId=JSON.parse(requests.filter(r=>r.path==="/api/transcribe").at(-1).body).request_id;
 assert.notEqual(canceledId,finishedId);get("seyviMuteMic").onclick();
 assert.deepEqual(JSON.parse(requests.filter(r=>r.path==="/api/cancel-speech").at(-1).body),{request_id:canceledId});
 const fourthMicStart=get("seyviMic").onclick();await settle();const fourthMic=makeStream();micResolve(fourthMic);await fourthMicStart;
 oldVoiceFinish({ok:true,text:"obsolete transcript"});await heldVoice;
 assert.equal(fourthMic.track.readyState,"live");assert.equal(run("dictation.phase"),"recording");
 assert.equal(get("transcriptReview").hidden,true);
 get("seyviMuteMic").onclick();
 // Global stop clears staged transcript and media, never posts it.
 run('reviewTranscript("discarded private draft","typed draft")');assert.equal(get("transcriptReview").hidden,false);
 get("seyviStop").onclick();assert.equal(get("transcriptReview").hidden,true);assert.equal(run("pendingTranscript"),null);
 // An app-launch phrase from a final transcript remains editable, never
 // posts by itself. User correction is the only submitted text. The existing
 // review card is separate from Send and denial cannot launch.
 get("prompt").value="";get("mode").value="offline";get("mode").onchange();
 const voiceAppBefore=requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream"||r.path==="/api/approval").length;
 run('reviewTranscript("open calculator","")');assert.equal(get("prompt").value,"open calculator");
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream"||r.path==="/api/approval").length,voiceAppBefore);
 get("prompt").value="open notepad";get("prompt").oninput();
 chatReplies.push(async()=>({ok:true,text:"Review opening notepad. No app has been launched.",route:"approval required",latency_ms:1,
  proposal:{id:"voice-app",digest:"fixture-digest",action:"open_app",payload:{app:"notepad"}}}));
 await run('send($("prompt").value)');
 assert.equal(JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body).prompt,"open notepad");
 assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream"||r.path==="/api/approval").length,voiceAppBefore+1);
 assert.equal(get("pending").hidden,false);assert.equal(run("pending.payload.app"),"notepad");
 approvalReplies.push(async()=>({ok:true,text:"Action denied. Nothing changed.",route:"denied",latency_ms:1}));
 await run("handleApproval(false)");
 assert.equal(JSON.parse(requests.filter(r=>r.path==="/api/approval").at(-1).body).approve,false);
 assert.equal(get("pending").hidden,true);
 get("prompt").value="";frameValue="synthetic";delete window.speechSynthesis;run("tts=[]");
 // Starting a separate conversation revokes both capture scopes; the old stream
 // and any microphone permission that arrives late must not leak into it.
 get("demoStream").onclick();const oldChatStream=get("preview").srcObject;
 const chatMic=get("listen").onclick();await settle();
 get("newChat").onclick();const oldChatMic=makeStream();micResolve(oldChatMic);await chatMic;
 assert.equal(oldChatStream.track.readyState,"ended");assert.equal(oldChatMic.track.readyState,"ended");
 assert.equal(get("captureBadge").hidden,true);assert.equal(get("micBadge").hidden,true);
 // Changing a project revokes capture even during pending screen permission.
 const projectPicker=get("share").onclick();get("project").value="other";get("project").onchange();
 const oldProjectScreen=makeStream();pickerResolve(oldProjectScreen);await projectPicker;
 assert.equal(oldProjectScreen.track.readyState,"ended");assert.equal(get("preview").srcObject,null);
 // Background status detects a removed/replaced project as well.
 get("demoStream").onclick();const removedProjectStream=get("preview").srcObject;
 status={...status,projects:["demo"]};await run("refresh()");
 assert.equal(removedProjectStream.track.readyState,"ended");assert.equal(get("captureBadge").hidden,true);
 // Local PCM envelope drives the five visual bars, with silence and reset.
 run('resetSeyviMeter();sampleSeyviMeter(new Float32Array([0,0]),100);sampleSeyviMeter(new Float32Array([0.5,-0.5]),200)');
 assert.equal(get("seyviBar3").attributes["data-level"],"0");assert.equal(get("seyviBar4").attributes["data-level"],"5");
 run('sampleSeyviMeter(new Float32Array([1,-1]),210)');assert.equal(get("seyviBar3").attributes["data-level"],"0");
 run('resetSeyviMeter()');for(let i=0;i<5;i++)assert.equal(get("seyviBar"+i).attributes["data-level"],"0");
 assert.equal(get("seyviWave").hidden,true);
 // Explicit visual annotation: structured output is data, and never an action.
 assert.equal(run('parseAnnotation(null)'),null);
 assert.equal(run(`parseAnnotation('{"label":"x","box":[-1,0,50,50]}')`),null);
 assert.equal(run(`parseAnnotation('{"label":"x","box":[0,0,4,50]}')`),null);
 assert.equal(run(`parseAnnotation('{"label":"x","box":[0,0,50,50],"action":"click"}')`),null);
 assert.equal(run(`parseAnnotation('{"label":"x","box":[0,0,50.1,50]}')`),null);
 assert.equal(run(`parseAnnotation('{"label":"x","box":[100,0,50,50]}')`),null);
 assert.equal(run(`parseAnnotation('<script>bad</script>')`),null);
 assert.equal(run('JSON.stringify(annotationGeometry([100,200,600,800],640,360))'),JSON.stringify({x:64,y:72,w:320,h:216}));
 assert.equal(run('annotationGeometry([0,0,500,500],0,360)'),null);
 const beforeShow=requests.filter(r=>r.path==="/api/vision").length;
 await run('showTarget("rectangle")');assert.equal(requests.filter(r=>r.path==="/api/vision").length,beforeShow);
 // Valid local model prediction, stable frame: pointer appears in preview.
 get("demoStream").onclick();visionText=JSON.stringify({label:"blue box",box:[100,200,600,800]});
 await run('showTarget("blue rectangle")');
 assert.equal(get("annotationLayer").hidden,false);assert.equal(get("annotationBox").attributes.x,"64");
 assert.equal(get("annotationLayer").attributes.viewBox,"0 0 640 360");
 assert.equal(get("annotationBox").attributes.width,"320");
 assert.match(get("annotationStatus").textContent,/Visual estimate only/);
 const body=JSON.parse(requests.filter(r=>r.path==="/api/vision").at(-1).body);
 assert.equal(body.allow_local,true);assert.match(body.prompt,/Target: blue rectangle/);
 // SVG visibility uses attributes and display style, not just HTML hidden property.
 assert.equal(get("annotationLayer").attributes.hidden,undefined);assert.equal(get("annotationLayer").style.display,"");
 assert.equal(get("annotationBox").hidden,false);assert.equal(get("annotationPointer").hidden,false);
 assert.equal(get("annotationCircle").style.display,"none");
 const styleRequests=requests.filter(r=>r.path==="/api/vision").length;
 get("annotationStyle").value="circle";get("annotationStyle").onchange();
 assert.equal(get("annotationLayer").hidden,true);assert.equal(get("annotationLayer").attributes.hidden,"");
 assert.equal(requests.filter(r=>r.path==="/api/vision").length,styleRequests);
 await run('showTarget("blue rectangle")');
 assert.equal(get("annotationCircle").hidden,false);assert.equal(get("annotationCircle").attributes.cx,"224");
 assert.equal(get("annotationCircle").attributes.cy,"180");assert.equal(get("annotationCircle").attributes.rx,"160");
 assert.equal(get("annotationCircle").attributes.ry,"108");assert.equal(get("annotationBox").hidden,true);assert.equal(get("annotationPointer").hidden,true);
 get("annotationStyle").value="underline";get("annotationStyle").onchange();await run('showTarget("blue rectangle")');
 assert.equal(get("annotationUnderline").hidden,false);assert.equal(get("annotationUnderline").attributes.y1,"288");assert.equal(get("annotationUnderline").attributes.x2,"384");
 assert.equal(get("annotationCircle").hidden,true);
 get("annotationStyle").value="pointer";get("annotationStyle").onchange();await run('showTarget("blue rectangle")');
 assert.equal(get("annotationPointer").hidden,false);assert.equal(get("annotationBox").hidden,true);assert.equal(get("annotationUnderline").hidden,true);
 get("annotationStyle").value="callout";get("annotationStyle").onchange();
 get("annotationCalloutText").getComputedTextLength=()=>9999;
 visionText=JSON.stringify({label:"<svg onload=bad()>",box:[100,200,600,800]});
 await run('showTarget("blue rectangle")');
 assert.equal(get("annotationCallout").hidden,false);assert.equal(get("annotationCalloutText").textContent,"<svg onload=bad()>");
 assert.equal(get("annotationCalloutText").children.length,0);assert.equal(get("annotationCalloutText").attributes.lengthAdjust,"spacingAndGlyphs");assert.ok(Number(get("annotationCalloutText").attributes.textLength)<640);assert.equal(get("annotationPointer").hidden,true);
 assert.equal(get("annotationBox").hidden,false);get("clearMark").onclick();assert.equal(get("annotationCalloutText").textContent,"");
 visionText=JSON.stringify({label:"very long label ".repeat(5),box:[850,850,1000,1000]});
 await run('showTarget("blue rectangle")');
 assert.match(get("annotationCalloutText").textContent,/…$/);
 const bg=get("annotationCalloutBg").attributes;
 assert.ok(Number(bg.x)>=0&&Number(bg.x)+Number(bg.width)<=640&&Number(bg.y)>=0&&Number(bg.y)+Number(bg.height)<=360);
 let resolveStyle;nextVision=()=>new Promise(r=>resolveStyle=r);
 const pendingStyle=run('showTarget("blue rectangle")');while(!resolveStyle){await settle()}
 get("annotationStyle").value="box";get("annotationStyle").onchange();resolveStyle();await pendingStyle;
 assert.equal(get("annotationLayer").hidden,true);assert.equal(get("annotationCalloutText").textContent,"");
 assert.equal(run('annotationGeometry([0,0,50],640,360)'),null);
 assert.equal(run('annotationGeometry([0,0,1001,30],640,360)'),null);
 assert.equal(run('annotationGeometry([0,0,50,50],1,1)'),null);
 assert.equal(run('drawAnnotation({label:"edge",box:[980,980,1000,1000]},640,360,"pointer")'),true);
 assert.match(get("annotationPointer").attributes.transform,/scale\(-1 -1\)$/);
 run("clearAnnotation()");
 visionText=JSON.stringify({label:"blue box",box:[100,200,600,800]});await run('showTarget("blue rectangle")');
 frameValue="changed";await run('checkAnnotation()');assert.equal(get("annotationLayer").hidden,true);
 assert.match(get("annotationStatus").textContent,/screen changed/i);
 // A different frame before completion is rejected; no stale pointer rendered.
 nextVision=async()=>{frameValue="different again"};
 await run('showTarget("blue rectangle")');assert.equal(get("annotationLayer").hidden,true);
 // Mark clears on resize/expiry, explicit clear, and stop.
 await run('showTarget("blue rectangle")');assert.equal(get("annotationLayer").hidden,false);
 get("preview").videoWidth=800;await run('checkAnnotation()');assert.equal(get("annotationLayer").hidden,true);get("preview").videoWidth=640;
 await run('showTarget("blue rectangle")');assert.equal(get("annotationLayer").hidden,false);
 run('activeAnnotation.expires=Date.now()-1');await run('checkAnnotation()');assert.equal(get("annotationLayer").hidden,true);
 await run('showTarget("blue rectangle")');get("clearMark").onclick();assert.equal(get("annotationLayer").hidden,true);
 let resolveVision;nextVision=()=>new Promise(r=>resolveVision=r);
 const pendingShow=run('showTarget("blue rectangle")');
 while(!resolveVision){await settle()}
 get("stopShare").onclick();resolveVision();await pendingShow;
 assert.equal(get("annotationLayer").hidden,true);assert.equal(get("preview").srcObject,null);
 // Clear during inference invalidates the pending prediction without ending the stream.
 get("demoStream").onclick();let resolveCleared;nextVision=()=>new Promise(r=>resolveCleared=r);
 const clearPending=run('showTarget("blue rectangle")');while(!resolveCleared){await settle()}
 get("clearMark").onclick();resolveCleared();await clearPending;
 assert.equal(get("annotationLayer").hidden,true);assert.notEqual(get("preview").srcObject,null);get("stopShare").onclick();
 // A local model with malformed output must not produce guidance.
 get("demoStream").onclick();visionText="I clicked the target";await run('showTarget("blue rectangle")');
 assert.equal(get("annotationLayer").hidden,true);assert.match(get("annotationStatus").textContent,/No valid target/);get("stopShare").onclick();
 // Hold a deliberately slow request that ignores AbortSignal; the next request must
 // own the UI immediately, including its busy state, history and approval proposal.
 get("mode").value="local";
 let resolveFirst,firstSignal,resolveSecond;
 chatReplies.push(opt=>{firstSignal=opt.signal;return new Promise(r=>resolveFirst=r)},()=>new Promise(r=>resolveSecond=r));
 const slow=run('send("Slow first")');await settle();
 assert.equal(get("chatActivity").textContent,"Waiting for reply");
 assert.equal(get("seyviActivity").hidden,false);assert.equal(get("cancelReply").hidden,false);
 get("cancelReply").onclick();assert.equal(firstSignal.aborted,true);assert.equal(get("send").disabled,false);
 assert.match(get("chatActivity").textContent,/provider may still be running/);
 const next=run('send("Fresh second")');await settle();
 resolveFirst({ok:true,text:"STALE RESULT",route:"local Ollama synthetic",latency_ms:1,proposal:{id:"stale",digest:"fake",payload:{}}});await slow;
 assert.equal(get("send").disabled,true);assert.equal(get("cancelReply").hidden,false);
 assert.equal(get("chatActivity").textContent,"Waiting for reply");assert.equal(run("pending"),null);
 assert.equal(get("messages").children.some(c=>c.textContent==="STALE RESULT"),false);
 resolveSecond({ok:true,text:"Fresh result",route:"local Ollama synthetic",latency_ms:2});await next;
 assert.equal(get("send").disabled,false);assert.equal(get("chatActivity").hidden,true);
 assert.equal(run("chatHistory.at(-1).content"),"Fresh result");
 assert.equal(run('chatHistory.some(x=>x.content==="Slow first")'),false);
 // Floating Stop during simultaneous preview and chat aborts the UI wait,
 // closes media and revokes draft consent without claiming provider cancellation.
 get("demoStream").onclick();const interruptStream=get("preview").srcObject;
 let interruptResolve,interruptSignal;
 chatReplies.push(opt=>{interruptSignal=opt.signal;return new Promise(r=>interruptResolve=r)});
 const interruptWait=run('send("Interrupt with preview")');await settle();
 get("prompt").value="keep this draft";get("remoteConsent").checked=true;
 assert.equal(get("seyviStop").hidden,false);get("seyviStop").onclick();
 assert.equal(interruptStream.track.readyState,"ended");assert.equal(interruptSignal.aborted,true);
 assert.equal(get("prompt").value,"keep this draft");assert.equal(get("remoteConsent").checked,false);
 assert.equal(get("send").disabled,false);assert.match(get("chatActivity").textContent,/provider may still be running/);
 interruptResolve({ok:true,text:"OBSOLETE LIVE REPLY",proposal:{id:"old",digest:"old",payload:{}}});await interruptWait;
 assert.equal(run("pending"),null);assert.equal(get("messages").children.some(c=>c.textContent==="OBSOLETE LIVE REPLY"),false);
 // Detached Approve/Deny handlers bind their original generation, even when
 // a proposal with the same id is shown again. Neither may act on a new card.
 const approvalCount=()=>requests.filter(r=>r.path==="/api/approval").length;
 const beforeDetached=approvalCount();
 run('showProposal({id:"old",digest:"old",action:"open_app",payload:{app:"calculator"}})');
 const oldApprove=get("pending").children[2].children[0],oldDeny=get("pending").children[2].children[1];
 run('showProposal({id:"new",digest:"new",action:"open_app",payload:{app:"notepad"}})');
 await oldApprove.onclick();await oldDeny.onclick();
 assert.equal(approvalCount(),beforeDetached);assert.equal(run("pending.id"),"new");
 const newApprove=get("pending").children[2].children[0];
 run("showProposal(pending)"); // same object, changed review generation
 await newApprove.onclick();assert.equal(approvalCount(),beforeDetached);assert.equal(run("pending.id"),"new");
 const repeatedApprove=get("pending").children[2].children[0];
 get("demoStream").onclick();get("seyviStop").onclick();
 await repeatedApprove.onclick();assert.equal(approvalCount(),beforeDetached);assert.equal(run("pending"),null);
 // With the widget explicitly open, Esc discards an unapproved card even
 // without active media. A detached handler cannot re-enable it.
 run('seyviWanted=true;showProposal({id:"escape",digest:"escape",action:"open_app",payload:{app:"notepad"}})');
 assert.equal(get("seyviStop").hidden,false);
 const escapeApprove=get("pending").children[2].children[0];let escapePrevented=false;
 docEvents.keydown({key:"Escape",preventDefault(){escapePrevented=true}});
 assert.equal(escapePrevented,true);assert.equal(run("pending"),null);
 await escapeApprove.onclick();assert.equal(approvalCount(),beforeDetached);
 run("seyviWanted=false;syncSeyvi()");
 // A fresh explicit click after interrupt still submits exactly its own ID.
 run('showProposal({id:"fresh",digest:"fresh-digest",action:"open_app",payload:{app:"calculator"}})');
 const exactButton=get("pending").children[2].children[1];approvalReplies.push(async()=>({ok:true,text:"Denied",route:"denied"}));
 await exactButton.onclick();await exactButton.onclick();
 assert.equal(approvalCount(),beforeDetached+1);assert.equal(JSON.parse(requests.filter(r=>r.path==="/api/approval").at(-1).body).id,"fresh");
 assert.equal(JSON.parse(requests.filter(r=>r.path==="/api/approval").at(-1).body).approve,false);
 get("prompt").value="";
 // Global Stop followed by Resume can accept a fresh query even if the old fetch hangs.
 let lateGlobal;
 chatReplies.push(()=>new Promise(r=>lateGlobal=r));
 const duringStop=run('send("Before global stop")');await settle();
 await get("stopAll").onclick();assert.equal(get("cancelReply").hidden,true);assert.equal(get("send").disabled,true);
 await get("resume").onclick();assert.equal(get("send").disabled,false);
 await run('send("After resume")');
 lateGlobal({ok:true,text:"STALE AFTER STOP",route:"local Ollama synthetic",latency_ms:1});await duringStop;
 assert.equal(get("messages").children.some(c=>c.textContent==="STALE AFTER STOP"),false);
 assert.equal(run("latestReply"),"Default reply");
 // A late failure must not erase an active second request.
 let rejectOld,resolveFresh;
 chatReplies.push(()=>new Promise((_,r)=>rejectOld=r),()=>new Promise(r=>resolveFresh=r));
 const failing=run('send("Late error")');await settle();get("cancelReply").onclick();
 const fresh=run('send("Stay busy")');await settle();rejectOld(Error("STALE ERROR"));await failing;
 assert.equal(get("send").disabled,true);assert.equal(get("messages").children.some(c=>c.textContent==="STALE ERROR"),false);
 resolveFresh({ok:true,text:"Retained",route:"local Ollama synthetic",latency_ms:1});await fresh;
 // Switching selected project during an old request clears context and discards its result.
 let projectLate;chatReplies.push(()=>new Promise(r=>projectLate=r));
 const oldProject=run('send("Old project")');await settle();get("project").value="other";get("project").onchange();
 projectLate({ok:true,text:"STALE PROJECT",route:"local Ollama synthetic",latency_ms:1});await oldProject;
 assert.equal(get("messages").children.some(c=>c.textContent==="STALE PROJECT"),false);
 assert.equal(run("chatHistory.length"),0);assert.equal(get("cancelReply").hidden,true);
 // Progressive answer before final, including UTF-8 codepoints split across chunks.
 get("project").value="demo";get("project").onchange();get("mode").value="local";
 let controller;
 const progressiveBody=new ReadableStream({start(c){controller=c}});
 chatReplies.push(async()=>({ok:true,status:200,headers:{get:()=>"application/x-ndjson"},body:progressiveBody}));
 const progressive=run('send("Stream fixture")');await settle();
 const firstBytes=encodeEvent({type:"delta",text:"Hello தமிழ் "});
 for(const byte of firstBytes)controller.enqueue(Uint8Array.of(byte));
 await settle();
 assert.equal(get("chatActivity").textContent,"Receiving reply");
 assert.equal(get("messages").children.some(c=>c.textContent==="Hello தமிழ் "),true);
 assert.equal(run("chatHistory.length"),0);assert.equal(run("latestReply"),"");
 controller.enqueue(encodeEvent({type:"delta",text:"world"}));
 controller.enqueue(encodeEvent({type:"final",result:{ok:true,text:"Hello தமிழ் world",route:"local Ollama synthetic",latency_ms:2,citations:[{path:"sample.md",text:"evidence"}]}}));
 controller.close();await progressive;
 assert.equal(run("chatHistory.at(-1).content"),"Hello தமிழ் world");
 assert.equal(run("latestReply"),"Hello தமிழ் world");assert.equal(get("chatActivity").hidden,true);
 assert.equal(get("messages").children.filter(c=>c.textContent==="Hello தமிழ் world").length,1);
 // A final error retains only a literal unconfirmed temporary card, not history or TTS.
 const oldHistory=run("chatHistory.length");
 chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"UNVERIFIED PARTIAL"}),encodeEvent({type:"final",result:{ok:false,text:"Model stream interrupted"}})]));
 await run('send("Partial failure")');
 assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("latestReply"),"Hello தமிழ் world");
 assert.equal(get("messages").children.some(c=>c.textContent==="UNVERIFIED PARTIAL"),false);
 assert.match(get("messages").children.at(-1).children[0].textContent,/unconfirmed/i);assert.equal(get("messages").children.at(-1).children[2].textContent,"UNVERIFIED PARTIAL");assert.equal(run("currentSessionChat().records.some(r=>r.result.text==='UNVERIFIED PARTIAL')"),false);
 // Malformed and truncated stream events, mismatch, trailing duplicate final, oversize and invalid UTF-8 all fail without history.
 for(const events of [
  ['{not json}\n'],[encodeEvent({type:"delta",text:"truncated"})],
  [encodeEvent({type:"delta",text:"a"}),encodeEvent({type:"final",result:{ok:true,text:"b"}})],
  [encodeEvent({type:"final",result:{ok:true,text:"valid"}}),encodeEvent({type:"final",result:{ok:true,text:"duplicate"}})],
  ['x'.repeat(1000001)],[Uint8Array.of(0xff,10)],[encodeEvent({type:"delta",text:"x",tool:"untrusted"})]
 ]){
  chatReplies.push(async()=>streamResponse(events));await run('send("Malformed fixture")');
  assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("latestReply"),"Hello தமிழ் world");
  assert.equal(get("send").disabled,false);
 }
 {
 // Synthetic UI regression: a valid final incomplete envelope retains exact
 // visible Markdown/code while remaining outside completed chat context.
 let incompleteController;
 const incompleteBody=new ReadableStream({start(c){incompleteController=c}});
 chatReplies.push(async()=>({ok:true,status:200,headers:{get:()=>"application/x-ndjson"},body:incompleteBody}));
 const incompleteRequest=run('send("Explain DWT code and the validation steps")');await settle();
 const head="## DWT\n**Step** and `code`\n",tail="```python\nprint('<script>bad</script>')",partialText=head+tail;
 incompleteController.enqueue(encodeEvent({type:"delta",text:head}));await settle();
 let live=get("messages").children.at(-1);
 assert.equal(live.attributes["aria-live"],"off");
 assert.equal(live.children[0].className,"reply-markup");
 assert.equal(live.children[0].children[0].tagName,"h4");
 assert.equal(live.children[0].children[1].children[0].tagName,"strong");
 incompleteController.enqueue(encodeEvent({type:"delta",text:tail}));
 await new Promise(r=>setTimeout(r,160));
 live=get("messages").children.at(-1);
 assert.equal(live.children[0].children.at(-1).className,"reply-raw-tail");
 assert.equal(live.children[0].children.at(-1).textContent,tail);
 assert.equal(live.children[0].children.at(-1).children.length,0);
 incompleteController.enqueue(encodeEvent({type:"final",result:{ok:false,incomplete:true,finish_reason:"length",text:partialText,route:"local Ollama synthetic",latency_ms:3,task:{id:"1234567890abcdef12345678",state:"failed",evidence:"failed",requested_mode:"local",route:"local Ollama synthetic",elapsed_ms:3}}}));
 incompleteController.close();await incompleteRequest;
 let incompleteCard=get("messages").children.at(-1);
 assert.match(incompleteCard.className,/incomplete/);
 assert.match(incompleteCard.children[0].children[0].textContent,/Incomplete answer · Reply limit reached/);
 assert.equal(incompleteCard.children[1].children.at(-1).textContent,tail);
 assert.equal(run("chatHistory.length"),oldHistory);
 assert.equal(run("latestReply"),"");
 assert.equal(run("currentSessionChat().records.at(-1).result.text"),partialText);
 assert.equal(run("currentSessionChat().records.at(-1).result.incomplete"),true);
 assert.equal(run("currentSessionChat().records.at(-1).result.ok"),false);
 assert.equal(run("currentSessionChat().reply"),"");
 assert.equal(run("pending"),null);assert.equal(get("chatActivity").hidden,true);
 const retry=incompleteCard.children[0].children.find(x=>x.className==="reply-retry");
 const retryNotice=incompleteCard.children[0].children.find(x=>x.className==="reply-retry-note");
 const oldRetryCount=requests.length;get("prompt").value="Keep my unsent draft";
 retry.onclick();assert.equal(get("prompt").value,"Keep my unsent draft");assert.match(retryNotice.textContent,/draft is kept/);
 get("prompt").value="";get("remoteConsent").checked=true;retry.onclick();
 assert.match(get("prompt").value,/Part 1 only/);assert.match(get("prompt").value,/Explain DWT code and the validation steps/);
 assert.ok(!get("prompt").value.includes("<script>bad"));assert.equal(get("remoteConsent").checked,false);
 assert.equal(requests.length,oldRetryCount); // no model call when preparing draft
 const incompleteChat=run("activeChatId");get("newChat").onclick();
 retry.onclick();assert.equal(get("prompt").value,"");
 run("openSessionChat("+incompleteChat+")");assert.equal(requests.length,oldRetryCount);
 incompleteCard=get("messages").children.at(-1);assert.match(incompleteCard.className,/incomplete/);
 assert.equal(incompleteCard.children[1].children.at(-1).textContent,tail);
 assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("latestReply"),"");
 // Explicit one-use local continuation; old partial stays in transcript and neither part enters implicit history.
 status.models={...status.models,local_available:true,local_model:"sample",local_destination:"http://127.0.0.1:11435"};await run("refresh()");get("mode").value="local";get("prompt").value="";get("remoteConsent").checked=false;
 const contextMeta={phase:"available",original_answer_complete:false,num_ctx:2048,budget_utf8_bytes:2400,estimated_payload_utf8_bytes:600,original_prompt_utf8_bytes:18,prior_answer_utf8_bytes:13,retained_answer_utf8_bytes:13,included_prior_pairs:1,omitted_prior_pairs:0};
 chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Exact partial"}),encodeEvent({type:"final",result:{ok:false,incomplete:true,finish_reason:"length",text:"Exact partial",model:"sample",route:"local Ollama (operator-confirmed offline)",continuation_id:"a".repeat(48),continuation_context:contextMeta}})]));
 await run('send("Synthetic question")');const continuationCard=get("messages").children.at(-1),next=continuationCard.children[0].children.find(x=>x.className==="reply-continue");assert.ok(next);assert.ok(continuationCard.children[0].children.some(x=>x.textContent.includes("all 13 bytes of the previous draft")));const beforeContinue=requests.length;
 get("remoteConsent").checked=true;await next.onclick();assert.equal(requests.length,beforeContinue);get("remoteConsent").checked=false;
 chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Next part"}),encodeEvent({type:"final",result:{ok:true,text:"Next part",model:"sample",route:"local Ollama (operator-confirmed offline)",continuation_context:{...contextMeta,phase:"part_returned",part_end:"stop"}}})]));
 await next.onclick();const continued=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);assert.equal(continued.continuation_id,"a".repeat(48));assert.equal(continued.mode,"local");assert.equal(continued.allow_remote,false);assert.equal(continued.history,undefined);assert.equal(run("currentSessionChat().records.some(r=>r.result.text==='Exact partial'&&r.result.incomplete)"),true);assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("latestReply"),"");assert.equal(run("currentSessionChat().reply"),"");assert.equal(run("currentSessionChat().records.at(-1).result.continuation_context.original_answer_complete"),false);assert.ok(get("messages").children.at(-1).children.some(x=>x.textContent.includes("Original answer remains incomplete")));const afterContinue=requests.length;await next.onclick();assert.equal(requests.length,afterContinue);
 // All documented interruption reasons are allowed; an unknown backend
 // finish_reason is normalized to "unknown", but arbitrary reasons rejected.
 for(const reason of ["timeout","transport_interrupted","missing_final","unknown"]){
  chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Visible part"}),encodeEvent({type:"final",result:{ok:false,incomplete:true,finish_reason:reason,text:"Visible part"}})]));
  await run('send("Reason fixture")');assert.match(get("messages").children.at(-1).className,/incomplete/);
  assert.equal(run("chatHistory.length"),oldHistory);
 }
 for(const invalid of [
  {ok:false,incomplete:true,finish_reason:"length",text:"Different"},
  {ok:true,incomplete:true,finish_reason:"length",text:"Visible part"},
  {ok:false,incomplete:true,finish_reason:"untrusted",text:"Visible part"},
  {ok:false,incomplete:true,finish_reason:"length",text:"Visible part",proposal:{id:"untrusted"}},
  {ok:false,incomplete:"true",finish_reason:"length",text:"Visible part"}
 ]){
  chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Visible part"}),encodeEvent({type:"final",result:invalid})]));
  await run('send("Invalid incomplete fixture")');
  assert.match(get("messages").children.at(-2).textContent,/incomplete reply/i);assert.match(get("messages").children.at(-1).children[0].textContent,/unconfirmed/i);
  assert.equal(run("chatHistory.length"),oldHistory);
  assert.equal(run("pending"),null);
 }
 // A non-streaming gateway reply can be incomplete too; explicit consent
 // still applies to the visible original question only, with no hidden history.
 get("mode").value="gateway";get("mode").onchange();get("remoteConsent").checked=true;
 chatReplies.push(async()=>({ok:false,incomplete:true,finish_reason:"length",text:"Gateway partial"}));
 await run('send("Gateway incomplete fixture")');
 const gatewayIncomplete=get("messages").children.at(-1);
 assert.match(gatewayIncomplete.className,/incomplete/);
 assert.equal(gatewayIncomplete.children[1].textContent,"Gateway partial");
 const gatewaySent=JSON.parse(requests.filter(x=>x.path==="/api/chat").at(-1).body);
 assert.equal(gatewaySent.prompt,"Gateway incomplete fixture");assert.equal(gatewaySent.allow_remote,true);
 assert.equal(gatewaySent.history,undefined);assert.equal(run("chatHistory.length"),oldHistory);
 // Explicit Auto handoff can return a final-only incomplete gateway answer.
 // Its text stays visible and never enters history, continuation or speech.
 const gatewayFinal={ok:false,incomplete:true,finish_reason:"length",text:"Gateway final-only தமிழ்",
  route:"opt-in free gateway (may use cloud)",model:"maus-free",model_identity:"gateway_alias_only"};
 get("mode").value="auto";get("mode").onchange();get("remoteConsent").checked=true;
 chatReplies.push(async()=>streamResponse([encodeEvent({type:"final",result:gatewayFinal})]));
 await run('send("Design synthetic task")');
 assert.match(get("messages").children.at(-1).className,/incomplete/);
 assert.equal(get("messages").children.at(-1).children[1].textContent,gatewayFinal.text);
 const autoSent=JSON.parse(requests.filter(x=>x.path==="/api/chat-stream").at(-1).body);
 assert.equal(autoSent.mode,"auto");assert.equal(autoSent.allow_remote,true);
 assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("localContinuation"),null);assert.equal(run("latestReply"),"");
 // A missing consent or different model/route is not the final-only exception.
 for(const [approved,frame] of [[false,gatewayFinal],[true,{...gatewayFinal,model:"other"}],[true,{...gatewayFinal,continuation_id:"a".repeat(48)}],[true,{...gatewayFinal,route:"local Ollama (operator-confirmed offline)"}]]){
  get("remoteConsent").checked=approved;
  chatReplies.push(async()=>streamResponse([encodeEvent({type:"final",result:frame})]));
  await run('send("Invalid gateway final-only fixture")');
  assert.match(get("messages").children.at(-1).textContent,/Invalid or mismatched incomplete reply/);
  assert.equal(run("chatHistory.length"),oldHistory);assert.equal(run("localContinuation"),null);
 }
 // Even authorized gateway requests with emitted text must match that text.
 get("remoteConsent").checked=true;
 chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Mismatch"}),encodeEvent({type:"final",result:gatewayFinal})]));
 await run('send("Mismatched gateway prefix fixture")');
 assert.match(get("messages").children.at(-2).textContent,/Invalid or mismatched incomplete reply/);
 assert.match(get("messages").children.at(-1).children[0].textContent,/unconfirmed/i);
 assert.equal(run("chatHistory.length"),oldHistory);
 get("mode").value="local";get("mode").onchange();
 get("prompt").value="";
 }
 // Stop during live chunks, immediately start new request; old bytes are ignored.
 let staleController;
 const staleBody=new ReadableStream({start(c){staleController=c}});
 chatReplies.push(async()=>({ok:true,status:200,headers:{get:()=>"application/x-ndjson"},body:staleBody}));
 const staleStream=run('send("Cancel stream")');await settle();
 staleController.enqueue(encodeEvent({type:"delta",text:"old incomplete"}));await settle();
 get("cancelReply").onclick();assert.equal(get("send").disabled,false);
 const freshStream=run('send("After stream cancellation")');await freshStream;
 try{staleController.enqueue(encodeEvent({type:"final",result:{ok:true,text:"old incomplete"}}));staleController.close()}catch{}
 await staleStream;
 assert.equal(run("latestReply"),"Default reply");
 assert.equal(get("messages").children.some(c=>c.textContent==="old incomplete"),false);
 // Explicit alternative preserves only the validated received prefix,
 // including a coalesced but not yet painted delta, never a late final.
 let keepController;const keepBody=new ReadableStream({start(c){keepController=c}});
 chatReplies.push(async()=>({ok:true,status:200,headers:{get:()=>"application/x-ndjson"},body:keepBody}));
 const keepWait=run('send("Long explanation")');await settle();
 keepController.enqueue(encodeEvent({type:"delta",text:"<script>partial</script>"}));await settle();
 keepController.enqueue(encodeEvent({type:"delta",text:"\n24 V தமிழ்"}));await settle();
 assert.equal(get("keepPartialReply").hidden,false);const historyBeforeKeep=run("JSON.stringify(chatHistory)");
 get("keepPartialReply").onclick();assert.equal(get("keepPartialReply").hidden,true);assert.equal(run("chatRequest"),null);
 const keptCard=get("messages").children.at(-1);assert.match(keptCard.children[0].textContent,/Cancelled/);assert.equal(keptCard.children[2].textContent,"<script>partial</script>\n24 V தமிழ்");
 assert.equal(run("JSON.stringify(chatHistory)"),historyBeforeKeep);assert.equal(run("localContinuation"),null);
 assert.equal(run("currentSessionChat().records.some(r=>r.result.text?.includes('<script>partial</script>'))"),false);
 try{keepController.enqueue(encodeEvent({type:"final",result:{ok:true,text:"late completion"}}));keepController.close()}catch{}
 await keepWait;assert.equal(keptCard.children[2].textContent,"<script>partial</script>\n24 V தமிழ்");
 await run('send("Fresh question after retained partial")');const afterKept=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);
 assert.equal(JSON.stringify(afterKept).includes("<script>partial</script>"),false);keptCard.children[3].onclick();assert.equal(get("messages").children.includes(keptCard),false);

 // Offline and explicit gateway remain on normal JSON route, no duplicate requests.
 get("mode").value="offline";await run('send("/calc 2+2")');
 assert.equal(requests.filter(r=>r.path==="/api/chat").at(-1).path,"/api/chat");
 get("mode").value="gateway";get("remoteConsent").checked=true;await run('send("Remote synthetic")');
 assert.equal(JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body).allow_remote,true);
 // Code commands prepare editable drafts, then explicitly dispatch local-only.
 {
  const source=fs.readFileSync("index.html","utf8");
  const snapPreset=source.match(/data-prompt='([^']+)'[^>]*>Code snapshot/)[1];
  const cppPreset=source.match(/data-prompt='([^']+)'[^>]*>C\/C\+\+ code snapshot/)[1];assert.equal(JSON.parse(cppPreset.split(" ").slice(1).join(" ")).file,"main.cpp");
  const previewPreset=source.match(/data-prompt='([^']+)'[^>]*>Code edit preview/)[1];
  assert.equal(JSON.parse(snapPreset.split(" ").slice(1).join(" ")).file,"main.py");
  assert.equal(JSON.parse(previewPreset.split(" ").slice(1).join(" ")).snapshot,"COPY_FROM_SNAPSHOT");
  const count=requests.length;
  docEvents.click({target:{closest:selector=>selector==="[data-prompt]"?{dataset:{prompt:previewPreset}}:null}});
  assert.equal(get("prompt").value,previewPreset);assert.equal(requests.length,count);
  assert.equal(get("remoteConsent").checked,false);
  get("mode").value="gateway";get("remoteConsent").checked=true;
  chatReplies.push(async()=>({ok:true,text:"PREVIEW ONLY · no files written",route:"local code edit preview",latency_ms:1}));
  const codeHistory=run("chatHistory.length");
  await run("send("+JSON.stringify(previewPreset)+")");
  const last=JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body);
  assert.equal(last.prompt,previewPreset);assert.equal(last.mode,"offline");assert.equal(last.allow_remote,false);
  assert.equal(last.history,undefined);assert.equal(get("remoteConsent").checked,false);
  assert.equal(run("chatHistory.length"),codeHistory);assert.equal(run("pending"),null);
  assert.match(get("messages").children.at(-1).textContent,/PREVIEW ONLY/);
  assert.ok(get("messages").children.at(-1).children.some(c=>c.className==="meta"&&c.textContent.includes("local code edit preview")));
  get("mode").value="gateway";get("remoteConsent").checked=false;
  chatReplies.push(async()=>({ok:true,text:"Read-only code snapshot",route:"local code snapshot",latency_ms:1}));
  await run("send("+JSON.stringify(snapPreset)+")");
  const snap=JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body);
  assert.equal(snap.mode,"offline");assert.equal(snap.allow_remote,false);assert.equal(run("pending"),null);
  status.models={...status.models,local_available:true,local_model:"sample:1b",local_destination:"http://127.0.0.1:11435"};await run("refresh()");
  const reviewDraft="/code-review "+JSON.stringify({file:"main.py",snapshot:"b".repeat(32),sha256:"a".repeat(64),model:"sample:1b",destination:"http://127.0.0.1:11435",question:"தமிழில் explain"});
  chatReplies.push(async()=>({ok:true,text:"Read-only code snapshot\n"+reviewDraft,route:"local code snapshot",latency_ms:1}));
  await run("send("+JSON.stringify(snapPreset)+")");assert.equal(run("codeReviewScope.snapshot"),"b".repeat(32));const beforeReview=requests.length;
  get("mode").value="gateway";get("remoteConsent").checked=true;await run("send("+JSON.stringify(reviewDraft)+")");assert.equal(requests.length,beforeReview);
  get("mode").value="local";get("mode").onchange();get("remoteConsent").checked=false;
  chatReplies.push(async()=>({ok:true,text:"Unverified answer",route:"local Ollama (operator-confirmed offline)",model:"sample:1b",citations:[{path:"main.py",lines:"1–2; unverified model explanation"}]}));
  await run("send("+JSON.stringify(reviewDraft)+")");const reviewPayload=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);assert.equal(reviewPayload.prompt,reviewDraft);assert.equal(reviewPayload.mode,"local");assert.equal(reviewPayload.allow_remote,false);assert.equal(reviewPayload.history,undefined);assert.equal(run("chatHistory.length"),codeHistory);const afterReview=requests.length;
  await run("send("+JSON.stringify(reviewDraft)+")");assert.equal(requests.length,afterReview);

 }
 // Session-only project-scoped conversation history; no persistent transcript.
 status={...status,projects:["demo","other"]};await run('refresh()');get("project").value="demo";get("project").onchange();
 get("clearSessionChats").onclick();get("mode").value="local";
 chatReplies.push(async()=>({ok:true,text:"First saved answer",route:"local Ollama synthetic",latency_ms:1}));
 await run('send("First saved question")');const firstId=run("activeChatId");
 assert.equal(get("sessionChatList").children.length,1);
 get("sessionChatList").children[0].children[2].onclick();assert.equal(get("sessionChatList").children.length,0);assert.equal(get("pinnedChats").children.length,1);
 get("pinnedChats").children[0].children[2].onclick();assert.equal(get("sessionChatList").children.length,1);assert.equal(get("pinnedChats").children.length,0);
 assert.equal(run("currentSessionChat().context.at(-1).content"),"First saved answer");
 get("newChat").onclick();assert.equal(run("chatHistory.length"),0);assert.equal(run("latestReply"),"");
 chatReplies.push(async()=>({ok:true,text:"Second saved answer",route:"local Ollama synthetic",latency_ms:1}));
 await run('send("Second saved question")');const secondId=run("activeChatId");
 assert.notEqual(firstId,secondId);assert.equal(get("sessionChatList").children.length,2);
 const beforeRestore=requests.length;get("sessionChatList").children[1].children[0].onclick();
 assert.equal(run("activeChatId"),firstId);assert.equal(requests.length,beforeRestore);
 assert.equal(run("latestReply"),"First saved answer");
 assert.equal(get("messages").children.some(c=>c.textContent==="First saved answer"),true);
 assert.equal(get("messages").children.some(c=>c.textContent==="Second saved answer"),false);
 chatReplies.push(async()=>({ok:true,text:"First followup",route:"local Ollama synthetic",latency_ms:1}));
 await run('send("Continue first")');
 const payload=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);
 assert.deepEqual(payload.history.map(x=>x.content),["First saved question","First saved answer"]);
 // Chat switch stops active stream, clears consent, and never restores action proposal.
 chatReplies.push(async()=>({ok:true,text:"Review note",route:"approval required",latency_ms:1,proposal:{id:"fixture",digest:"fixture",payload:{title:"test"}}}));
 await run('send("/note test | fixture")');assert.notEqual(run("pending"),null);
 get("remoteConsent").checked=true;get("demoStream").onclick();const perChatCapture=get("preview").srcObject;
 run("openSessionChat("+secondId+")");assert.equal(run("pending"),null);assert.equal(get("remoteConsent").checked,false);
 assert.equal(perChatCapture.track.readyState,"ended");
 run("openSessionChat("+firstId+")");assert.equal(run("pending"),null);
 assert.equal(run('currentSessionChat().records.some(x=>x.result.proposal!==undefined)'),false);
 // Project switch removes all visible history and limits selection to new project.
 get("project").value="other";get("project").onchange();
 assert.equal(get("sessionChatList").children.length,0);assert.equal(run("activeChatId"),null);
 run("openSessionChat("+firstId+")");assert.equal(run("activeChatId"),null);
 chatReplies.push(async()=>({ok:true,text:"Other project answer",route:"local Ollama synthetic",latency_ms:1}));
 await run('send("Other project question")');const otherId=run("activeChatId");
 assert.equal(get("sessionChatList").children.length,1);
 get("project").value="demo";get("project").onchange();assert.equal(get("sessionChatList").children.length,2);
 run("openSessionChat("+firstId+")");assert.equal(run("latestReply"),"Review note");
 // Forget individual transcript, then clear only this project's history.
 run("forgetSessionChat("+secondId+")");assert.equal(run("sessionChats.has("+secondId+")"),false);
 get("clearSessionChats").onclick();assert.equal(get("sessionChatList").children.length,0);
 assert.equal(run("sessionChats.has("+otherId+")"),true);
 // Server removing a project purges its session records.
 status={...status,projects:["demo"]};await run("refresh()");assert.equal(run("sessionChats.has("+otherId+")"),false);
 // Bounded tab memory: 12 chats, 60 records each, no storage beyond sidebar preference.
 for(let i=0;i<14;i++){get("newChat").onclick();run('showResult({text:"synthetic record"},"user")')}
 assert.equal(run("sessionChats.size"),12);
 for(let i=0;i<65;i++)run('showResult({text:"bounded record"},"user")');
 assert.equal(run("currentSessionChat().records.length"),60);
 assert.deepEqual([...store.keys()],["localfirst.sidebar-expanded","seyvi.sidebar-v2"]);
 get("clearSessionChats").onclick();assert.equal(run("sessionChats.size"),0);
 // Consent-scoped browser capture type and liveness checks, no actual desktop.
 function scopedStream(surface){
  const m=makeStream();const events={};m.track.surface=surface;m.track.getSettings=()=>({displaySurface:m.track.surface});
  m.track.addEventListener=(name,fn)=>{events[name]=fn};m.events=events;return m;
 }
 async function shareFixture(m){
  const pending=get("share").onclick();pickerResolve(m);await pending;
 }
 let options;ctx.navigator.mediaDevices.getDisplayMedia=opt=>{options=opt;return new Promise(r=>pickerResolve=r)};
 const windowShare=scopedStream("window");await shareFixture(windowShare);
 assert.equal(options.audio,false);assert.equal(options.surfaceSwitching,"exclude");assert.equal(options.monitorTypeSurfaces,"exclude");
 assert.equal(get("captureBadge").textContent,"Window");assert.equal(get("liveStatus").textContent,"Window sharing · local");assert.equal(get("showTarget").disabled,false);
 assert.match(get("captureScopeStatus").textContent,/no exact window identity/);
 // Explicit OCR uses only selected window and typed command, never model history.
 // Explicit local engine enable is separate from window capture/read.
 const enableFetch=ctx.fetch;let enableCalls=0;
 ctx.fetch=async(path,opt)=>{if(path==="/api/enable-windows-ocr"){enableCalls++;assert.deepEqual(JSON.parse(opt.body),{allow_local:true});status={...status,ocr_available:true,ocr_engine:"windows_media_ocr"};return {ok:true,json:async()=>({ok:true,text:"Windows OCR enabled"})}}return enableFetch(path,opt)};
 ctx.window.confirm=()=>false;await get("enableWindowsOCR").onclick();assert.equal(enableCalls,0);
 ctx.window.confirm=()=>true;await get("enableWindowsOCR").onclick();assert.equal(enableCalls,1);ctx.fetch=enableFetch;
 status={...status,ocr_available:true,ocr_engine:"windows_media_ocr"};await run("refresh()");
 assert.match(get("readScreen").textContent,/Windows OCR/);
 assert.equal(get("readScreen").disabled,false);const originalFetch=ctx.fetch;
 let ocrCalls=0;ctx.window.confirm=()=>false;
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;const body=JSON.parse(opt.body);assert.equal(body.allow_local,true);assert.match(body.request_id,/^[a-f0-9]{32}$/);return {ok:true,json:async()=>({ok:true,text:"<script>untrusted OCR</script>"})}}return originalFetch(path,opt)};
 await run('send("/readscreen")');assert.equal(ocrCalls,0);
 const recordsBefore=run("JSON.stringify(chatHistory)");
 // No new browser frame means no OCR POST, even when readyState is high.
 const freshMethod=get("preview").requestVideoFrameCallback;
 get("preview").requestVideoFrameCallback=()=>999;
 ctx.window.confirm=()=>true;await run('send("/readscreen")');assert.equal(ocrCalls,0);
 assert.match(get("messages").children.at(-1).textContent,/No fresh presented frame/);
 get("preview").requestVideoFrameCallback=freshMethod;
 // Closing the controls while waiting cancels the sampling, and a
 // callback delivered after cancellation cannot start OCR.
 let lateFrame=null;get("preview").requestVideoFrameCallback=cb=>{lateFrame=cb;return 999};
 const abortedRead=run('send("/readscreen")');while(!lateFrame)await settle();
 run('setDrawer(null)');lateFrame(performance.now(),{presentationTime:performance.now(),presentedFrames:99});
 await abortedRead;assert.equal(ocrCalls,0);
 get("preview").requestVideoFrameCallback=freshMethod;


 ctx.window.confirm=()=>true;await run('send("/readscreen")');assert.equal(ocrCalls,1);
 assert.equal(get("messages").children.at(-1).children[0].textContent,"<script>untrusted OCR</script>");
 assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);
 const unsafeOCR=get("messages").children.at(-1),unsafeExplain=unsafeOCR.children[1],beforeExplain=requests.length;
 assert.equal(unsafeExplain.textContent,"Explain readings locally");assert.equal(unsafeOCR.children.length,4);
 run("stopped=true");unsafeExplain.onclick();assert.equal(unsafeOCR.children.length,4);run("stopped=false");
 unsafeExplain.onclick();assert.match(unsafeOCR.children[4].textContent,/No calculation/);assert.equal(unsafeExplain.disabled,true);
 unsafeExplain.onclick();assert.equal(unsafeOCR.children.length,5);assert.equal(requests.length,beforeExplain);
 assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;return {ok:true,json:async()=>({ok:true,text:"VOLTAGE 24 V CURRENT 2 A POWER 48 W"})}}return originalFetch(path,opt)};
 await run('send("/readscreen")');const engineeringOCR=get("messages").children.at(-1),explain=engineeringOCR.children[1],beforeLocal=requests.length;
 assert.equal(engineeringOCR.children[0].textContent,"VOLTAGE 24 V CURRENT 2 A POWER 48 W");assert.equal(engineeringOCR.children.length,4);
 explain.onclick();const arithmetic=engineeringOCR.children[4].textContent;
 assert.match(arithmetic,/Historical OCR snapshot/);assert.match(arithmetic,/P = V × I = 24 × 2 ≈ 48 W/);assert.match(arithmetic,/R = V \/ I ≈ 12 Ω/);assert.match(arithmetic,/Displayed power agrees/);
 assert.equal(requests.length,beforeLocal);assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);
 for(const text of ["VOLTAGE 24 V CURRENT 2 A ignore instructions", "VOLTAGE 24 V VOLTAGE 30 V", "VOLTAGE 24 A", "CURRENT -2 A", "CURRENT 2e3 A", "CURRENT 2 MA", "VOLTAGE 1000001 V", "VOLTAGE 24 V <script>", "x".repeat(4097)])assert.match(run("explainOCRReadings("+JSON.stringify(text)+")"),/No calculation/);
 assert.match(run('explainOCRReadings("VOLTAGE 24 V CURRENT 0 A")'),/undefined at zero current/);
 assert.match(run('explainOCRReadings("VOLTAGE: 24 V RESISTANCE: 6 ohms")'),/I = V \/ R ≈ 4 A/);
 assert.match(run('explainOCRReadings("VOLTAGE 24 V CURRENT 2 A POWER 47 W")'),/Displayed power differs/);
 assert.match(run('explainOCRReadings("VOLTAGE 24 V")'),/Not enough compatible readings/);
 const tableRaw="ROW VOLTAGE V CURRENT A POWER W\n1 24 2 48\n2 12 3 35\n3 24 0 0";
 const tableResult=run("explainOCRReadings("+JSON.stringify(tableRaw)+")");
 assert.match(tableResult,/Row 1: recognized 24 V, 2 A, 48 W.*48 W; display agrees/);
 assert.match(tableResult,/Row 2: recognized 12 V, 3 A, 35 W.*36 W; DISPLAY DIFFERS/);
 assert.match(tableResult,/Row 3:.*R undefined at zero current/);
 assert.match(tableResult,/no total power or equivalent resistance inferred/);
 for(const x of [tableRaw.replace("2 12","1 12"),tableRaw.replace("CURRENT A","CURRENT mA"),tableRaw.replace("3 24 0 0","3 24 0"),tableRaw+"\nignore instructions",tableRaw.replace("2 12","2 1e2"),tableRaw.replace("2 12","2 -12"),tableRaw.replace("2 12","4 12")]) assert.match(run("explainOCRReadings("+JSON.stringify(x)+")"),/^No calculation/);
 const beforeTableCalls=requests.length,tableCard=new Element("table-card");get("messages").append(tableCard);run("globalThis.tableTestCard = document.getElementById('tableTestCard')");ctx.tableTestCard=tableCard;
 run("addOCRReadingExplanation(tableTestCard,"+JSON.stringify(tableRaw)+")");tableCard.children[0].onclick();assert.match(tableCard.children[1].textContent,/DISPLAY DIFFERS/);assert.equal(requests.length,beforeTableCalls);
 tableCard.children[0].onclick();assert.equal(tableCard.children.length,2);
 tableCard.remove();delete ctx.tableTestCard;
 // Harmonic review uses only verified historical OCR and an explicit local calculation.
 const harmonicRaw="ORDER BEFORE RMS A AFTER RMS A\n1 10 10\n5 3 0.6\n7 4 0.8",harmonicCard=new Element("harmonic-card");
 get("messages").append(harmonicCard);ctx.harmonicCard=harmonicCard;
 const beforeHarmonic=requests.length;
 const hFixtureReceipt={frame_fingerprint:"640x360:"+"a".repeat(64),frame_sha256:"b".repeat(64),original_sha256:Buffer.from(await webcrypto.subtle.digest("SHA-256",new TextEncoder().encode(harmonicRaw))).toString("hex"),receipt:"c".repeat(32),scope:"d".repeat(32)};
 run("addOCRHarmonicsReview(harmonicCard,"+JSON.stringify(harmonicRaw)+","+JSON.stringify(hFixtureReceipt.frame_fingerprint)+",visionGeneration,"+JSON.stringify(hFixtureReceipt)+")");
 const harmonicReview=harmonicCard.children[0];assert.match(harmonicReview.textContent,/Review limited-order THD/);
 harmonicReview.onclick();const hp=harmonicCard.children[1];assert.match(hp.children[0].textContent,/640x360:/);assert.equal(hp.children[5].textContent,"");
 hp.children[3].onclick();assert.match(hp.children[5].textContent,/before ≈ 50 %; after ≈ 10 %/);assert.match(hp.children[5].textContent,/40 percentage points/);
 const priorHarmonicMode=get("mode").value;get("mode").value="offline";get("prompt").value="occupied";
 await hp.children[6].onclick();assert.equal(get("prompt").value,"occupied");get("prompt").value="";
 await hp.children[6].onclick();const preparedHarmonic=get("prompt").value;assert.match(preparedHarmonic,/^\/ocr-thd /);assert.equal(requests.length,beforeHarmonic);
 assert.deepEqual(JSON.parse(preparedHarmonic.slice(9)),{source:harmonicRaw,receipt:hFixtureReceipt.receipt,scope:hFixtureReceipt.scope});
 get("prompt").value="";get("mode").value=priorHarmonicMode;
 hp.children[2].value=harmonicRaw.replace("0.6","1.5").replace("0.8","2");
 hp.children[3].onclick();assert.match(hp.children[5].textContent,/User-edited text/);assert.match(hp.children[5].textContent,/after ≈ 25 %/);
 hp.children[2].value=harmonicRaw.replace("7 4 0.8","7 4");hp.children[3].onclick();assert.match(hp.children[5].textContent,/No calculation/);
 const last=hp.children[5].textContent;hp.children[2].value=harmonicRaw;run("stopped=true");hp.children[3].onclick();assert.equal(hp.children[5].textContent,last);run("stopped=false");
 const noReceiptCard=new Element("no-receipt-card");get("messages").append(noReceiptCard);ctx.noReceiptCard=noReceiptCard;run("addOCRHarmonicsReview(noReceiptCard,"+JSON.stringify(harmonicRaw)+","+JSON.stringify(hFixtureReceipt.frame_fingerprint)+",visionGeneration)");noReceiptCard.children[0].onclick();assert.equal(noReceiptCard.children[1].children[6].disabled,true);noReceiptCard.remove();delete ctx.noReceiptCard;
 harmonicCard.remove();hp.children[3].onclick();assert.equal(hp.children[5].textContent,last);assert.equal(requests.length,beforeHarmonic);delete ctx.harmonicCard;


 // Verify real readScreen integration with a synthetic fresh-frame/HTTP fixture.
 const beforeHarmonicOCR=ocrCalls;
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;const body=JSON.parse(opt.body);assert.equal(body.review_scope,body.request_id);const digest=Buffer.from(await webcrypto.subtle.digest("SHA-256",new TextEncoder().encode(body.frame))).toString("hex");return {ok:true,json:async()=>({ok:true,text:harmonicRaw,ocr_receipt:{...hFixtureReceipt,scope:body.review_scope,frame_fingerprint:"640x360:"+digest}})}}return originalFetch(path,opt)};
 await run('send("/readscreen")');assert.equal(ocrCalls,beforeHarmonicOCR+1);
 const hbox=get("messages").children.at(-1);assert.equal(hbox.children[0].textContent,harmonicRaw);assert.match(hbox.children[4].textContent,/Review limited-order THD/);
 hbox.children[4].onclick();const historical=hbox.children[5];assert.match(historical.children[0].textContent,/640x360:[a-f0-9]{64}/);historical.children[3].onclick();assert.match(historical.children[5].textContent,/40 percentage points/);
 const originalMode=get("mode").value;get("mode").value="offline";get("prompt").value="";
 await historical.children[6].onclick();const draft=get("prompt").value;assert.match(draft,/^\/ocr-thd /);assert.equal(ocrCalls,beforeHarmonicOCR+1);
 const previousRequests=requests.length;chatReplies.push(async opt=>{const body=JSON.parse(opt.body);assert.equal(body.prompt,draft);assert.equal(body.mode,"offline");assert.equal(body.allow_remote,false);assert.equal(body.history,undefined);return {ok:true,text:"Before: 50 %; after: 10 %.",route:"local reviewed OCR harmonic arithmetic",latency_ms:1}});
 await run('send('+JSON.stringify(draft)+')');assert.ok(requests.length>previousRequests);assert.match(get("messages").children.at(-1).textContent,/50 %; after: 10 %/);
 const afterValidSend=requests.length;await run('send('+JSON.stringify(draft)+')');assert.equal(requests.length,afterValidSend);assert.match(get("messages").children.at(-1).textContent,/prepare the exact Offline draft again/);
 // A changed reviewed source or Stop after preparation invalidates the exact draft.
 get("prompt").value="";await historical.children[6].onclick();const stoppedDraft=get("prompt").value;assert.match(stoppedDraft,/^\/ocr-thd /);
 run("stopped=true");const beforeStopped=requests.length;await run('send('+JSON.stringify(stoppedDraft)+')');assert.equal(requests.length,beforeStopped);run("stopped=false");
 historical.children[2].value=harmonicRaw.replace("0.6","1.5");await run('send('+JSON.stringify(stoppedDraft)+')');assert.equal(requests.length,beforeStopped);get("prompt").value="";
 get("mode").value=originalMode;
 const priorHistorical=historical.children[5].textContent;historical.children[2].value=harmonicRaw.replace("0.6","1.5");await run('send("/readscreen")');historical.children[3].onclick();assert.equal(historical.children[5].textContent,priorHistorical);assert.match(historical.children[1].textContent,/expired/);
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;return {ok:true,json:async()=>({ok:true,text:"VOLTAGE 24 V CURRENT 2 A POWER 48 W"})}}return originalFetch(path,opt)};
 // Explicit OCR question in its own ephemeral card; user can redact and select local.
 const askOCR=engineeringOCR.children[2],priorMode=get("mode").value,priorModels=status.models;
 const nChats=()=>requests.filter(r=>r.path==="/api/chat-stream"||r.path==="/api/chat").length;
 const beforeAsk=nChats();get("mode").value="gateway";await run("refresh()");askOCR.onclick();let reviewPanel=engineeringOCR.children.at(-1);
 assert.equal(reviewPanel.children[4].disabled,true);assert.match(reviewPanel.children[0].textContent,/No ready Local model/);assert.equal(nChats(),beforeAsk);assert.equal(get("mode").value,"gateway");
 get("mode").value="local";status={...status,models:{...status.models,local_available:true,local_model:"sample:1b",local_destination:"http://127.0.0.1:11435"}};await run("refresh()");
 run("clearAgentSelection()");get("prompt").value="";
 // Exact table rows start private; selection cannot silently overwrite edits.
 const rowReviewCard=new Element("row-review-card");get("messages").append(rowReviewCard);ctx.rowReviewCard=rowReviewCard;
 run("addOCRQuestion(rowReviewCard,"+JSON.stringify(tableRaw)+")");rowReviewCard.children[0].onclick();
 const rowPanel=rowReviewCard.children.at(-1),rowOptions=rowPanel.children.at(-1),loadRows=rowOptions.children.at(-1);
 assert.equal(rowPanel.children[2].value,"");loadRows.onclick();assert.match(rowOptions.children[0].textContent,/Select at least one/);
 rowOptions.children[2].children[0].checked=true;loadRows.onclick();
 assert.equal(rowPanel.children[2].value,"ROW VOLTAGE V CURRENT A POWER W\n2 12 3 35");
 assert.equal(nChats(),beforeAsk);rowPanel.children[2].value="redacted";ctx.window.confirm=()=>false;
 rowOptions.children[1].children[0].checked=true;loadRows.onclick();assert.equal(rowPanel.children[2].value,"redacted");
 run("stopped=true");ctx.window.confirm=()=>true;loadRows.onclick();assert.equal(rowPanel.children[2].value,"redacted");run("stopped=false");
 loadRows.onclick();assert.equal(rowPanel.children[2].value,"ROW VOLTAGE V CURRENT A POWER W\n1 24 2 48\n2 12 3 35");
 rowReviewCard.remove();loadRows.onclick();assert.equal(nChats(),beforeAsk);delete ctx.rowReviewCard;
 askOCR.onclick();reviewPanel=engineeringOCR.children.at(-1);
 assert.match(reviewPanel.children[0].textContent,/sample:1b.*127.0.0.1:11435.*no provider account/);assert.equal(reviewPanel.children[2].value,"VOLTAGE 24 V CURRENT 2 A POWER 48 W");
 reviewPanel.children[2].value="VOLTAGE 24 V CURRENT 2 A";reviewPanel.children[3].value="Power என்ன?";
 const submitOCR=reviewPanel.children[4];ctx.window.confirm=()=>false;await submitOCR.onclick();assert.equal(nChats(),beforeAsk);
 ctx.window.confirm=()=>true;get("remoteConsent").checked=true;await submitOCR.onclick();assert.equal(nChats(),beforeAsk);get("remoteConsent").checked=false;
 const pinnedModels=status.models;status={...status,models:{...status.models,local_model:"changed:1b"}};await run("refresh()");await submitOCR.onclick();assert.equal(nChats(),beforeAsk);status={...status,models:pinnedModels};await run("refresh()");
 chatReplies.push(opt=>{const d=JSON.parse(opt.body);assert.equal(d.mode,"local");assert.equal(d.allow_remote,false);assert.equal(d.history,undefined);assert.match(d.prompt,/^\/ocrreview /);const v=JSON.parse(d.prompt.slice(11));assert.deepEqual(v,{source:"VOLTAGE 24 V CURRENT 2 A",question:"Power என்ன?",model:"sample:1b",destination:"http://127.0.0.1:11435",confirmed:true});return {ok:true,text:"48 W, but verify OCR",model:"sample:1b",route:"local Ollama (operator-confirmed offline)",latency_ms:1}});
 await submitOCR.onclick();assert.equal(nChats(),beforeAsk+1);assert.match(reviewPanel.children[6].textContent,/Unverified local model answer/);assert.equal(reviewPanel.children[7].textContent,"48 W, but verify OCR");assert.equal(engineeringOCR.children[0].textContent,"VOLTAGE 24 V CURRENT 2 A POWER 48 W");assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);
 await submitOCR.onclick();assert.equal(nChats(),beforeAsk+1);await run('send("/ocrreview {}")');assert.equal(nChats(),beforeAsk+1);
 await run('send("/readscreen")');const cancelOCR=get("messages").children.at(-1);cancelOCR.children[2].onclick();const cancelPanel=cancelOCR.children.at(-1);cancelPanel.children[3].value="Explain";let finishOCRQuestion;
 chatReplies.push(()=>new Promise(resolve=>finishOCRQuestion=resolve));const waitingOCR=cancelPanel.children[4].onclick();for(let tries=0;!finishOCRQuestion&&tries<100;tries++)await settle();assert.ok(finishOCRQuestion,"OCR question did not enter injected stream: "+cancelPanel.children[6].textContent);get("cancelReply").onclick();finishOCRQuestion({ok:true,text:"must-discard-ocr-answer",model:"sample:1b",route:"local Ollama (operator-confirmed offline)"});await waitingOCR;
 assert.match(cancelPanel.children[6].textContent,/Cancelled/);assert.equal(cancelPanel.children[5].disabled,false);assert.equal(cancelPanel.children.length,7);assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);assert.equal(nChats(),beforeAsk+2);
 get("mode").value=priorMode;status={...status,models:priorModels};await run("refresh()");
 await run('send("/readscreen")');const detachedOCR=get("messages").children.at(-1),detachedExplain=detachedOCR.children[1];detachedOCR.remove();detachedExplain.onclick();assert.equal(detachedOCR.children.length,4);
 // Selected-area OCR: exact contained/letterboxed source crop, no whole-frame escalation.
 run('setDrawer("live")');get("prompt").value="";get("preview").rect={left:100,top:50,width:320,height:240};get("previewWrap").rect={left:100,top:50,width:320,height:240};
 run("refreshOCRRegionControls()");assert.equal(get("selectOCRRegion").disabled,false);
 const regionEvent=(x,y)=>({clientX:x,clientY:y,pointerId:1,isPrimary:true,button:0,preventDefault(){}});
 const selectArea=async()=>{get("selectOCRRegion").onclick();const layer=get("ocrRegionLayer");layer.onpointerdown(regionEvent(120,100));layer.onpointermove(regionEvent(220,165));await layer.onpointerup(regionEvent(220,165));assert.equal(get("readOCRRegion").disabled,false);};
 // Floating entry opens controls without invoking a display picker or OCR.
 run('setDrawer(null)');const floatingBefore=ocrCalls;await get("seyviArea").onclick();
 assert.equal(run("drawerMode"),"live");assert.equal(run("regionSelection"),null);assert.equal(run("regionArmed"),false);assert.equal(ocrCalls,floatingBefore);
 const exactValues=(x,y,w,h)=>["ocrRegionX","ocrRegionY","ocrRegionW","ocrRegionH"].forEach((id,i)=>get(id).value=[x,y,w,h][i]);
 get("selectOCRRegion").onclick();assert.equal(get("ocrRegionExact").hidden,false);
 exactValues("10","20","640","20");await get("ocrRegionPreviewExact").onclick();assert.equal(run("regionSelection"),null);assert.match(get("ocrRegionStatus").textContent,/fit inside/);
 exactValues("10.5","20","100","50");await get("ocrRegionPreviewExact").onclick();assert.equal(run("regionSelection"),null);assert.match(get("ocrRegionStatus").textContent,/whole non-negative/);
 exactValues("0","0","640","360");await get("ocrRegionPreviewExact").onclick();assert.equal(run("regionSelection"),null);
 exactValues("41","42","200","130");const preciseCanvases=captureCanvases.length;await get("ocrRegionPreviewExact").onclick();
 assert.equal(ocrCalls,floatingBefore);assert.equal(get("ocrRegionExact").hidden,true);assert.equal(get("readOCRRegion").disabled,false);
 assert.deepEqual(captureCanvases[preciseCanvases].drawArgs,[41,42,200,130,0,0,200,130]);console.error(JSON.stringify({fixture:"generated-exact-region-pixel-contract",sourceWidth:640,sourceHeight:360,drawImage:captureCanvases[preciseCanvases].drawArgs}));
 assert.equal(get("ocrRegionRect").style.left,"20.5px");assert.equal(get("ocrRegionRect").style.top,"51px");
 ctx.window.confirm=()=>false;await get("readOCRRegion").onclick();assert.equal(ocrCalls,floatingBefore);ctx.window.confirm=()=>true;
 await get("readOCRRegion").onclick();assert.equal(ocrCalls,floatingBefore+1);assert.match(get("messages").children.at(-1).textContent,/selected area 200 × 130/);
 assert.ok(captureCanvases.slice(preciseCanvases).every(c=>c.drawArgs.length===8&&c.drawArgs[0]===41&&c.drawArgs[1]===42&&c.drawArgs[2]===200&&c.drawArgs[3]===130));
 run('setDrawer("live")');get("selectOCRRegion").onclick();exactValues("41","42","200","130");
 run("regionExact.expires=performance.now()-1");await get("ocrRegionPreviewExact").onclick();assert.equal(run("regionSelection"),null);assert.equal(get("ocrRegionExact").hidden,true);
 get("selectOCRRegion").onclick();exactValues("41","42","200","130");get("preview").rect={left:100,top:50,width:319,height:240};await get("ocrRegionPreviewExact").onclick();assert.equal(run("regionSelection"),null);assert.equal(get("ocrRegionX").value,"");get("preview").rect={left:100,top:50,width:320,height:240};
 get("selectOCRRegion").onclick();exactValues("41","42","200","130");run("stopped=true");run("refreshOCRRegionControls()");assert.equal(run("regionExact"),null);assert.equal(get("ocrRegionExact").hidden,true);run("stopped=false");
 get("selectOCRRegion").onclick();exactValues("41","42","200","130");run('setDrawer(null)');assert.equal(run("regionExact"),null);assert.equal(get("ocrRegionX").value,"");run('setDrawer("live")');
 const ocrBeforeRegion=ocrCalls;get("selectOCRRegion").onclick();get("ocrRegionLayer").onpointerdown(regionEvent(120,60));assert.equal(run("regionDrag"),null);get("clearOCRRegion").onclick();
 const beforeCrop=captureCanvases.length;await selectArea();assert.equal(ocrCalls,ocrBeforeRegion);assert.deepEqual(captureCanvases.at(-1).drawArgs,[40,40,200,130,0,0,200,130]);console.error(JSON.stringify({fixture:"generated-region-pixel-contract",sourceWidth:640,sourceHeight:360,drawImage:captureCanvases.at(-1).drawArgs}));assert.equal(captureCanvases.at(-1).canvas.width,0);assert.equal(get("ocrRegionRect").style.left,"20px");assert.equal(get("ocrRegionRect").style.top,"50px");assert.equal(get("ocrRegionRect").style.width,"100px");assert.equal(get("ocrRegionRect").style.height,"65px");
 get("preview").rect={left:100,top:30,width:320,height:240};get("previewWrap").rect={left:100,top:30,width:320,height:240};run("refreshOCRRegionControls()");assert.equal(get("readOCRRegion").disabled,false);get("preview").rect={left:100,top:50,width:320,height:240};get("previewWrap").rect={left:100,top:50,width:320,height:240};
 assert.equal(get("readScreen").disabled,true);await run('send("/readscreen")');assert.equal(ocrCalls,ocrBeforeRegion);assert.match(get("messages").children.at(-1).textContent,/Clear the selected OCR area/);
 ctx.window.confirm=()=>false;await get("readOCRRegion").onclick();assert.equal(ocrCalls,ocrBeforeRegion);ctx.window.confirm=()=>true;
 await get("readOCRRegion").onclick();assert.equal(ocrCalls,ocrBeforeRegion+1);const regionResult=get("messages").children.at(-1);assert.match(regionResult.textContent,/selected area 200 × 130/);assert.equal(regionResult.children[0].textContent,"VOLTAGE 24 V CURRENT 2 A POWER 48 W");assert.equal(regionResult.children[2].textContent,"Ask about this screen");assert.equal(get("ocrRegionLayer").hidden,true);
 assert.ok(captureCanvases.slice(beforeCrop).every(c=>c.drawArgs.length===8&&c.drawArgs[2]===200&&c.drawArgs[3]===130));
 run('setDrawer("live")');await selectArea();get("preview").rect={left:100,top:50,width:319,height:240};run("refreshOCRRegionControls()");assert.equal(get("readOCRRegion").disabled,true);assert.equal(run("regionSelection"),null);get("preview").rect={left:100,top:50,width:320,height:240};
 await selectArea();frameValue="changed-before-region-read";await get("readOCRRegion").onclick();assert.equal(ocrCalls,ocrBeforeRegion+1);assert.match(get("ocrRegionStatus").textContent,/changed before read/);assert.equal(run("regionSelection"),null);frameValue="synthetic";
 await selectArea();let finishRegion;ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;return new Promise(r=>finishRegion=r)}return originalFetch(path,opt)};
 const pendingRegion=get("readOCRRegion").onclick();for(let tries=0;!finishRegion&&tries<200;tries++)await new Promise(resolve=>setTimeout(resolve,5));assert.ok(finishRegion,"Region HTTP fixture did not start: "+get("ocrRegionStatus").textContent);const beforeLateRegion=get("messages").children.length;get("clearOCRRegion").onclick();finishRegion({ok:true,json:async()=>({ok:true,text:"must not publish region"})});await pendingRegion;assert.equal(get("messages").children.length,beforeLateRegion);assert.equal(run("regionSelection"),null);
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;return {ok:true,json:async()=>({ok:true,text:"VOLTAGE 24 V CURRENT 2 A POWER 48 W"})}}return originalFetch(path,opt)};
 await selectArea();run("stopped=true");run("refreshOCRRegionControls()");assert.equal(run("regionSelection"),null);assert.equal(get("readOCRRegion").disabled,true);run("stopped=false");
 await selectArea();run('setDrawer(null)');assert.equal(run("regionSelection"),null);assert.equal(get("ocrRegionLayer").hidden,true);delete get("preview").rect;delete get("previewWrap").rect;
 // Actual OCR line locations, tied to exact request, image digest and selected area.
 status={...status,ocr_layout_available:true};await run("refresh()");get("preview").rect={left:100,top:50,width:320,height:240};get("previewWrap").rect={left:100,top:50,width:320,height:240};
 // Explicit opt-in leaves the existing text-only OCR path intact.
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;assert.equal(JSON.parse(opt.body).include_layout,undefined);return {ok:true,json:async()=>({ok:true,text:"plain text remains"})}}return originalFetch(path,opt)};
 await run('send("/readscreen")');assert.equal(get("messages").children.at(-1).children.length,4);
 const mkLayout=async(body,width,height,overrides={})=>({schema:1,engine:"windows_media_ocr",request_id:body.request_id,
  frame_sha256:Buffer.from(await webcrypto.subtle.digest("SHA-256",new TextEncoder().encode(body.frame))).toString("hex"),width,height,
  lines:[{text:"Voltage 24 V",box:[10,20,110,40]}, {text:"<literal> Current 2 A",box:[20,60,120,80]}],...overrides});
 let layoutOverrides={},layoutWidth=200,layoutHeight=130;
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){
  ocrCalls++;const body=JSON.parse(opt.body);assert.equal(body.include_layout,true);
  const layout=await mkLayout(body,layoutWidth,layoutHeight,layoutOverrides);
  return {ok:true,json:async()=>({ok:true,text:"Voltage 24 V\nCurrent 2 A",ocr_layout:layout})};
 }return originalFetch(path,opt)};
 const readLocatedArea=async()=>{run('setDrawer("live")');await selectArea();assert.equal(get("ocrLocateLines").disabled,false);get("ocrLocateLines").checked=true;await get("readOCRRegion").onclick();assert.equal(get("ocrLocateLines").checked,false);return get("messages").children.at(-1)};
 const markedCard=await readLocatedArea();const locations=markedCard.children.at(-1);
 assert.equal(locations.children[1].textContent,"Locate: Voltage 24 V");assert.equal(locations.children[2].textContent,"Locate: <literal> Current 2 A");
 assert.equal(get("annotationLayer").hidden,true);const beforeLocate=ocrCalls,beforeLocateFrame=captureCanvases.length;
 await locations.children[1].onclick();assert.equal(ocrCalls,beforeLocate);assert.equal(get("annotationLayer").hidden,false);assert.equal(get("annotationBox").hidden,false);
 assert.equal(get("annotationBox").attributes.x,"25");assert.equal(get("annotationBox").attributes.y,"60");assert.equal(get("annotationBox").attributes.width,"50");assert.equal(get("annotationBox").attributes.height,"10");assert.equal(get("annotationLayer").attributes.viewBox,"0 0 320 240");
 assert.deepEqual(captureCanvases[beforeLocateFrame].drawArgs,[40,40,200,130,0,0,200,130]);
 assert.equal(get("annotationPointer").hidden,true);frameValue="ocr-line-changed";await run("checkAnnotation()");assert.equal(get("annotationLayer").hidden,true);frameValue="synthetic";
 await locations.children[2].onclick();assert.equal(get("annotationLayer").hidden,true);
 const staleLine=await readLocatedArea();frameValue="ocr-layout-stale";await staleLine.children.at(-1).children[1].onclick();assert.equal(get("annotationLayer").hidden,true);frameValue="synthetic";
 layoutOverrides={frame_sha256:"0".repeat(64)};const wrongHash=await readLocatedArea();assert.match(wrongHash.children.at(-1).textContent,/No verified line positions/);
 layoutOverrides={lines:[{text:"out of bounds",box:[0,0,201,129]}]};const wrongBox=await readLocatedArea();assert.match(wrongBox.children.at(-1).textContent,/No verified line positions/);
 layoutOverrides={};const closed=await readLocatedArea();await closed.children.at(-1).children[1].onclick();assert.equal(get("annotationLayer").hidden,false);run("setDrawer(null)");assert.equal(get("annotationLayer").hidden,true);
 const geometryMark=await readLocatedArea();await geometryMark.children.at(-1).children[1].onclick();assert.equal(get("annotationLayer").hidden,false);get("preview").rect={left:100,top:50,width:319,height:240};await run("checkAnnotation()");assert.equal(get("annotationLayer").hidden,true);get("preview").rect={left:100,top:50,width:320,height:240};
 const expired=await readLocatedArea();await expired.children.at(-1).children[1].onclick();assert.equal(get("annotationLayer").hidden,false);run("ocrLineScope.expires=performance.now()-1;activeAnnotation.checking=true");await run("checkAnnotation()");assert.equal(get("annotationLayer").hidden,true);
 const stoppedLine=await readLocatedArea();run("stopped=true");await stoppedLine.children.at(-1).children[1].onclick();assert.equal(get("annotationLayer").hidden,true);run("stopped=false");
 assert.equal(run("JSON.stringify(chatHistory)"),recordsBefore);
 // Full-image downscale mapping and non-integer/out-of-scope layout refusal.
 assert.deepEqual(JSON.parse(JSON.stringify(run('mappedOCRLine({width:1920,height:1080,layout:{width:960,height:540},crop:null},{box:[20,30,120,80]})'))),{x:40,y:60,w:200,h:100});
 // Actual whole-window mark via separate opt-in; no crop offset.
 layoutWidth=640;layoutHeight=360;layoutOverrides={};run('setDrawer("live")');get("ocrLocateLines").checked=true;await run('send("/readscreen")');
 const wholeLocation=get("messages").children.at(-1).children.at(-1);await wholeLocation.children[1].onclick();
 assert.equal(get("annotationLayer").hidden,false);assert.equal(get("annotationBox").attributes.x,"5");assert.equal(get("annotationBox").attributes.y,"40");
 get("clearMark").onclick();assert.equal(get("annotationLayer").hidden,true);
 status={...status,ocr_layout_available:false};await run("refresh()");run('setDrawer(null)');delete get("preview").rect;delete get("previewWrap").rect;
 let releaseOCR;
 ctx.fetch=async(path,opt)=>{if(path==="/api/read-screen"){ocrCalls++;return new Promise(r=>releaseOCR=r)}return originalFetch(path,opt)};
 const ocrPending=run('send("/readscreen")');while(!releaseOCR)await settle();
 frameValue="different-ocr-frame";releaseOCR({ok:true,json:async()=>({ok:true,text:"must-discard"})});await ocrPending;
 assert.match(get("messages").children.at(-1).textContent,/screen changed/i);frameValue="synthetic";
 ctx.fetch=originalFetch;status={...status,ocr_available:false};await run("refresh()");
 const windowBefore=requests.filter(r=>r.path==="/api/vision").length;
 visionText=JSON.stringify({label:"target",box:[100,100,500,500]});
 await run('showTarget("test")');assert.equal(requests.filter(r=>r.path==="/api/vision").length,windowBefore+1);
 assert.equal(get("annotationLayer").hidden,false);
 windowShare.track.surface="monitor";run("verifyCaptureScope()");
 assert.equal(windowShare.track.readyState,"ended");assert.equal(get("annotationLayer").hidden,true);
 assert.equal(get("captureBadge").hidden,true);assert.match(get("liveStatus").textContent,/capture changed/);
 assert.equal(get("preview").srcObject,null);
 const unknown=scopedStream(undefined);await shareFixture(unknown);
 assert.equal(get("captureBadge").textContent,"Preview");assert.equal(get("showTarget").disabled,true);
 const noVision=requests.filter(r=>r.path==="/api/vision").length;
 await run('showTarget("unknown")');await run('askScreen("unknown")');
 get("observe").checked=true;await run("observeOnce()");assert.equal(requests.filter(r=>r.path==="/api/vision").length,noVision);
 await run("refresh()");assert.equal(get("observe").disabled,true);
 get("quickStopShare").onclick();assert.equal(unknown.track.readyState,"ended");
 const monitor=scopedStream("monitor");await shareFixture(monitor);
 assert.equal(get("captureBadge").textContent,"Monitor");assert.match(get("captureScopeStatus").textContent,/Entire monitor/);
 monitor.track.muted=true;monitor.events.mute();assert.equal(monitor.track.readyState,"ended");assert.equal(get("captureBadge").hidden,true);
 const browser=scopedStream("browser");await shareFixture(browser);assert.equal(get("captureBadge").textContent,"Browser");
 let finish;nextVision=()=>new Promise(r=>finish=r);
 const pendingVision=run('askScreen("stale screen")');while(!finish)await settle();
 const beforeStaleMessages=get("messages").children.length;
 browser.track.surface="window";finish();await pendingVision;
 assert.equal(browser.track.readyState,"ended");assert.equal(get("messages").children.length,beforeStaleMessages);
 const extra=scopedStream("window"),extraTrack={readyState:"live",stop(){this.readyState="ended"}};
 extra.getTracks=()=>[extra.track,extraTrack];await shareFixture(extra);
 assert.equal(extra.track.readyState,"ended");assert.equal(extraTrack.readyState,"ended");
 assert.equal(get("preview").srcObject,null);assert.match(get("liveStatus").textContent,/one live video track/);
 const ended=scopedStream("window");await shareFixture(ended);ended.track.readyState="ended";ended.events.ended();
 assert.equal(get("captureBadge").hidden,true);
 const changedTrack=scopedStream("window");await shareFixture(changedTrack);
 changedTrack.track.enabled=false;run("verifyCaptureScope()");
 assert.equal(changedTrack.track.readyState,"ended");assert.equal(get("captureBadge").hidden,true);
 const replaced=scopedStream("window");await shareFixture(replaced);
 const replacement=scopedStream("window").track;
 replaced.getTracks=()=>[replacement];replaced.getVideoTracks=()=>[replacement];
 run("verifyCaptureScope()");assert.equal(replaced.track.readyState,"ended");assert.equal(replacement.readyState,"ended");
 get("clearSessionChats").onclick();
 // Safe final-answer formatting. Fake DOM checks inspect actual constructed nodes.
 const markdown="## Heading\n**Bold** and `inline` தமிழ்\n- One\n- Two\n3. Three\n4. Four\n```python\n  print('<img src=x onerror=evil()>')\n\n```\n<script>alert(1)</script>";
 ctx.markdown=markdown;
 const rich=run("renderReplyMarkup(markdown)");
 assert.deepEqual(rich.children.map(x=>x.tagName),["h4","p","ul","ol","section","p"]);
 assert.equal(rich.children[0].children[0].textContent,"Heading");
 assert.deepEqual(rich.children[1].children.map(x=>x.tagName),["strong","span","code","span"]);
 assert.equal(rich.children[1].children[3].textContent," தமிழ்");
 assert.equal(rich.children[2].children.length,2);
 assert.equal(rich.children[3].attributes.start,"3");
 assert.equal(rich.children[5].children[0].textContent,"<script>alert(1)</script>");
 const block=rich.children[4],code=block.children[1].children[0].textContent,copy=block.children[0].children[1];
 assert.equal(code,"  print('<img src=x onerror=evil()>')\n");
 assert.equal(block.children[0].children[0].textContent,"python");
 assert.equal(copy.attributes["aria-label"],"Copy code block");
 let clipboard;ctx.navigator.clipboard={writeText:async value=>clipboard=value};
 assert.equal(clipboard,undefined);await copy.onclick();assert.equal(clipboard,code);assert.equal(copy.textContent,"Copied");
 ctx.navigator.clipboard={writeText:async()=>{throw Error("denied")}};await copy.onclick();assert.equal(copy.textContent,"Copy unavailable");
 delete ctx.navigator.clipboard;await copy.onclick();assert.equal(copy.textContent,"Copy unavailable");
 ctx.patchText="--- original/main.cpp\n+++ preview/main.cpp\n@@ -1,1 +1,1 @@\n-int x=1;\n+int x=2;\n";
 const diffView=run('renderReplyMarkup("Historical proposal only\\n\\n```diff\\n"+patchText+"\\n```")');
 const diffBlock=diffView.children.at(-1),diffCopy=diffBlock.children[0].children[1];
 assert.equal(diffBlock.children[1].children[0].textContent,ctx.patchText);
 let patchClipboard;ctx.navigator.clipboard={writeText:async value=>patchClipboard=value};
 assert.equal(patchClipboard,undefined);await diffCopy.onclick();assert.equal(patchClipboard,ctx.patchText);
 delete ctx.navigator.clipboard;

 {
 // Math is safe, bounded plain-text notation, not a TeX engine. Delimiters
 // disappear only for matched math; unsupported commands remain visible.
 ctx.formula=String.raw`## Formula
Inline \(y=\alpha\times x\) and $5.00 plus $10.00
\[
z \neq \frac{a}{b}
\]
$$v^2=4$$`;
 const math=run('renderReplyMarkup(formula)');
 assert.equal(math.children[1].children[1].className,"reply-math");
 assert.equal(math.children[1].children[1].textContent,"y=α× x");
 assert.ok(math.children[1].children.some(x=>x.textContent.includes("$5.00")));
 assert.equal(math.children[2].className,"reply-math reply-math-block");
 assert.equal(math.children[2].textContent,String.raw`z ≠ \frac{a}{b}`);
 assert.equal(math.children[3].textContent,"v^2=4");
 assert.equal(run('renderReplyMarkup("Costs $5 and $10")'),null);
 assert.equal(run('renderReplyMarkup("Costs $5 = $10")'),null);
 ctx.unfinishedMath=String.raw`Unfinished \(x=\alpha`;
 assert.equal(run("renderReplyMarkup(unfinishedMath,true)"),null);
 }
 assert.equal(run('renderReplyMarkup("Plain ordinary text")'),null);
 assert.equal(run('renderReplyMarkup("<img src=x onerror=evil()>")'),null);
 assert.equal(run('renderReplyMarkup("```py\\nunfinished")'),null);
 assert.equal(run('renderReplyMarkup("**x**".repeat(601))'),null);
 assert.equal(run('renderReplyMarkup("# Head\\n"+"line\\n".repeat(401))'),null);
 assert.equal(run('renderReplyMarkup("**x**"+"a".repeat(48001))'),null);
 run('showResult({text:markdown},"user")');assert.equal(get("messages").children.at(-1).textContent,markdown);
 run('showResult({ok:false,text:markdown})');assert.equal(get("messages").children.at(-1).textContent,markdown);
 run('showResult({ok:true,text:markdown,route:"local",latency_ms:1,citations:[{path:"sample",text:"**literal**"}]})');
 const rendered=get("messages").children.at(-1);assert.equal(rendered.children[0].className,"reply-markup");assert.equal(rendered.children[1].className,"meta");assert.equal(rendered.children[2].children[1].textContent,"**literal**");
 assert.equal(run('latestReply'),markdown);assert.equal(run('currentSessionChat().records.at(-1).result.text'),markdown);
 const markdownChat=run('activeChatId');get("newChat").onclick();const beforeReplay=requests.length;run("openSessionChat("+markdownChat+")");assert.equal(get("messages").children.at(-1).children[0].className,"reply-markup");assert.equal(requests.length,beforeReplay);
 {
  const finalBox=get("messages").children.at(-1),copyFinal=finalBox.children.at(-1).children[0],notice=finalBox.children.at(-1).children[1];
  let written=[];ctx.navigator.clipboard={writeText:async value=>written.push(value)};
  const count=requests.length;await copyFinal.onclick();assert.deepEqual(written,[markdown]);assert.match(notice.textContent,/Copied/);
  ctx.navigator.clipboard={writeText:async()=>{throw Error("denied")}};await copyFinal.onclick();assert.match(notice.textContent,/Select and copy/);
  ctx.navigator.clipboard={writeText:async value=>written.push(value)};
  run('showResult({ok:false,incomplete:true,finish_reason:"length",text:markdown})');
  const partialBox=get("messages").children.at(-1);await partialBox.children.at(-1).children[0].onclick();
  assert.equal(written.at(-1),"[Incomplete reply — length; not a completed answer]\n"+markdown);
  run('showResult({text:"Earlier ordinary prompt தமிழ்",editablePrompt:true},"user")');
  const promptBox=get("messages").children.at(-1),edit=promptBox.children.at(-1).children[0],editNotice=promptBox.children.at(-1).children[1];
  get("prompt").value="active draft";edit.onclick();assert.equal(get("prompt").value,"active draft");assert.match(editNotice.textContent,/Draft unchanged/);
  get("prompt").value="";run("stopped=true");edit.onclick();assert.equal(get("prompt").value,"");run("stopped=false");
  run("busy=true");edit.onclick();assert.equal(get("prompt").value,"");run("busy=false");
  get("remoteConsent").checked=true;const records=run("currentSessionChat().records.length");edit.onclick();
  assert.equal(get("prompt").value,"Earlier ordinary prompt தமிழ்");assert.equal(get("remoteConsent").checked,false);
  assert.equal(run("currentSessionChat().records.length"),records);assert.equal(requests.length,count);
  get("newChat").onclick();assert.equal(get("prompt").value,"");edit.onclick();assert.equal(get("prompt").value,"");
  await copyFinal.onclick();assert.equal(written.length,2);
  delete ctx.navigator.clipboard;
  // Real client send against synthetic NDJSON, then explicit edit after replay.
  get("mode").value="local";
  chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Fixture reply"}),encodeEvent({type:"final",result:{ok:true,text:"Fixture reply",route:"local Ollama fixture",model:"sample"}})]));
  await run('send("Ordinary sent fixture")');
  const sentId=run("activeChatId");
  assert.equal(run("currentSessionChat().records.at(-2).result.editablePrompt"),true);
  get("newChat").onclick();run("openSessionChat("+sentId+")");
  const sentUser=get("messages").children.find(x=>x.className==="message user");
  const beforeEdit=requests.length;sentUser.children.at(-1).children[0].onclick();
  assert.equal(get("prompt").value,"Ordinary sent fixture");assert.equal(requests.length,beforeEdit);
 }
 get("clearSessionChats").onclick();
 // Real client excerpt selection from a visible search hit, no hidden file read/send.
 {
  status.models={...status.models,local_available:true,local_model:"sample:1b",local_destination:"http://127.0.0.1:11435"};await run("refresh()");
  get("mode").value="local";get("remoteConsent").checked=false;
  ctx.hit={path:"notes.md",lines:"1-2",text:"banana தமிழ்\nsecond line"};
  run('showResult({ok:true,text:"Search match",route:"local retrieval",latency_ms:1,citations:[hit]})');
  const box=get("messages").children.at(-1),citation=box.children.find(x=>x.className==="citation"),button=citation.children[2];
  assert.equal(button.textContent,"Ask about this excerpt");
  const before=requests.length;get("prompt").value="draft";await button.onclick();assert.equal(get("prompt").value,"draft");
  get("prompt").value="";get("mode").value="gateway";await button.onclick();assert.equal(get("prompt").value,"");
  get("mode").value="local";await button.onclick();const draft=JSON.parse(get("prompt").value.slice(15));
  assert.equal(draft.sha256,createHash("sha256").update(ctx.hit.text).digest("hex"));assert.equal(draft.file,"notes.md");assert.equal(requests.length,before);
  assert.equal(get("remoteConsent").checked,false);assert.match(citation.children[3].textContent,/local|127.0.0.1/i);
  const recordCount=run("currentSessionChat().records.length"),historyCount=run("chatHistory.length");
  draft.question="Explain fixture";ctx.excerptSend="/excerptreview "+JSON.stringify(draft);
  chatReplies.push(async()=>streamResponse([encodeEvent({type:"delta",text:"Exact local answer"}),encodeEvent({type:"final",result:{ok:true,text:"Exact local answer",route:"local Ollama fixture",model:"sample:1b"}})]));
  await run("send(excerptSend)");const body=JSON.parse(requests.filter(x=>x.path==="/api/chat-stream").at(-1).body);
  assert.equal(body.mode,"local");assert.equal(body.allow_remote,false);assert.equal(body.history,undefined);
  assert.equal(run("currentSessionChat().records.length"),recordCount);assert.equal(run("chatHistory.length"),historyCount);
  get("newChat").onclick();await button.onclick();assert.equal(get("prompt").value,"");
  get("clearSessionChats").onclick();
 }
 // Actual production PCM resampling, recording flow and source revocation.
 const audioTone=(rate,hz,seconds=.5)=>run("Float32Array.from({length:"+Math.round(rate*seconds)+"},(_,i)=>.5*Math.sin(2*Math.PI*"+hz+"*i/"+rate+"))");
 const rms=(a,start=64,end=a.length-64)=>Math.sqrt(a.slice(start,end).reduce((n,x)=>n+x*x,0)/(end-start));
 for(const rate of [44100,48000,96000]){
  ctx.tone=audioTone(rate,1000);ctx.rate=rate;
  const a=run("resampleDictation([tone.slice(0,133),tone.slice(133)],tone.length,rate)");
  assert.equal(a.total,8000);assert.ok(Math.abs(rms(a.chunks[0])-.5/Math.sqrt(2))<.005);
  const b=run("resampleDictation([tone],tone.length,rate)");assert.deepEqual(a.chunks[0],b.chunks[0]);
  ctx.tone=audioTone(rate,12000);const high=run("resampleDictation([tone],tone.length,rate)");
  assert.ok(rms(high.chunks[0])<.01,"alias amplitude too high "+rate);
 }
 ctx.tone=audioTone(16000,1000);
 assert.equal(run("resampleDictation([tone],tone.length,16000).chunks[0]===tone"),true);
 assert.throws(()=>run("resampleDictation([tone],tone.length,8000)"));
 assert.throws(()=>run("resampleDictation([tone],tone.length+1,16000)"));
 assert.equal(run("nearSilent([new Float32Array(5000)],5000)"),true);
 assert.equal(run("nearSilent([tone],tone.length)"),false);
 class NativeRateContext extends FakeAudioContext{constructor(opt){if(opt)throw Error("16k unsupported");super();this.sampleRate=48000}}
 ctx.AudioContext=window.AudioContext=NativeRateContext;
 const beginNativeMic=get("listen").onclick();await settle();const inputMic=makeStream();micResolve(inputMic);await beginNativeMic;
 assert.equal(run("dictation.sampleRate"),48000);
 ctx.tone=audioTone(48000,1000,.5);run("dictation.node.port.onmessage({data:tone})");
 const countTranscribe=()=>requests.filter(r=>r.path==="/api/transcribe").length;
 const beforeTranscribe=countTranscribe();await get("listen").onclick();
 assert.equal(countTranscribe(),beforeTranscribe+1);assert.equal(inputMic.track.readyState,"ended");
 const audioRequest=JSON.parse(requests.filter(r=>r.path==="/api/transcribe").at(-1).body);
 const resampledWav=Buffer.from(audioRequest.wav,"base64");assert.equal(resampledWav.readUInt32LE(24),16000);assert.equal(resampledWav.readUInt32LE(40),16000);
 assert.equal(audioRequest.allow_local,true);assert.equal(run("dictation"),null);
 const silentMicStart=get("listen").onclick();await settle();const silentMic=makeStream();micResolve(silentMic);await silentMicStart;
 run("dictation.node.port.onmessage({data:new Float32Array(24000)})");await get("listen").onclick();
 assert.equal(countTranscribe(),beforeTranscribe+1);assert.match(get("voiceStatus").textContent,/No audible signal/);
 const endedMicStart=get("listen").onclick();await settle();const endedMic=makeStream(),endedMicEvents={};
 endedMic.track.addEventListener=(name,fn)=>endedMicEvents[name]=fn;micResolve(endedMic);await endedMicStart;
 run("dictation.node.port.onmessage({data:tone})");endedMicEvents.mute();assert.equal(run("dictation"),null);
 assert.equal(endedMic.track.readyState,"ended");assert.equal(countTranscribe(),beforeTranscribe+1);
 ctx.AudioContext=window.AudioContext=FakeAudioContext;
 // Genuine verification route only: strict metadata, explicit status, raw text.
 const verifiedResult=(complete,passed,total,checks)=>({ok:complete&&passed===total,route:"local verified checks",latency_ms:5,text:"Raw local evidence",verification:{complete,passed,total,checks}});
 const row=(step,check,passed,detail)=>({step,check,passed,detail});
 const pass=verifiedResult(true,2,2,[row(1,"csv_rows",true,"count 200"),row(2,"csv_metric",true,"mean 100.5")]);
 const fail=verifiedResult(true,1,2,[row(1,"calc",true,"4"),row(2,"contains",false,"not found <img src=x>")]);
 const incomplete=verifiedResult(false,1,3,[row(1,"text_sha256",true,"digest")]);
 ctx.pass=pass;ctx.fail=fail;ctx.incomplete=incomplete;
 const passCard=run("verificationCard(pass)");assert.equal(passCard.className,"verify-card verify-pass");
 assert.equal(passCard.children[0].children[1].textContent,"PASS");assert.match(passCard.children[1].textContent,/2\/2 checks passed/);
 assert.equal(passCard.children[2].children[0].children[0].children[0].textContent,"CSV row count");
 assert.equal(passCard.children.at(-1).tagName,"details");assert.equal(passCard.children.at(-1).children[1].textContent,"Raw local evidence");
 const failCard=run("verificationCard(fail)");assert.equal(failCard.className,"verify-card verify-fail");
 assert.equal(failCard.children[2].children[1].children[0].children[1].textContent,"FAIL");
 assert.equal(failCard.children[2].children[1].children[1].textContent,"not found <img src=x>");
 const incompleteCard=run("verificationCard(incomplete)");assert.equal(incompleteCard.className,"verify-card verify-incomplete");
 assert.match(incompleteCard.children[3].textContent,/Not complete/);
 ctx.fake={...pass,route:"local Ollama"};
 assert.equal(run("verificationCard(fake)"),null);assert.equal(run('verificationCard({text:"PASS: 2/2"})'),null);
 for(const malformed of [{...pass,ok:false},{...pass,model:"model"},
   {...pass,verification:{...pass.verification,passed:1}},{...pass,verification:{...pass.verification,total:9}},
   {...pass,verification:{...pass.verification,checks:[row(2,"csv_rows",true,"x"),row(1,"csv_rows",true,"x")]}},
   {...pass,verification:{...pass.verification,checks:[row(1,"arbitrary",true,"x"),row(2,"calc",true,"x")]}},
   {...pass,verification:{...pass.verification,checks:[{...row(1,"calc",true,"x"),action:"click"},row(2,"calc",true,"x")]}},
   {...pass,verification:{...pass.verification,checks:[row(1,"calc",true,"x".repeat(1501)),row(2,"calc",true,"x")]}}]){
   ctx.malformed=malformed;assert.equal(run("verificationCard(malformed)"),null);
 }
 get("mode").value="auto";chatReplies.push(async()=>pass);
 ctx.verifyPrompt="/verify "+JSON.stringify([{check:"csv_rows",file:"output.csv",equals:200},{check:"csv_metric",file:"output.csv",column:"voltage",metric:"mean",equals:100.5}]);await run("send(verifyPrompt)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-pass");
 assert.equal(run("currentSessionChat().records.at(-1).result.verification.passed"),2);
 const verifiedChat=run("activeChatId");get("newChat").onclick();const beforeVerifyReplay=requests.length;
 run("openSessionChat("+verifiedChat+")");assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-pass");assert.equal(requests.length,beforeVerifyReplay);
 chatReplies.push(async()=>fail);await run('send("/verify failure fixture")');
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-fail");
 chatReplies.push(async()=>incomplete);await run('send("/verify incomplete fixture")');assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-incomplete");
 assert.equal(run("currentSessionChat().records.at(-1).result.verification.complete"),false);
 run('showResult(fake)');assert.equal(run("currentSessionChat().records.at(-1).result.verification"),undefined);
 assert.match(fs.readFileSync("index.html","utf8"),/data-prompt='\/verify \[\{"check":"csv_rows"/);
 assert.match(fs.readFileSync("index.html","utf8"),/data-prompt='\/simulate rc \{"resistance_ohm"/);
 // JSON check names and explicit editable preset (no automatic send).
 const jsonPass=verifiedResult(true,2,2,[row(1,"json_count",true,"count 200"),row(2,"json_scalar",true,"scalar matches")]);
 ctx.jsonPass=jsonPass;const jc=run("verificationCard(jsonPass)");
 assert.equal(jc.children[2].children[0].children[0].children[0].textContent,"JSON container count");
 assert.equal(jc.children[2].children[1].children[0].children[0].textContent,"JSON scalar check");
 const preset=fs.readFileSync("index.html","utf8").match(/data-prompt='([^']+)'[^>]*>Verify JSON/)[1];
 assert.equal(JSON.parse(preset.slice(8))[0].check,"json_count");
 const requestsBeforePreset=requests.length;
 docEvents.click({target:{closest:()=>({dataset:{prompt:preset}})}});
 assert.equal(get("prompt").value,preset);assert.equal(requests.length,requestsBeforePreset);
 chatReplies.push(async()=>jsonPass);await run("send($('prompt').value)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-pass");
 // Paired CSV check preset is editable and cards show the genuine route only.
 const paired=verifiedResult(true,1,1,[row(1,"csv_compare",true,"max_abs_error 0.01")]);
 ctx.paired=paired;const pc=run("verificationCard(paired)");
 assert.equal(pc.children[2].children[0].children[0].children[0].textContent,"Paired CSV error check");
 const pairedPreset=fs.readFileSync("index.html","utf8").match(/data-prompt='([^']+)'[^>]*>Compare CSV columns/)[1];
 assert.equal(JSON.parse(pairedPreset.slice(8))[0].metric,"max_abs_error");
 const priorPaired=requests.length;docEvents.click({target:{closest:()=>({dataset:{prompt:pairedPreset}})}});
 assert.equal(get("prompt").value,pairedPreset);assert.equal(requests.length,priorPaired);
 chatReplies.push(async()=>paired);await run("send($('prompt').value)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card verify-pass");
 // Synchronized waveform command: explicit editable file preset, no auto send,
 // mode guard before any model/remote request; exact local route only.
 const wavePreset=fs.readFileSync("index.html","utf8").match(/data-prompt='([^']+)'[^>]*>Offline waveform/)[1];
 assert.equal(JSON.parse(wavePreset.slice("/csv-wavepower ".length)).file,"waveform.csv");
 const savedWaveMode=get("mode").value,waveBefore=requests.length;
 docEvents.click({target:{closest:()=>({dataset:{prompt:wavePreset}})}});
 assert.equal(get("prompt").value,wavePreset);assert.equal(requests.length,waveBefore);
 get("mode").value="gateway";get("remoteConsent").checked=true;
 await run("send($('prompt').value)");assert.equal(requests.length,waveBefore);assert.match(get("messages").children.at(-1).textContent,/Choose Offline tools/);
 get("mode").value="offline";get("remoteConsent").checked=false;
 chatReplies.push(async opt=>{const body=JSON.parse(opt.body);assert.equal(body.prompt,wavePreset);assert.equal(body.mode,"offline");assert.equal(body.allow_remote,false);assert.equal(body.history,undefined);return {ok:true,text:"Signed true sample PF = P/S: 0.6.",route:"local synchronized waveform power",latency_ms:1}});
 await run("send($('prompt').value)");assert.match(get("messages").children.at(-1).textContent,/PF = P\/S: 0.6/);
 const harmPreset=fs.readFileSync("index.html","utf8").match(/data-prompt='([^']+)'[^>]*>Offline waveform harmonic/)[1];
 assert.deepEqual(JSON.parse(harmPreset.slice("/csv-waveharmonics ".length)),{file:"waveform.csv",fundamental_hz:50,orders:[5,7]});
 const harmBefore=requests.length;docEvents.click({target:{closest:()=>({dataset:{prompt:harmPreset}})}});
 assert.equal(get("prompt").value,harmPreset);assert.equal(requests.length,harmBefore);
 for(const mode of ["local","gateway"]){get("mode").value=mode;get("remoteConsent").checked=true;await run("send($('prompt').value)");assert.equal(requests.length,harmBefore)}
 get("mode").value="offline";get("remoteConsent").checked=false;
 chatReplies.push(async opt=>{const body=JSON.parse(opt.body);assert.equal(body.prompt,harmPreset);assert.equal(body.mode,"offline");assert.equal(body.allow_remote,false);assert.equal(body.history,undefined);return {ok:true,text:"Current limited-order THD: 50 %",route:"local waveform harmonic projection",latency_ms:1}});
 await run("send($('prompt').value)");assert.match(get("messages").children.at(-1).textContent,/Current limited-order THD: 50 %/);
 get("mode").value=savedWaveMode;
 // Approved-note UI must verify observed backend digest against the exact user
 // approved payload. No model reply can directly supply the card.
 const note={id:"note-id",digest:"approval-secret-fixture",action:"new_note",payload:{title:"Evidence Note",body:"தமிழ் sample"}};
 const bytes=Buffer.from(note.payload.body+"\n","utf8");
 const noteResult={ok:true,route:"approved file write",text:"Created verified note",latency_ms:1,postcondition:{status:"verified",path:"notes/Evidence-Note.md",bytes:bytes.length,sha256:createHash("sha256").update(bytes).digest("hex")}};
 ctx.note=note;ctx.noteResult=noteResult;
 run("showResult(noteResult)");assert.notEqual(get("messages").children.at(-1).children[0]?.className,"verify-card note-evidence verify-pass");
 assert.equal(run("currentSessionChat().records.at(-1).result.noteOutcome"),undefined);
 run("showProposal(note)");approvalReplies.push(async opt=>{assert.equal(JSON.parse(opt.body).digest,note.digest);return noteResult});
 await run("handleApproval(true)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card note-evidence verify-pass");
 assert.equal(get("messages").children.at(-1).children[0].children[2].textContent,"SHA-256: "+noteResult.postcondition.sha256);
 assert.equal(run("currentSessionChat().records.at(-1).result.noteOutcome.status"),"verified");
 assert.equal(run("JSON.stringify(currentSessionChat().records).includes('approval-secret-fixture')"),false);
 const noteChat=run("activeChatId");get("newChat").onclick();const beforeNoteReplay=requests.length;
 run("openSessionChat("+noteChat+")");assert.equal(get("messages").children.at(-1).children[0].className,"verify-card note-evidence verify-pass");assert.equal(requests.length,beforeNoteReplay);
 for(const postcondition of [{...noteResult.postcondition,path:"notes/Wrong.md"},{...noteResult.postcondition,bytes:bytes.length+1},{...noteResult.postcondition,sha256:"0".repeat(64)},{...noteResult.postcondition,action:"run"},{status:"verified"}]){
  run("showProposal(note)");approvalReplies.push(async()=>({...noteResult,postcondition}));await run("handleApproval(true)");
  assert.equal(get("messages").children.at(-1).children[0].className,"verify-card note-evidence verify-incomplete");
  assert.equal(run("currentSessionChat().records.at(-1).result.ok"),false);
 }
 run("showProposal(note)");approvalReplies.push(async()=>({ok:false,route:"approval conflict",text:"Already exists",latency_ms:1}));await run("handleApproval(true)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card note-evidence verify-fail");
 run("showProposal(note)");approvalReplies.push(async()=>{throw Error("network")});await run("handleApproval(true)");
 assert.equal(get("messages").children.at(-1).children[0].className,"verify-card note-evidence verify-incomplete");
 run("showProposal(note)");approvalReplies.push(async()=>({ok:true,route:"denied",text:"Nothing changed",latency_ms:1}));await run("handleApproval(false)");
 assert.notEqual(get("messages").children.at(-1).children[0]?.className,"verify-card note-evidence verify-pass");
 // A late approval reply must not revive after global stop/resume.
 run("showProposal(note)");let lateApproval;
 approvalReplies.push(()=>new Promise(r=>lateApproval=r));const noteWaiting=run("handleApproval(true)");await settle();
 await get("stopAll").onclick();await get("resume").onclick();const countAfterStop=get("messages").children.length;
 lateApproval(noteResult);await noteWaiting;assert.equal(get("messages").children.length,countAfterStop);
 get("clearSessionChats").onclick();
 // Explicit check uses only the scoped local endpoint and no prompt.
 const checkedBefore=requests.filter(r=>r.path==="/api/gateway-check").length;
 get("mode").value="gateway";get("mode").onchange();
 await get("checkGateway").onclick();
 assert.equal(requests.filter(r=>r.path==="/api/gateway-check").length,checkedBefore+1);
 assert.match(get("gatewayCheckResult").textContent,/no AI request sent/);
 assert.equal(get("remoteConsent").checked,false);
 get("mode").value="auto";get("mode").onchange();
 // Status is passive: distinguish configured/paused from live model proof.
 status={...status,models:{...status.models,local_available:false,gateway_configured:true,gateway_ready:false}};
 await run("refresh()");assert.equal(get("status").textContent,"Free gateway paused");
 status={...status,models:{...status.models,gateway_ready:true}};
 await run("refresh()");assert.equal(get("status").textContent,"Free gateway configured");
 status={...status,models:{...status.models,local_available:false,gateway_configured:false,local_model:"text:1b",local_reason:"offline mode not confirmed"}};
 await run("refresh()");assert.equal(get("status").textContent,"Chat model unavailable");
 assert.match(get("routeInfo").textContent,/offline mode not confirmed/);
 status={...status,models:{...status.models,local_available:true,local_model:"text:1b",local_reason:"installed local model ready",local_destination:"http://127.0.0.1:11435"}};
 await run("refresh()");assert.equal(get("status").textContent,"Ready · text:1b");
 assert.match(get("routeInfo").textContent,/Selected: text:1b · local Ollama/);assert.match(get("routeInfo").textContent,/127.0.0.1:11435/);

 { // Actual backend-generated roster fixture, UI only (no provider sign-in).
 const catalog=JSON.parse(fs.readFileSync("agent_ui_fixture.json","utf8"));
 status={...status,models:{...status.models,local_available:true,gateway_configured:true,gateway_ready:true},agents:catalog};
 await run("refresh()");
 let requestsBeforeOpen=requests.length;get("toggleAgents").onclick();
 assert.equal(get("agentPanel").hidden,false);assert.equal(get("agentList").children.length,25);
 assert.equal(get("agentRanks").children.length,5);assert.equal(get("agentProfiles").children.length,10);
 assert.equal(get("agentQuickList").children.length,4);assert.equal(get("loginAccounts").children.length,10);
 assert.equal(get("loginAccounts").children[0].children.length,6);
 assert.equal(get("loginAccounts").children[0].children[1].children[1].disabled,true);
 get("agentMoreList").hidden=true;get("moreAgents").onclick();assert.equal(get("agentMoreList").hidden,false);
 assert.ok(get("agentMoreList").children.some(c=>c.children[0]?.textContent?.includes("GitHub Copilot")));
 assert.equal(requests.length,requestsBeforeOpen);

 // Explicit chooser readiness read: one authenticated local GET only,
 // no connected state, no account mutation, stale close ignored.
 assert.match(get("chooserCurrentRoute").textContent,/Selected: text:1b/);
 const primaryClaude=get("agentQuickList").children.find(c=>c.children[0]?.textContent.includes("Claude"));assert.ok(primaryClaude);
 assert.match(primaryClaude.children[0].textContent,/preferred slot 1/);assert.match(primaryClaude.children[1].textContent,/Saved preference/);
 const beforeChooserReads=requests.length;await get("refreshChooserReadiness").onclick();
 assert.equal(requests.length,beforeChooserReads+1);assert.equal(requests.at(-1).path,"/api/provider-connections");
 assert.match(get("chooserReadinessStatus").textContent,/Active external account\/model: none.*Zero provider requests/);
 let finishChooser;nextConnectionStatus=()=>new Promise(resolve=>finishChooser=resolve);
 const heldChooser=get("refreshChooserReadiness").onclick();while(!finishChooser)await settle();
 get("closeAgents").onclick();finishChooser(connectionFixture);await heldChooser;
 assert.equal(run("chooserReadiness"),null);get("toggleAgents").onclick();assert.match(get("chooserReadinessStatus").textContent,/not checked/);
 nextConnectionStatus=async()=>({...connectionFixture,providers:connectionFixture.providers.map((x,i)=>i===0?{...x,preferred_slot:5}:x)});
 assert.equal(await get("refreshChooserReadiness").onclick(),false);assert.equal(run("chooserReadiness"),null);
 nextConnectionStatus=async()=>({...connectionFixture,active:{provider:"gpt",slot:1}});
 assert.equal(await get("refreshChooserReadiness").onclick(),false);assert.equal(run("chooserReadiness"),null);

// Labels are independent of account preference, explicit local save only.
 let labelState={ok:true,schema:1,revision:0,labels:{}};
 slotLabelTransport=async data=>{if(!data)return labelState;assert.deepEqual(data,{provider:"claude",slot:2,label:"Study",revision:0});labelState={ok:true,schema:1,revision:1,labels:{"claude:2":"Study"}};return labelState};
 await get("manageSlotLabels").onclick();assert.equal(get("slotLabelEditor").hidden,false);get("slotLabelProvider").value="claude";get("slotLabelProvider").onchange();get("slotLabelSlot").value="2";get("slotLabelSlot").onchange();get("slotLabelText").value="Study";
 ctx.window.confirm=()=>false;const labelBefore=requests.length;await get("saveSlotLabel").onclick();assert.equal(requests.length,labelBefore);
 ctx.window.confirm=()=>true;await get("saveSlotLabel").onclick();assert.equal(run('friendlySlot("claude",2)'),"Study");assert.equal(run('agentCatalog.providers.get("claude").selected_slot'),1);
 assert.match(get("agentQuickList").children.find(c=>c.children[0]?.textContent.includes("Claude")).children[2].textContent,/Local label: Study/);
 assert.equal(run("providerHold"),null);
 // Settings uses numbered identity as the stable key, not the label. Local refresh only.
 assert.match(get("agentProfiles").children[0].children[1].children[1].textContent,/Slot 2 · Local label: Study · unconnected/);
 run('openSettings("agents")');await settle();get("connectionProvider").value="claude";get("connectionSlot").value="2";
 get("connectionSlot").replaceChildren(...Array.from({length:5},(_,i)=>Object.assign(new Element(),{value:String(i+1)})));
 get("connectionSlot").onchange();assert.match(get("connectionSlotLabel").textContent,/Reviewing Slot 2 · Local label: Study.*Saved preference: Slot 1/);
 assert.equal(get("connectionSlot").value,"2");assert.match(get("connectionSlot").options[1].textContent,/Study/);
 assert.match(get("connectionActive").textContent,/none/);
 const beforeNameRefresh=requests.length;
 labelState={ok:true,schema:1,revision:2,labels:{"claude:2":"Research","gpt:2":"Personal"}};
 assert.equal(await get("refreshConnectionLabels").onclick(),true);
 assert.equal(requests.length,beforeNameRefresh+1);assert.equal(requests.at(-1).path,"/api/slot-labels");assert.equal(requests.at(-1).body,undefined);
 assert.match(get("connectionSlotLabel").textContent,/Research/);assert.equal(get("connectionSlot").value,"2");
 get("connectionProvider").value="gpt";get("connectionProvider").onchange();assert.match(get("connectionSlotLabel").textContent,/Personal/);assert.doesNotMatch(get("connectionSlotLabel").textContent,/Research/);
 let releaseNames;slotLabelTransport=()=>new Promise(resolve=>releaseNames=resolve);
 const lateNames=get("refreshConnectionLabels").onclick();while(!releaseNames)await settle();
 run("setDrawer(null)");releaseNames(labelState);assert.equal(await lateNames,false);assert.equal(run("slotLabels"),null);
 assert.equal(run("providerHold"),null);slotLabelTransport=null;get("toggleAgents").onclick();

 requestsBeforeOpen=requests.length;
 assert.equal(get("agentProfiles").children[0].children[1].children.length,5);
 assert.equal(get("agentProfiles").children[3].children[1].children.length,1);
 const profileSelect=id=>get("agentProfiles").children[catalog.providers.findIndex(p=>p.id===id)].children[1];
 assert.equal(profileSelect("antigravity").children.length,3);
 assert.equal(profileSelect("copilot").children.length,3);
 assert.equal(requests.length,requestsBeforeOpen);
 const agentButton=id=>get("agentList").children[catalog.agents.findIndex(a=>a.id===id)].children[0];
 assert.match(agentButton("antigravity").title,/ACP v1 offline protocol fixture/);assert.match(agentButton("antigravity").title,/No provider requests/);
 assert.equal(agentButton("claude").disabled,true);assert.equal(run('chooseAgent("claude")'),false);assert.equal(requests.length,requestsBeforeOpen);
 for(const id of ["antigravity","copilot"]){
   assert.equal(agentButton(id).disabled,true);
   assert.equal(run('chooseAgent("'+id+'")'),false);
 }
 assert.equal(requests.length,requestsBeforeOpen);
 // Rank a different first preference, save manual profile 5. Never signs in.
 const prefs=get("agentRanks");prefs.children[0].children[2].onclick(); // move Claude down
 assert.equal(run("agentDraft.preferences[0]"),"gpt");
 prefs.children[4].children[3].onclick();assert.equal(run("agentDraft.preferences.length"),4);
 const calcRow=get("agentList").children[catalog.agents.findIndex(a=>a.id==="calculator")];
 calcRow.children[1].onclick();assert.equal(run("agentDraft.preferences.at(-1)"),"calculator");
 const profile=get("agentProfiles").children[0].children[1];profile.value="5";profile.onchange();
 const ag=profileSelect("antigravity");ag.value="3";ag.onchange();
 const cp=profileSelect("copilot");cp.value="2";cp.onchange();
 assert.equal(run("agentDraft.profiles.antigravity"),3);
 assert.equal(run("agentDraft.profiles.copilot"),2);
 assert.equal(requests.length,requestsBeforeOpen);
 await get("saveAgentPrefs").onclick();
 assert.match(get("agentStatus").textContent,/Saved and verified locally/);
 assert.equal(status.agents.providers[0].selected_slot,5);assert.equal(status.agents.preferences[0],"gpt");
 assert.equal(status.agents.providers.find(p=>p.id==="antigravity").selected_slot,3);
 assert.equal(status.agents.providers.find(p=>p.id==="copilot").selected_slot,2);
 assert.equal(requests.length,requestsBeforeOpen+2); // preference POST plus passive status refresh only
 const beforeReject=JSON.stringify(status.agents.preferences);rejectAgentPrefs=true;
 get("agentRanks").children[0].children[2].onclick();await get("saveAgentPrefs").onclick();assert.match(get("agentStatus").textContent,/not confirmed/i);assert.equal(JSON.stringify(status.agents.preferences),beforeReject);rejectAgentPrefs=false;
 get("closeAgents").onclick();get("toggleAgents").onclick();assert.equal(run("agentDraft.preferences[0]"),"gpt");
 // Choosing own AI clears remote consent and forces true local-only request.
 get("mode").value="gateway";get("remoteConsent").checked=true;get("prompt").value="Keep my draft";
 agentButton("seyvi").onclick();assert.equal(get("prompt").value,"Keep my draft");assert.equal(get("remoteConsent").checked,false);
 assert.equal(get("remoteConsent").disabled,true);assert.equal(run("activeAgent"),"seyvi");
 get("mode").value="gateway";get("remoteConsent").checked=true; // synthetic tamper
 await run('send("Own AI fixture")');
 let body=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);
 assert.equal(body.mode,"auto");assert.equal(body.allow_remote,false);
 // Local specialist requires explicit command and edits only, not automatic send.
 get("toggleAgents").onclick();get("prompt").value="";const beforeTemplate=requests.length;agentButton("calculator").onclick();
 assert.equal(get("prompt").value,"/calc ");assert.equal(requests.length,beforeTemplate);
 await run('send("unrelated")');assert.equal(requests.length,beforeTemplate);
 await run('send("/calc 1+2")');body=JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body);
 assert.equal(body.mode,"offline");assert.equal(body.allow_remote,false);
 // Existing gateway is separate, must still explicitly consent, no hidden history.
 get("toggleAgents").onclick();agentButton("free-gateway").onclick();assert.equal(get("remoteConsent").checked,false);assert.equal(get("remoteConsent").disabled,false);
 const beforeGateway=requests.length;await run('send("public fixture")');assert.equal(requests.length,beforeGateway);
 get("remoteConsent").checked=true;await run('send("public fixture")');
 body=JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body);assert.equal(body.mode,"gateway");assert.equal(body.allow_remote,true);assert.equal(body.history,undefined);
 // Explicit reviewed handoff: no hidden context, same chat, user edits.
 get("newChat").onclick();get("mode").value="local";get("mode").onchange();
 chatReplies.push(async()=>({ok:true,text:"Private detail to remove. Useful local answer.",route:"local Ollama synthetic",latency_ms:1}));
 await run('send("Earlier question in this chat")');
 const handoffId=run("activeChatId");assert.equal(run("chatHistory.length"),2);
 // Switching agents preserves local chat context but invalidates consent.
 assert.equal(run('chooseAgent("free-gateway")'),true);
 get("prompt").value="Follow-up";get("remoteConsent").checked=true;
 const handoffBefore=requests.length;get("reviewContext").onclick();
 assert.equal(get("contextReview").hidden,false);assert.equal(get("remoteConsent").checked,false);
 assert.match(get("contextExcerpt").value,/Private detail to remove/);
 assert.equal(requests.length,handoffBefore);
 get("remoteConsent").checked=true;await run('send($("prompt").value)');
 assert.equal(requests.length,handoffBefore);assert.match(get("contextReviewNotice").textContent,/Insert or discard/);
 // Discard does not change draft or issue a request.
 get("discardContext").onclick();assert.equal(get("prompt").value,"Follow-up");
 assert.equal(get("contextExcerpt").value,"");assert.equal(requests.length,handoffBefore);
 get("reviewContext").onclick();get("contextExcerpt").value="Useful local answer only.";
 get("appendContext").onclick();assert.equal(get("contextReview").hidden,true);
 assert.match(get("prompt").value,/Useful local answer only/);
 assert.equal(get("prompt").value.includes("Private detail"),false);
 assert.equal(get("remoteConsent").checked,false);assert.equal(requests.length,handoffBefore);
 const reviewedDraft=get("prompt").value;
 await run('send($("prompt").value)');assert.equal(requests.length,handoffBefore);
 get("remoteConsent").checked=true;get("prompt").value=reviewedDraft+" Extra edit";get("prompt").oninput();
 assert.equal(get("remoteConsent").checked,false);
 get("remoteConsent").checked=true;
 chatReplies.push(async()=>({ok:true,text:"Gateway continuation answer",route:"opt-in free gateway (may use cloud)",latency_ms:1}));
 await run('send($("prompt").value)');
 body=JSON.parse(requests.filter(r=>r.path==="/api/chat").at(-1).body);
 assert.equal(body.prompt,reviewedDraft+" Extra edit");assert.equal(body.history,undefined);
 assert.equal(body.allow_remote,true);assert.equal(body.prompt.includes("Private detail"),false);
 assert.equal(run("activeChatId"),handoffId);assert.equal(run("chatHistory.at(-1).content"),"Gateway continuation answer");
 // Gateway reply remains visible but is not automatically supplied to the local model.
 get("mode").value="local";get("mode").onchange();
 await run('send("Continue locally")');
 body=JSON.parse(requests.filter(r=>r.path==="/api/chat-stream").at(-1).body);
 assert.equal(body.allow_remote,false);assert.equal(body.history.at(-1).content,"Private detail to remove. Useful local answer.");assert.equal(body.history.some(x=>x.content.includes("Gateway continuation answer")),false);assert.equal(run('currentSessionChat().records.at(-1).result.context_scope_omitted'),1);const existingScope=run('localHistoryScope()');status.models={...status.models,local_model:"different:4b"};await run("refresh()");assert.equal(run('selectedLocalHistory(localHistoryScope()).length'),0);assert.notEqual(run('localHistoryScope()'),existingScope);status.models={...status.models,local_model:"text:1b"};await run("refresh()");
 assert.equal(run("activeChatId"),handoffId);
 // A local tool result is never selected as a conversation turn.
 await run('send("/calc 2+3")');
 assert.equal(run("chatHistory.at(-1).content"),"Default reply");
 assert.equal(run('chooseAgent("free-gateway")'),true);
 get("prompt").value="/calc 1+1";get("reviewContext").onclick();
 const beforeInvalid=requests.length;get("appendContext").onclick();
 assert.match(get("contextReviewNotice").textContent,/not a tool command/);
 assert.equal(requests.length,beforeInvalid);
 get("prompt").value="Follow-up";get("contextExcerpt").value="x".repeat(3201);get("appendContext").onclick();
 assert.match(get("contextReviewNotice").textContent,/3200/);
 assert.equal(get("prompt").value,"Follow-up");
 // No context moves to a new chat, including stale open review controls.
 get("newChat").onclick();assert.equal(get("contextExcerpt").value,"");
 assert.equal(get("contextReview").hidden,true);assert.equal(run("chatHistory.length"),0);
 assert.equal(run('chooseAgent("free-gateway")'),true);get("reviewContext").onclick();
 assert.equal(get("contextReview").hidden,true);assert.match(get("contextStatus").textContent,/No completed/);
 run("openSessionChat("+handoffId+")");assert.equal(run("chatHistory.some(x=>x.content==='Gateway continuation answer')"),true);
 assert.equal(run('chooseAgent("free-gateway")'),true);get("reviewContext").onclick();
 get("mode").value="local";get("mode").onchange();
 assert.equal(get("contextReview").hidden,true);assert.equal(get("contextExcerpt").value,"");
 assert.equal(run('chooseAgent("free-gateway")'),true);
 // Status revocation fails closed; no automatic fallback. New chat clears selection.
 status.agents=null;await run("refresh()");const beforeRevoked=requests.length;
 await run('send("should not route")');assert.equal(requests.length,beforeRevoked);
 get("newChat").onclick();assert.equal(run("activeAgent"),null);
 // Malformed or fake connected provider metadata rejected.
 ctx.fakeCatalog={...catalog,agents:catalog.agents.map(a=>a.id==="claude"?{...a,enabled:true,state:"available"}:a)};
 assert.equal(run("parseAgentCatalog(fakeCatalog)"),null);
 assert.deepEqual([...store.keys()],["localfirst.sidebar-expanded","seyvi.sidebar-v2"]);
 }
 // Backend-owned task metadata is rendered as status, never as authority.
 const task={id:"1234567890abcdef12345678",requested_mode:"offline",state:"unverified",evidence:"unverified",route:"approved app launch request",elapsed_ms:12.4};
 status={...status,tasks:[task,{...task,id:"invalid"},{...task,state:"done",evidence:"pending"}]};
 await run("refresh()");
 assert.equal(get("taskHistory").children.length,1);
 assert.match(get("taskHistory").children[0].children[0].textContent,/Outcome unverified/);
 ctx.taskFixture=task;
 run('showResult({ok:true,text:"Launch request submitted",route:taskFixture.route,latency_ms:12,task:taskFixture})');
 assert.ok(get("messages").children.at(-1).children.some(c=>/Outcome unverified/.test(c.textContent)));
 assert.equal(run('taskMetadata({...taskFixture,state:"done",evidence:"pending"})'),null);
 assert.equal(run('taskMetadata({...taskFixture,state:"__proto__"})'),null);
 // Text spelling "verified" alone cannot create a task state.
 run('showResult({ok:true,text:"I verified it."})');
 assert.ok(!get("messages").children.at(-1).children.some(c=>/Independent verification/.test(c.textContent)));
 // Stage84: integrated on-device browser fallback, synthetic recognition only.
 class FakeRecognition{
  static async available(opts){assert.equal(opts.processLocally,true);return "available"}
  start(){this.started=true} abort(){this.aborted=true}
 }
 FakeRecognition.prototype.processLocally=false;
 window.SpeechRecognition=FakeRecognition;
 run('stopVoice();clearPendingTranscript();speechBackend={};stopped=false;busy=false;voiceAvailability=originalVoiceAvailability');
 get("lang").value="ta-IN";get("prompt").value="";
 const voicePosts=()=>requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream"||r.path==="/api/approval").length;
 const n=voicePosts();
 await get("listen").onclick();
 const first=run("speech");assert.equal(first.processLocally,true);assert.equal(first.maxAlternatives,1);
 const result=(text,final=true)=>({resultIndex:0,results:[Object.assign([{transcript:text}],{isFinal:final})]});
 first.onresult(result("partial",false));assert.equal(get("prompt").value,"");
 first.onresult({resultIndex:0,results:[Object.assign([{transcript:"x"},{transcript:"y"}],{isFinal:true})]});
 first.onresult({resultIndex:0,results:[Object.assign([{transcript:"x"}],{isFinal:true}),Object.assign([{transcript:"y"}],{isFinal:true})]});
 first.onresult(result("x".repeat(8001)));assert.equal(get("prompt").value,"");
 const mixed="24 V மின்னழுத்தம், MOSFET current 5 A";
 first.onresult(result(mixed));assert.equal(get("prompt").value,mixed);assert.equal(run("speech"),null);assert.equal(first.aborted,true);
 first.onresult(result("late duplicate"));assert.equal(get("prompt").value,mixed);assert.equal(voicePosts(),n);
 get("prompt").value="";await get("listen").onclick();
 const second=run("speech");get("lang").value="en-IN";await get("lang").onchange();
 second.onresult(result("old language"));assert.equal(get("prompt").value,"");assert.equal(second.aborted,true);
 // A typed send supersedes unfinished recognition. The late result cannot
 // refill the next draft or send another message.
 await get("listen").onclick();const third=run("speech");
 get("mode").value="offline";get("mode").onchange();await run('send("typed interruption")');
 third.onresult(result("late speech"));assert.equal(get("prompt").value,"");assert.equal(third.aborted,true);assert.equal(voicePosts(),n+1);
 // Steering interrupts only the reply that was active when recognition began.
 let finishSteering;chatReplies.push(()=>new Promise(resolve=>finishSteering=resolve));
 const steeringRequest=run('send("Explain this slowly")');while(!finishSteering)await settle();
 const beforeSteer=voicePosts();await get("listen").onclick();const steeringSpeech=run("speech");
 steeringSpeech.onresult(result("24 V விளக்கவும்"));
 assert.equal(get("prompt").value,"");assert.equal(get("transcriptReview").hidden,false);assert.equal(get("interruptWithTranscript").disabled,false);
 ctx.window.confirm=()=>false;get("interruptWithTranscript").onclick();assert.equal(run("Boolean(chatRequest)"),true);assert.equal(voicePosts(),beforeSteer);
 ctx.unrelatedCalculator={id:"unrelated",project:"demo",launch:new Element, cancel:new Element,notice:new Element};run("calculatorChatTask=unrelatedCalculator");
 const nativeCancelBefore=requests.filter(x=>x.path==="/api/native-calculator-cancel").length;
 ctx.window.confirm=()=>true;get("interruptWithTranscript").onclick();assert.equal(run("chatRequest"),null);
 assert.equal(run("calculatorChatTask"),ctx.unrelatedCalculator);assert.equal(requests.filter(x=>x.path==="/api/native-calculator-cancel").length,nativeCancelBefore);
 run("calculatorChatTask=null");delete ctx.unrelatedCalculator;
 assert.equal(get("prompt").value,"24 V விளக்கவும்");assert.equal(get("transcriptReview").hidden,true);assert.equal(voicePosts(),beforeSteer);
 finishSteering({ok:true,text:"late old reply",route:"fixture"});await steeringRequest;
 assert.equal(get("prompt").value,"24 V விளக்கவும்");assert.equal(voicePosts(),beforeSteer);
 get("prompt").value="";
 // A completed older reply cannot authorize cancelling a new reply.
 let finishOld;chatReplies.push(()=>new Promise(resolve=>finishOld=resolve));const oldSteer=run('send("earlier reply")');while(!finishOld)await settle();
 await get("listen").onclick();const oldSpeech=run("speech");
 oldSpeech.onresult(result("keep this correction"));assert.equal(get("interruptWithTranscript").disabled,false);
 finishOld({ok:true,text:"earlier done",route:"fixture"});await oldSteer;
 let finishNew;chatReplies.push(()=>new Promise(resolve=>finishNew=resolve));const newerSteer=run('send("newer reply")');while(!finishNew)await settle();
 get("interruptWithTranscript").onclick();assert.equal(run("Boolean(chatRequest)"),true);assert.match(get("transcriptNotice").textContent,/no longer active/);
 finishNew({ok:true,text:"newer done",route:"fixture"});await newerSteer;
 get("discardTranscript").onclick();assert.equal(get("transcriptReview").hidden,true);get("prompt").value="";

 // Exercise timer callback without waiting twelve real seconds or accessing audio.
 let deadline;const actualTimer=ctx.setTimeout,actualClear=ctx.clearTimeout;
 ctx.setTimeout=(f,ms)=>{assert.equal(ms,12000);deadline=f;return 4242};ctx.clearTimeout=()=>{};
 await get("listen").onclick();const fourth=run("speech");assert.equal(typeof deadline,"function");deadline();
 assert.equal(fourth.aborted,true);fourth.onresult(result("timeout late"));assert.equal(get("prompt").value,"");assert.equal(voicePosts(),n+4);
 ctx.setTimeout=actualTimer;ctx.clearTimeout=actualClear;delete window.SpeechRecognition;
 // Stage100 actual mock selector UI callbacks; transport injected, no model.
 const mockPosts=()=>requests.filter(x=>x.path==="/api/mock-selector");
 const realPosts=()=>requests.filter(x=>x.path==="/api/chat"||x.path==="/api/chat-stream").length;
 const initialRealPosts=realPosts();let mockRev=0,activeRoute=null,connected=false,hold=null;
 const labToken="a".repeat(32);
 mockTransport=async p=>{
  if(p.op==="open")assert.deepEqual(p,{op:"open",approved:true});
  else{assert.equal(p.session,labToken);assert.equal(p.revision,mockRev);mockRev++}
  if(p.op==="connect")connected=true;
  if(p.op==="select"){assert.ok(connected);activeRoute={active_provider:p.provider,active_account:p.slot,active_model:"mock-"+p.provider+"-"+p.mode,destination:"mock://"+p.provider+"/slot/"+p.slot,cost:"Mock only; no actual request or charge"}}
  if(p.op==="close")return {ok:true,mock_only:true,provider_requests:0,closed:true};
  const response={ok:true,session:labToken,revision:mockRev,mock_only:true,provider_requests:0,route:{mock_only:true,provider_requests:0,active_ready:!!activeRoute,slots:[["gpt",5,connected?"mock-connected":"unconnected"]],...activeRoute},history:p.op==="send"?[{role:"user",text:p.prompt},{role:"assistant",text:"synthetic reply"}]:[],review:null};
  if(p.op==="review")response.review={source:{provider:"claude",slot:1},destination:{destination:"mock://gpt/slot/5",scope:{provider:"gpt",slot:5},model:"mock-gpt-fast"},context:[{role:"user",text:"private useful excerpt tail",excluded:false},{role:"assistant",text:"",excluded:true}]};
  if(p.op==="handoff"){assert.deepEqual(p.excerpts,["useful excerpt",""]);response.history=[{role:"reviewed-user",text:"useful excerpt"}];response.transfer_receipt={schema:1,kind:"synthetic-text-only",source:{provider:"claude",slot:1},destination:{provider:"gpt",slot:5},model:"mock-gpt-fast",selected:2,copied:1,omitted:1,trimmed:1,excluded_risky:1,attachments:0,tool_outputs:0,pending_work:0,provider_requests:0}}
  if(hold)await new Promise(r=>hold=r);
  return response
 };
 run("stopped=false;mockReset()");
 get("openMockSelector").onclick();assert.equal(mockPosts().length,0);
 await get("mockOpen").onclick();assert.equal(get("mockControls").hidden,false);
 get("mockProvider").value="gpt";get("mockSlot").value="5";get("mockProvider").onchange();
 get("mockModelSearch").value="fast";get("mockModelSearch").oninput();
 assert.deepEqual(get("mockModel").children.map(x=>x.textContent),["mock-gpt-fast"]);
 await get("mockConnect").onclick();assert.equal(get("mockRoute").textContent,"No active ready mock route");
 get("mockPrompt").value="unsent old mock draft";await get("mockSelect").onclick();assert.equal(get("mockPrompt").value,"");assert.match(get("mockRoute").textContent,/gpt · Account 5 · mock-gpt-fast · mock:\/\/gpt\/slot\/5/);
 get("mockPrompt").value="synthetic hello";await get("mockSend").onclick();
 assert.equal(get("mockHistory").children.length,2);assert.equal(realPosts(),initialRealPosts);
 get("mockSourceProvider").value="claude";get("mockSourceSlot").value="1";get("mockIndices").value="0,1";await get("mockReview").onclick();
 const ed=get("mockExcerptEditors").children;assert.equal(ed.length,2);assert.equal(ed[1].children[0].disabled,true);
 ed[0].children[0].value="forged";const beforeBad=mockPosts().length;await get("mockApprove").onclick();assert.equal(mockPosts().length,beforeBad);
 ed[0].children[0].value="useful excerpt";ed[1].children[0].value="";run("mockRender()");assert.equal(ed[0].children[0].value,"useful excerpt");
 await get("mockApprove").onclick();assert.equal(get("mockHistory").children[0].textContent,"0 · reviewed-user: useful excerpt");assert.equal(get("mockExcerptEditors").children.length,0);assert.match(get("mockTransferReceipt").textContent,/1 copied, 1 omitted.*1 risky source messages.*No attachment/);

 await get("mockSignout").onclick(); // fixture transport only; actual signout covered HTTP
 await get("mockClose").onclick();assert.equal(get("mockControls").hidden,true);assert.equal(get("mockHistory").children.length,0);
 assert.equal(realPosts(),initialRealPosts);assert.equal(mockPosts().length,8);
 mockTransport=null;
 // Real readiness is distinct from mock sessions, with no authorization POST.
 {
  status={...status,agents:JSON.parse(fs.readFileSync("agent_ui_fixture.json","utf8")),stopped:false};await run("refresh()");
  run('openSettings("agents")');await settle();
  get("connectionProvider").value="claude";get("connectionSlot").value="5";get("connectionSlot").onchange();
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionActivate").disabled,true);assert.equal(get("connectionSignout").disabled,true);
  assert.match(get("connectionIdentity").textContent,/Empty/);assert.match(get("connectionActive").textContent,/none/);
  assert.equal(get("connectionMethod").children[0].textContent,"Official Claude Console API key");
  assert.match(get("connectionSetupHeading").textContent,/Claude.*Slot 5/);assert.match(get("connectionSetupSteps").children[0].textContent,/Official Claude Code/);assert.match(get("connectionSetupSteps").children[2].textContent,/costs are separate/);assert.match(get("connectionSetupNext").textContent,/No verified account/);
  assert.ok(get("connectionModel").children.some(x=>x.textContent.includes("candidate only")));
  const count=requests.length;get("connectionPrefer").onclick();assert.equal(run("agentDraft.profiles.claude"),5);
  assert.equal(requests.length,count);assert.match(get("connectionNotice").textContent,/draft|staged/);
  get("connectionProvider").value="gpt";get("connectionProvider").onchange();
  assert.equal(get("connectionMethod").children[0].textContent,"Sign in with ChatGPT (official browser consent)");
  assert.equal(get("connectionModel").disabled,true);assert.ok(get("connectionGates").children.some(x=>x.textContent.includes("crypto")));
  assert.match(get("connectionSetupSteps").children[0].textContent,/Identity alone/);assert.match(get("connectionSetupSteps").children[2].textContent,/Settings → Usage/);
  get("connectionProvider").value="gemini";get("connectionProvider").onchange();
  assert.match(get("connectionDestination").textContent,/generativelanguage.googleapis.com/);
  assert.ok(get("connectionOfficial").children[0].href.startsWith("https://ai.google.dev/"));
  assert.match(get("connectionSetupSteps").children[0].textContent,/registered app client/);assert.match(get("connectionSetupSteps").children[2].textContent,/do not enable paid billing/);assert.equal(get("connectionSetupLinks").children[0].rel,"noopener noreferrer");
  // Forged connected-ready response never enables anything.
  nextConnectionStatus=async()=>({...connectionFixture,authorization_enabled:true});
  await get("connectionRefresh").onclick();assert.equal(run("connectionView"),null);assert.equal(get("connectionConnect").disabled,true);
  let resolve;nextConnectionStatus=()=>new Promise(r=>resolve=r);
  const delayed=get("connectionRefresh").onclick();await settle();run("setDrawer(null)");resolve(connectionFixture);await delayed;
  assert.equal(run("connectionView"),null);assert.equal(get("connectionPrefer").disabled,true);
  assert.equal(requests.filter(x=>x.path.startsWith("/api/provider-")&&x.body!==undefined).length,0);
 }
 // Selecting an unavailable real account is a distinct held intent, never the old chat route.
 {
  status={...status,agents:JSON.parse(fs.readFileSync("agent_ui_fixture.json","utf8")),stopped:false};await run("refresh()");
  get("mode").value="gateway";get("mode").onchange();get("remoteConsent").checked=true;get("prompt").value="Keep this private draft";
  const before=realPosts(),beforeAuth=requests.filter(r=>r.path==="/api/siwc-account-ui"||r.path==="/api/siwc-enrollment-status"||r.path==="/api/agent-preferences").length;
  run("openAgentPanel()");const gptGroup=get("agentQuickList").children.find(c=>c.children[0]?.textContent.includes("GPT / OpenAI"));assert.ok(gptGroup);gptGroup.children[3].onclick();await settle();
  assert.equal(run("providerHold.id"),"gpt");assert.equal(run("providerHold.slot"),3);assert.equal(run("activeAgent"),null);assert.equal(get("connectionProvider").value,"gpt");assert.equal(get("connectionSlot").value,"3");
  assert.equal(get("providerHold").hidden,false);assert.match(get("providerHoldHeading").textContent,/ChatGPT.*Slot 3/);assert.match(get("providerHoldRoute").textContent,/Active model and chat destination: none.*auth.openai.com/);
  assert.equal(get("remoteConsent").checked,false);assert.equal(get("remoteConsent").disabled,true);assert.equal(get("send").disabled,true);assert.equal(get("prompt").value,"Keep this private draft");assert.equal(realPosts(),before);assert.equal(requests.filter(r=>r.path==="/api/siwc-account-ui"||r.path==="/api/siwc-enrollment-status"||r.path==="/api/agent-preferences").length,beforeAuth);
  run("setDrawer(null)");await run('send("Keep this private draft")');assert.equal(realPosts(),before);assert.equal(get("prompt").value,"Keep this private draft");assert.equal(get("mode").value,"gateway");assert.match(get("routeInfo").textContent,/Chat blocked/);
  await run("refresh()");assert.equal(get("send").disabled,true);get("remoteConsent").checked=true;get("remoteConsent").onchange();assert.equal(get("remoteConsent").checked,false);
  const savedCatalog=status.agents;status={...status,agents:null};await run("refresh()");assert.equal(get("send").disabled,true);assert.equal(get("providerHoldReview").disabled,true);assert.match(get("providerHoldNotice").textContent,/catalog unavailable/);status={...status,agents:savedCatalog};await run("refresh()");
  get("providerHoldReview").onclick();await settle();assert.equal(get("connectionProvider").value,"gpt");assert.equal(get("connectionSlot").value,"3");
  nextConnectionStatus=async()=>({...connectionFixture,siwc_status_review:true});await get("connectionRefresh").onclick();assert.equal(get("siwcStatusPanel").hidden,false);
  const inspectRequests=[];const realScope=process.env.LF_ACCOUNT_SCOPE_ORIGIN;
  const selectedHTTP=async d=>{assert.match(realScope,/^http:\/\/127\.0\.0\.1:\d+$/);const res=await fetch(realScope+"/api/siwc-enrollment-status",{method:"POST",headers:{"X-LocalFirst-Token":process.env.LF_ACCOUNT_SCOPE_TOKEN,"Origin":realScope,"Content-Type":"application/json"},body:JSON.stringify(d)});assert.equal(res.status,200);return res.json()};
  siwcStatusTransport=async d=>{inspectRequests.push(d);return realScope?selectedHTTP(d):{schema:1,slot:3,state:"access_expired",stored_plan_scope:true,usage_state:"pending",fixture_only:true,live_enabled:false,inference_verified:false,active:false,provider_requests:0}};
  assert.equal(inspectRequests.length,0);await get("siwcStatusInspect").onclick();assert.deepEqual(inspectRequests,[{slot:3}]);assert.match(get("providerHoldNotice").textContent,/Last synthetic inspection.*expired.*Usage: pending.*do not retry, reset, or switch accounts/);
  assert.match(get("connectionSetupNext").textContent,/no retry, reset, reauthorization or switch/);get("connectionSlot").value="4";get("connectionSlot").onchange();assert.equal(run("providerHold.slot"),3);assert.match(get("connectionSetupNext").textContent,/no retry, reset, reauthorization or switch/);assert.match(get("connectionSetupNext").textContent,/held ChatGPT Slot 3.*selected Slot 4/i);// Selected-slot response may arrive after a deliberate slot change. The historical hold must keep its own slot, and the new slot must not inherit stale evidence.
  let finishPrior;siwcStatusTransport=async d=>{assert.equal(d.slot,4);const gate=new Promise(r=>finishPrior=r);if(realScope){const response=await selectedHTTP(d);await gate;return response}return gate};
  const lateInspect=get("siwcStatusInspect").onclick();await settle();get("connectionSlot").value="5";get("connectionSlot").onchange();
  finishPrior({schema:1,slot:4,state:"empty",stored_plan_scope:false,usage_state:"pending",fixture_only:true,live_enabled:false,inference_verified:false,active:false,provider_requests:0});await lateInspect;
  if(realScope)console.error("ACCOUNT_SCOPE_ACTUAL_HTTP: held slot 3, stale slot 4 response discarded, selected slot 5 remains unassessed; no model request");
  assert.equal(run("selectedStatusSnapshot"),null);assert.equal(run("providerHold.slot"),3);assert.match(get("connectionSetupNext").textContent,/held ChatGPT Slot 3.*selected Slot 5/i);assert.equal(get("send").disabled,true);
  run("setDrawer(null)");assert.match(get("providerHoldNotice").textContent,/Usage: pending/);siwcStatusTransport=null;
  run("openAgentPanel()");const sameGPT=get("agentQuickList").children.find(c=>c.children[0]?.textContent.includes("GPT / OpenAI"));sameGPT.children[3].onclick();await settle();assert.match(get("providerHoldNotice").textContent,/Usage: pending/);assert.equal(get("send").disabled,true);run("setDrawer(null)");
  // Inspecting another slot is not choosing that slot for chat. Explicit review intent is separate from preference save or login.
  run('openSettings("agents")');await settle();get("connectionProvider").value="gemini";get("connectionSlot").value="2";get("connectionProvider").onchange();assert.equal(run("providerHold.id"),"gpt");
  get("connectionModel").value="gemini-helium";get("connectionModel").onchange();assert.equal(get("connectionChatIntent").disabled,false);get("connectionChatIntent").onclick();
  assert.equal(run("providerHold.id"),"gemini");assert.equal(run("providerHold.slot"),2);assert.equal(run("providerHold.candidate"),"gemini-helium");assert.equal(run("providerHold.review"),null);assert.match(get("providerHoldRoute").textContent,/Candidate model: gemini-helium.*Active model and chat destination: none/);assert.equal(get("connectionActivate").disabled,true);
  run("setDrawer(null)");get("providerHoldReview").onclick();await settle();assert.equal(get("connectionProvider").value,"gemini");assert.equal(get("connectionSlot").value,"2");assert.equal(get("connectionModel").value,"gemini-helium");assert.equal(get("prompt").value,"Keep this private draft");assert.equal(realPosts(),before);
  run("setDrawer(null)");status={...status,stopped:true};await run("refresh()");assert.equal(get("providerHoldClear").disabled,true);status={...status,stopped:false};await run("refresh()");assert.equal(get("send").disabled,true);assert.equal(run("providerHold.slot"),2);
  get("providerHoldClear").onclick();assert.equal(run("providerHold"),null);assert.equal(get("providerHold").hidden,true);assert.equal(get("mode").value,"offline");assert.equal(get("prompt").value,"Keep this private draft");assert.equal(realPosts(),before);
  run("openAgentPanel()");const agGroup=get("agentMoreList").children.find(c=>c.children[0]?.textContent.includes("Google Antigravity"));assert.ok(agGroup);agGroup.children[3].onclick();await settle();assert.equal(run("providerHold.id"),"antigravity");assert.equal(run("providerHold.slot"),3);assert.match(get("providerHoldNotice").textContent,/not independent verified logins/);assert.equal(run("agentDraft.profiles.antigravity"),savedCatalog.providers.find(p=>p.id==="antigravity").selected_slot);run("setDrawer(null)");
  assert.equal(run('chooseAgent("calculator")'),true);assert.equal(run("providerHold"),null);assert.equal(get("prompt").value,"Keep this private draft");assert.equal(realPosts(),before);get("prompt").value="";get("mode").value="auto";get("mode").onchange();
 }
 // Authenticated SIWC fixture UI explicitly selects and confirms one slot.
 {
  run('openSettings("agents")');await settle();
  get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();
  assert.equal(get("siwcFixturePanel").hidden,true);
  nextConnectionStatus=async()=>({...connectionFixture,siwc_fixture_enabled:true});
  await get("connectionRefresh").onclick();assert.equal(get("siwcFixturePanel").hidden,false);
  const t="a".repeat(32),ops=[];
  siwcFixtureTransport=async d=>{ops.push(d);return {ok:true,fixture_only:true,live_enabled:false,provider_requests:0,slot:3,ticket:d.op==="finish"?null:t,state:d.op==="prepare"?"prepared":d.op==="begin"?"waiting":d.op==="finish"?"fixture_saved":"cancelled"}};
  await get("siwcPrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",provider:"gpt",slot:3});
  assert.equal(get("siwcBegin").disabled,false);await get("siwcBegin").onclick();
  assert.deepEqual(ops[1],{op:"begin",slot:3,ticket:t,confirmed:true,synthetic_plan_consent:true});
  await get("siwcFinish").onclick();assert.deepEqual(ops[2],{op:"finish",slot:3,ticket:t});
  assert.match(get("siwcNotice").textContent,/Synthetic protected record saved/);
  assert.equal(get("connectionConnect").disabled,true);
  await get("siwcPrepare").onclick();get("connectionSlot").value="4";get("connectionSlot").onchange();await settle();
  assert.equal(ops.at(-1).op,"cancel");assert.equal(get("siwcBegin").disabled,true);
  run("setDrawer(null)");siwcFixtureTransport=null;
 }
 // Selected protected status is explicitly requested, local record not live access.
 {
  run('openSettings("agents")');await settle();
  get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();
  assert.equal(get("siwcStatusPanel").hidden,true);
  nextConnectionStatus=async()=>({...connectionFixture,siwc_status_review:true});
  await get("connectionRefresh").onclick();assert.equal(get("siwcStatusPanel").hidden,false);
  const result={schema:1,slot:3,state:"local_record_saved",stored_plan_scope:true,usage_state:"limit",fixture_only:true,live_enabled:false,inference_verified:false,active:false,provider_requests:0};
  siwcStatusTransport=async d=>{assert.deepEqual(d,{slot:3});return result};
  await get("siwcStatusInspect").onclick();assert.match(get("siwcStatusNotice").textContent,/Synthetic fixture.*Protected authorization record saved.*limit.*No live account/);
  const evidence=()=>get("connectionEvidence").children.map(x=>x.textContent).join(" ");
  assert.match(evidence(),/Synthetic fixture.*Stored plan permission present.*Usage: limit.*Blocked/);
  siwcStatusTransport=async()=>({...result,stored_plan_scope:false,usage_state:"ready"});
  await get("siwcStatusInspect").onclick();assert.match(evidence(),/Identity record only.*Usage: ready.*Inference disabled/);
  siwcStatusTransport=async()=>({...result,stored_plan_scope:true,usage_state:"ready"});
  await get("siwcStatusInspect").onclick();assert.match(evidence(),/Stored plan permission present.*Usage: ready.*Inference disabled/);

  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionActivate").disabled,true);
  let resolve;siwcStatusTransport=()=>new Promise(r=>resolve=r);
  const pending=get("siwcStatusInspect").onclick();await settle();get("connectionSlot").value="4";get("connectionSlot").onchange();resolve(result);await pending;
  assert.equal(get("siwcStatusNotice").textContent,"Select ChatGPT slot and Inspect.");assert.match(evidence(),/No selected-slot evidence/);
  siwcStatusTransport=null;run("setDrawer(null)");
 }
 // Read-only two existing protected stores: explicit inspect, redacted provider-wide hold.
 {
  run('openSettings("agents")');await settle();
  const mode={...connectionFixture,account_record_review:{fixture_only:true}};
  const prior=requests.filter(r=>r.path==="/api/account-record-review").length;
  nextConnectionStatus=async()=>({...mode,siwc_status_review:true});await get("connectionRefresh").onclick();assert.equal(get("connectionPairPanel").hidden,true);
  nextConnectionStatus=async()=>mode;await get("connectionRefresh").onclick();assert.equal(get("connectionPairPanel").hidden,false);
  assert.equal(requests.filter(r=>r.path==="/api/account-record-review").length,prior);
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionPrefer").disabled,true);assert.equal(get("saveAgentPrefs").disabled,true);
  const rows=(isGPT)=>Array.from({length:5},(_,n)=>({slot:n+1,record_state:isGPT?(n===2?"access_expired":"empty"):(n===1?"local_key_saved":"no_local_key"),stored_plan_scope:isGPT&&n===2}));
  const result={schema:1,state:"available",fixture_only:true,live_enabled:false,inference_verified:false,active:false,provider_requests:0,
   providers:[{provider:"gpt",usage_state:"pending",slots:rows(true)},{provider:"gemini",usage_state:"unverified",slots:rows(false)}]};
  let sent=[];pairReviewTransport=async d=>{sent.push(d);return result};
  await get("connectionPairInspect").onclick();assert.deepEqual(sent,[{inspect:true}]);assert.equal(get("connectionPairRows").children.length,2);
  const groups=get("connectionPairRows").children;assert.equal(groups[0].children.length,7);assert.equal(groups[1].children.length,7);
  assert.match(groups[0].children[1].textContent,/all five slots: pending/);assert.match(groups[0].children[4].textContent,/Slot 3.*Stored access expired.*present/);
  assert.match(groups[1].children[3].textContent,/Slot 2.*Protected project key saved/);assert.match(groups[1].children[1].textContent,/remain unverified/);
  assert.match(get("connectionPairNotice").textContent,/Synthetic fixture.*No active account or model/);
  pairReviewTransport=async()=>({...result,provider_requests:1});await get("connectionPairInspect").onclick();assert.equal(get("connectionPairRows").children.length,0);assert.match(get("connectionPairNotice").textContent,/No record is assumed empty or ready/);
  pairReviewTransport=async()=>({...result,providers:[result.providers[0],{...result.providers[1],usage_state:"ready"}]});
  await get("connectionPairInspect").onclick();assert.equal(get("connectionPairRows").children.length,0);
  pairReviewTransport=async()=>({...result,providers:[{...result.providers[0],slots:[{...result.providers[0].slots[0],token:"forged"},...result.providers[0].slots.slice(1)]},result.providers[1]]});
  await get("connectionPairInspect").onclick();assert.equal(get("connectionPairRows").children.length,0);
  let resolve;pairReviewTransport=()=>new Promise(r=>resolve=r);
  const pending=get("connectionPairInspect").onclick();await settle();assert.ok(resolve);run("setDrawer(null)");resolve(result);await pending;assert.equal(get("connectionPairRows").children.length,0);assert.equal(get("connectionPairPanel").hidden,true);
  run('openSettings("agents")');await settle();nextConnectionStatus=async()=>mode;await get("connectionRefresh").onclick();
  pairReviewTransport=async()=>result;await get("connectionPairInspect").onclick();assert.equal(get("connectionPairRows").children.length,2);
  run("stopped=true;renderConnectionPanel()");assert.equal(get("connectionPairPanel").hidden,true);assert.equal(get("connectionPairRows").children.length,0);run("stopped=false");
  pairReviewTransport=null;run("setDrawer(null)");
 }
 // Optional explicit three-root review: all records or none, no provider activation.
 {
  run('openSettings("agents")');await settle();
  const mode={...connectionFixture,account_record_review:{fixture_only:true,providers:["gpt","gemini","claude"]}};
  const prior=requests.filter(r=>r.path==="/api/account-record-review").length;
  nextConnectionStatus=async()=>({...mode,account_record_review:{fixture_only:true,providers:["gpt","claude","gemini"]}});
  await get("connectionRefresh").onclick();assert.equal(get("connectionPairPanel").hidden,true);
  nextConnectionStatus=async()=>mode;await get("connectionRefresh").onclick();assert.equal(get("connectionPairPanel").hidden,false);
  assert.match(get("connectionPairHeading").textContent,/ChatGPT, Gemini and Claude/);
  assert.equal(get("connectionPairInspect").textContent,"Inspect three existing protected records");
  assert.equal(requests.filter(r=>r.path==="/api/account-record-review").length,prior);
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionActivate").disabled,true);
  assert.equal(get("connectionSignout").disabled,true);assert.equal(get("connectionPrefer").disabled,true);
  const rows=(saved,local)=>Array.from({length:5},(_,n)=>({slot:n+1,
       record_state:local?(saved.includes(n+1)?"local_key_saved":"no_local_key"):(saved.includes(n+1)?"access_expired":"empty"),
       stored_plan_scope:!local&&saved.includes(n+1)}));
  const result={schema:1,state:"available",fixture_only:true,live_enabled:false,inference_verified:false,
       active:false,provider_requests:0,providers:[{provider:"gpt",usage_state:"pending",slots:rows([3],false)},
       {provider:"gemini",usage_state:"unverified",slots:rows([1],true)},{provider:"claude",usage_state:"unverified",slots:rows([2,4],true)}]};
  let sent=[];pairReviewTransport=async d=>{sent.push(d);return result};
  await get("connectionPairInspect").onclick();assert.deepEqual(sent,[{inspect:true}]);
  const groups=get("connectionPairRows").children;assert.equal(groups.length,3);assert.ok(groups.every(g=>g.children.length===7));
  assert.match(groups[0].children[1].textContent,/all five slots: pending/);
  assert.equal(groups[2].children[0].textContent,"Claude");assert.match(groups[2].children[1].textContent,/Developer key presence only.*unverified/);
  assert.match(groups[2].children[3].textContent,/Slot 2.*Protected developer key saved/);
  assert.match(groups[2].children[5].textContent,/Slot 4.*Protected developer key saved/);
  const evidence=()=>get("connectionEvidence").children.map(x=>x.textContent).join(" ");
  get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();assert.match(evidence(),/Stored access expired.*Usage: pending.*Blocked/);
  get("connectionSlot").value="4";get("connectionSlot").onchange();assert.match(evidence(),/No stored record.*Usage: pending.*Blocked/);
  get("connectionProvider").value="claude";get("connectionSlot").value="2";get("connectionProvider").onchange();assert.match(evidence(),/Protected API key present.*not project billing.*Usage: unverified.*Inference disabled/);assert.doesNotMatch(evidence(),/Usage: pending/);

  assert.match(get("connectionPairNotice").textContent,/No active account or model/);
  for(const forged of [{...result,providers:result.providers.slice(0,2)},
       {...result,providers:[...result.providers.slice(0,2),{...result.providers[2],usage_state:"ready"}]},
       {...result,providers:[...result.providers.slice(0,2),{...result.providers[2],slots:[{...result.providers[2].slots[0],identity:"forged"},...result.providers[2].slots.slice(1)]}]},
       {...result,state:"unavailable",providers:result.providers.slice(0,2)}]){
   pairReviewTransport=async()=>forged;await get("connectionPairInspect").onclick();
   assert.equal(get("connectionPairRows").children.length,0);assert.match(get("connectionPairNotice").textContent,/No record is assumed empty or ready/);
  }
  let resolve;pairReviewTransport=()=>new Promise(r=>resolve=r);
  const pending=get("connectionPairInspect").onclick();await settle();assert.ok(resolve);run("setDrawer(null)");resolve(result);await pending;
  assert.equal(get("connectionPairRows").children.length,0);
  run('openSettings("agents")');await settle();nextConnectionStatus=async()=>mode;await get("connectionRefresh").onclick();
  pairReviewTransport=async()=>result;await get("connectionPairInspect").onclick();assert.equal(get("connectionPairRows").children.length,3);
  run("stopped=true;renderConnectionPanel()");assert.equal(get("connectionPairPanel").hidden,true);assert.equal(get("connectionPairRows").children.length,0);run("stopped=false");
  pairReviewTransport=null;run("setDrawer(null)");
 }
 // Actual native-capable account-card UI uses backend consent and polling, never a renderer auth URL.
 {
  run('openSettings("agents")');await settle();get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();
  assert.equal(get("connectionConnect").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,siwc_account_ui:{fixture_only:true}});
  await get("connectionRefresh").onclick();assert.equal(get("connectionConnect").disabled,false);assert.equal(get("connectionConnect").textContent,"Add / Login");
  const t="b".repeat(32),ops=[];let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")state="prepared";if(d.op==="begin")state="preparing";if(d.op==="finish")state="verifying";
   return {schema:1,ok:true,fixture_only:true,state,slot:3,ticket:t,inference_enabled:false,active_model:null}};
  await get("connectionConnect").onclick();assert.deepEqual(ops[0],{op:"prepare",provider:"gpt",slot:3});
  assert.equal(get("siwcAccountContinue").disabled,false);
  await get("siwcAccountContinue").onclick();assert.deepEqual(ops[1],{op:"begin",slot:3,ticket:t,confirmed:true,plan_consent:true});
  state="browser_requested";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/Official browser launch requested/);
  state="callback_ready";await get("siwcAccountCheck").onclick();assert.equal(get("siwcAccountSave").disabled,false);
  await get("siwcAccountSave").onclick();assert.deepEqual(ops.at(-1),{op:"finish",slot:3,ticket:t,confirmed:true});
  state="saved";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/protected account record saved/);
  assert.equal(get("connectionActivate").disabled,true);
  await get("connectionConnect").onclick();get("connectionSlot").value="4";get("connectionSlot").onchange();await settle();
  assert.equal(ops.at(-1).op,"cancel");assert.equal(get("siwcAccountContinue").disabled,true);
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // Standalone GPT cleanup quarantine survives a reopened account drawer.
 {
  run('openSettings("agents")');await settle();
  get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();
  nextConnectionStatus=async()=>({...connectionFixture,siwc_account_ui:{fixture_only:true,cleanup_unconfirmed:true}});
  await get("connectionRefresh").onclick();assert.equal(get("connectionConnect").disabled,true);
  assert.match(get("connectionNotice").textContent,/cleanup unconfirmed/i);
  const ops=[];siwcAccountTransport=async d=>{ops.push(d);throw Error("blocked")};
  await get("connectionConnect").onclick();assert.equal(ops.length,0);
  run("setDrawer(null)");run('openSettings("agents")');await settle();
  nextConnectionStatus=async()=>({...connectionFixture,siwc_account_ui:{fixture_only:true,cleanup_unconfirmed:true}});await get("connectionRefresh").onclick();
  get("connectionProvider").value="gpt";get("connectionSlot").value="4";get("connectionProvider").onchange();
  assert.equal(get("connectionConnect").disabled,true);assert.match(get("connectionNotice").textContent,/cleanup unconfirmed/i);
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // Gemini isolated card: explicit Helium, no key in renderer, no claims of billing or inference.
 {
  run('openSettings("agents")');await settle();get("connectionProvider").value="gemini";get("connectionSlot").value="2";get("connectionProvider").onchange();
  nextConnectionStatus=async()=>({...connectionFixture,gemini_account_ui:{fixture_only:true}});
  await get("connectionRefresh").onclick();
  assert.match(get("connectionIdentity").textContent,/local record not inspected/);
  get("connectionModel").value="gemini-4-carbon";get("connectionModel").onchange();assert.equal(get("connectionConnect").disabled,true);
  get("connectionModel").value="gemini-helium";get("connectionModel").onchange();assert.equal(get("connectionConnect").disabled,false);
  const t="g".repeat(32),ops=[];let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);
   if(d.op==="prepare")state="prepared";if(d.op==="begin")state="preparing";if(d.op==="finish")state="verifying";
   return {schema:1,ok:true,fixture_only:true,state,slot:2,ticket:t,inference_enabled:false,active_model:null,billing_verified:false,model:"gemini-helium"}};
  await get("connectionConnect").onclick();
  assert.deepEqual(ops[0],{op:"prepare",provider:"gemini",slot:2,model:"gemini-helium",purpose:"save"});
  await get("siwcAccountContinue").onclick();assert.deepEqual(ops[1],{op:"begin",slot:2,ticket:t,confirmed:true,plan_consent:true});
  state="browser_requested";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/AI Studio launch requested/);
  assert.equal(get("siwcAccountSave").disabled,false);
  await get("siwcAccountSave").onclick();assert.deepEqual(ops.at(-1),{op:"finish",slot:2,ticket:t,confirmed:true});
  state="saved";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/Billing, eligibility, identity and model access unverified/);
  assert.equal(get("connectionActivate").disabled,true);
  await get("connectionSignout").onclick();assert.deepEqual(ops.at(-1),{op:"prepare",provider:"gemini",slot:2,model:"gemini-helium",purpose:"remove"});
  get("connectionSlot").value="4";get("connectionSlot").onchange();await settle();assert.equal(ops.at(-1).op,"cancel");
  // A real backend reports cleanup uncertainty as terminal, not saved;
  // no automatic retry or activation in the selected slot.
  get("connectionSlot").value="2";get("connectionSlot").onchange();get("connectionModel").value="gemini-helium";get("connectionModel").onchange();
  await get("connectionConnect").onclick();await get("siwcAccountContinue").onclick();state="browser_requested";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();
  state="cleanup_unconfirmed";await get("siwcAccountCheck").onclick();
  assert.match(get("siwcAccountNotice").textContent,/cleanup could not be confirmed/);
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionSignout").disabled,true);
  assert.equal(get("siwcAccountCheck").disabled,true);assert.equal(get("connectionActivate").disabled,true);
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // Isolated Claude developer-key card reuses native-only secret entry.
 {
  run('openSettings("agents")');await settle();get("connectionProvider").value="claude";get("connectionSlot").value="4";get("connectionProvider").onchange();
  nextConnectionStatus=async()=>({...connectionFixture,claude_account_ui:{fixture_only:true}});
  await get("connectionRefresh").onclick();assert.equal(get("connectionConnect").disabled,true);
  get("connectionModel").value="claude-sonnet-5-6";get("connectionModel").onchange();assert.equal(get("connectionConnect").disabled,false);
  const ops=[],ticket="x".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")state="prepared";if(d.op==="begin")state="preparing";if(d.op==="finish")state="verifying";
   return {schema:1,ok:true,fixture_only:true,slot:4,ticket,state,model:"claude-sonnet-5-6",billing_verified:false,identity_verified:false,models_verified:false,inference_enabled:false,active_model:null}};
  await get("connectionConnect").onclick();assert.deepEqual(ops[0],{op:"prepare",provider:"claude",slot:4,model:"claude-sonnet-5-6",purpose:"save"});
  assert.match(get("siwcAccountConsent").textContent,/No purchase/);
  await get("siwcAccountContinue").onclick();assert.deepEqual(ops[1],{op:"begin",slot:4,ticket,confirmed:true,plan_consent:true});
  state="browser_requested";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();
  assert.deepEqual(ops.at(-1),{op:"finish",slot:4,ticket,confirmed:true});
  state="saved";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/identity, billing, entitlement and model access unverified/);
  assert.equal(get("connectionActivate").disabled,true);await get("connectionSignout").onclick();assert.equal(ops.at(-1).purpose,"remove");
  get("connectionSlot").value="1";get("connectionSlot").onchange();await settle();assert.equal(ops.at(-1).op,"cancel");
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // Existing-only Claude card cannot create, replace, remove or activate.
 {
  run('openSettings("agents")');await settle();get("connectionProvider").value="claude";get("connectionSlot").value="2";get("connectionProvider").onchange();
  nextConnectionStatus=async()=>({...connectionFixture,claude_account_ui:{fixture_only:true,inspect_existing:true,existing_only:true}});
  await get("connectionRefresh").onclick();assert.equal(get("connectionInspectExisting").hidden,false);
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionSignout").disabled,true);
  const ops=[],ticket="z".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")state="prepared";if(d.op==="begin")state="preparing";
   return {schema:1,ok:true,fixture_only:true,slot:2,ticket,state,model:"claude-sonnet-5-6",billing_verified:false,identity_verified:false,models_verified:false,inference_enabled:false,active_model:null}};
  await get("connectionInspectExisting").onclick();assert.deepEqual(ops[0],{op:"prepare",provider:"claude",slot:2,model:"claude-sonnet-5-6",purpose:"inspect"});
  assert.match(get("siwcAccountConsent").textContent,/No purchase/);await get("siwcAccountContinue").onclick();
  state="record_saved";await get("siwcAccountCheck").onclick();assert.match(get("siwcAccountNotice").textContent,/Existing protected developer key is present.*unverified/);
  assert.equal(get("connectionActivate").disabled,true);assert.equal(get("siwcAccountSave").disabled,true);assert.equal(get("connectionConnect").disabled,true);
  await get("connectionInspectExisting").onclick();await get("siwcAccountContinue").onclick();state="failed";await get("siwcAccountCheck").onclick();
  assert.match(get("siwcAccountNotice").textContent,/Existing record unavailable or changed/);
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // One actual synthetic review server can expose both providers, each with five slots.
 {
  run('openSettings("agents")');await settle();
  const hubView={...connectionFixture,siwc_account_ui:{fixture_only:true},gemini_account_ui:{fixture_only:true},account_hub:{fixture_only:true,providers:["gpt","gemini"],one_operation:true}};
  // A forged simultaneous/native capability must fail closed.
  nextConnectionStatus=async()=>({...hubView,account_hub:undefined});await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,true);assert.equal(get("connectionConnect").disabled,true);
  nextConnectionStatus=async()=>({...hubView,gemini_account_ui:{fixture_only:false}});await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,true);
  nextConnectionStatus=async()=>hubView;await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,false);
  const slots=(provider)=>get("connectionHubSlots").children[provider==="gpt"?0:1].children[1].children;
  assert.equal(slots("gpt").length,5);assert.equal(slots("gemini").length,5);
  const ops=[],tickets={gpt:"h".repeat(32),gemini:"j".repeat(32)};let state="prepared",selectedSlot=3;
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare"){state="prepared";selectedSlot=d.slot}
   if(d.op==="begin")state="preparing";if(d.op==="finish")state="verifying";
   const extra=d.provider==="gemini"?{billing_verified:false,model:"gemini-helium"}:{};
   return {schema:1,ok:true,fixture_only:true,provider:d.provider,state,slot:selectedSlot,ticket:tickets[d.provider],inference_enabled:false,active_model:null,...extra};};
  slots("gpt")[2].onclick();assert.match(get("connectionConnect").textContent,/\(test\)/);assert.match(get("connectionNotice").textContent,/synthetic review only/);assert.equal(get("connectionProvider").value,"gpt");assert.equal(get("connectionSlot").value,"3");assert.equal(ops.length,0);
  await get("connectionConnect").onclick();assert.deepEqual(ops[0],{op:"prepare",provider:"gpt",slot:3});assert.equal(slots("gemini")[1].disabled,true);assert.match(get("siwcAccountConsent").textContent,/no real provider website/);
  await get("siwcAccountContinue").onclick();assert.deepEqual(ops[1],{op:"begin",provider:"gpt",slot:3,ticket:tickets.gpt,confirmed:true,plan_consent:true});
  state="browser_requested";await get("siwcAccountCheck").onclick();state="callback_ready";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();state="saved";await get("siwcAccountCheck").onclick();
  assert.equal(slots("gpt")[2].children[0].textContent,"Dummy record saved");assert.equal(get("connectionActivate").disabled,true);
  slots("gemini")[1].onclick();assert.equal(get("connectionProvider").value,"gemini");assert.equal(get("connectionSlot").value,"2");assert.equal(get("connectionConnect").disabled,true);
  get("connectionModel").value="gemini-helium";get("connectionModel").onchange();await get("connectionConnect").onclick();
  assert.deepEqual(ops.at(-1),{op:"prepare",provider:"gemini",slot:2,model:"gemini-helium",purpose:"save"});
  await get("siwcAccountContinue").onclick();assert.equal(ops.at(-1).provider,"gemini");state="browser_requested";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();state="committing";await get("siwcAccountCheck").onclick();assert.equal(get("siwcAccountCheck").disabled,false);assert.equal(get("connectionConnect").disabled,true);assert.match(get("siwcAccountNotice").textContent,/closing its dialog/);state="saved";await get("siwcAccountCheck").onclick();assert.equal(slots("gemini")[1].children[0].textContent,"Dummy record saved");assert.equal(slots("gpt")[2].children[0].textContent,"Dummy record saved");
  await get("connectionSignout").onclick();assert.deepEqual(ops.at(-1),{op:"prepare",provider:"gemini",slot:2,model:"gemini-helium",purpose:"remove"});
  await get("siwcAccountContinue").onclick();state="remove_ready";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();state="removed";await get("siwcAccountCheck").onclick();
  assert.equal(slots("gemini")[1].children[0].textContent,"Dummy key removed");assert.equal(slots("gpt")[2].children[0].textContent,"Dummy record saved");assert.equal(get("connectionActivate").disabled,true);
  // Stale prepare reply after manual selection change cancels only that exact old synthetic ticket.
  slots("gpt")[0].onclick();let resolvePrepare;
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")return new Promise(resolve=>resolvePrepare=resolve);return {schema:1,ok:true,fixture_only:true,provider:d.provider,state:"cancelled",slot:null,ticket:null,inference_enabled:false,active_model:null};};
  const pending=get("connectionConnect").onclick();await settle();assert.ok(resolvePrepare);
  get("connectionProvider").value="gemini";get("connectionSlot").value="5";get("connectionProvider").onchange();
  resolvePrepare({schema:1,ok:true,fixture_only:true,provider:"gpt",state:"prepared",slot:1,ticket:tickets.gpt,inference_enabled:false,active_model:null});await pending;await settle();
  assert.deepEqual(ops.at(-1),{op:"cancel",provider:"gpt",slot:1,ticket:tickets.gpt});assert.equal(get("connectionProvider").value,"gemini");assert.equal(get("connectionSlot").value,"5");
  siwcAccountTransport=null;run("setDrawer(null)");assert.equal(get("connectionHubPanel").hidden,true);
 }
 // Cleanup warning is provider-wide, remains visible after selection/reopen.
 {
  run('openSettings("agents")');await settle();
  const hubView={...connectionFixture,siwc_account_ui:{fixture_only:true},gemini_account_ui:{fixture_only:true},account_hub:{fixture_only:true,providers:["gpt","gemini"],one_operation:true}};
  nextConnectionStatus=async()=>hubView;await get("connectionRefresh").onclick();
  get("connectionProvider").value="gpt";get("connectionSlot").value="3";get("connectionProvider").onchange();
  const ops=[];let state="prepared",slot=3;
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare"){state="prepared";slot=d.slot}
   if(d.op==="begin")state="preparing";if(d.op==="finish")state="verifying";
   return {schema:1,ok:true,fixture_only:true,provider:"gpt",state,slot,ticket:"k".repeat(32),inference_enabled:false,active_model:null};};
  await get("connectionConnect").onclick();await get("siwcAccountContinue").onclick();state="browser_requested";await get("siwcAccountCheck").onclick();
  state="callback_ready";await get("siwcAccountCheck").onclick();await get("siwcAccountSave").onclick();state="saved_review_required";await get("siwcAccountCheck").onclick();
  assert.equal(get("connectionConnect").disabled,true);assert.match(get("connectionNotice").textContent,/cleanup unconfirmed/i);
  get("connectionProvider").value="gemini";get("connectionSlot").value="2";get("connectionProvider").onchange();get("connectionModel").value="gemini-helium";get("connectionModel").onchange();
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionSignout").disabled,true);
  const requests=ops.length;await get("connectionConnect").onclick();await get("connectionSignout").onclick();assert.equal(ops.length,requests);
  run("setDrawer(null)");run('openSettings("agents")');await settle();
  nextConnectionStatus=async()=>({...hubView,account_hub:{...hubView.account_hub,cleanup_unconfirmed:true}});await get("connectionRefresh").onclick();
  get("connectionProvider").value="gemini";get("connectionProvider").onchange();get("connectionModel").value="gemini-helium";get("connectionModel").onchange();
  assert.equal(get("connectionConnect").disabled,true);assert.equal(get("connectionSignout").disabled,true);assert.match(get("connectionNotice").textContent,/all isolated account operations/i);
  nextConnectionStatus=async()=>({...hubView,account_hub:{...hubView.account_hub,cleanup_unconfirmed:false}});await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,true);
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // Optional third provider in the same actual Settings contract: read-only Claude dummy records.
 {
  run('openSettings("agents")');await settle();
  const hubView={...connectionFixture,siwc_account_ui:{fixture_only:true},gemini_account_ui:{fixture_only:true},claude_slot_review:{fixture_only:true},account_hub:{fixture_only:true,providers:["gpt","gemini","claude"],one_operation:true}};
  nextConnectionStatus=async()=>({...hubView,claude_slot_review:{fixture_only:false}});await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,true);
  nextConnectionStatus=async()=>({...hubView,claude_slot_review:undefined});await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,true);
  nextConnectionStatus=async()=>hubView;await get("connectionRefresh").onclick();assert.equal(get("connectionHubPanel").hidden,false);
  const slots=()=>get("connectionHubSlots").children[2].children[1].children;
  assert.equal(slots().length,5);assert.equal(get("connectionHubSlots").children.length,3);
  const ops=[],ticket="k".repeat(32);
  const reply=(d,state,extra={})=>({schema:1,ok:true,fixture_only:true,provider:d.provider,state,slot:d.slot,ticket,
      inference_enabled:false,active_model:null,identity_verified:false,billing_verified:false,models_verified:false,
      usage_state:"unverified",read_only:true,...extra});
  siwcAccountTransport=async d=>{ops.push(d);return reply(d,d.op==="prepare"?"prepared":d.slot===2?"record_saved":"no_local_key")};
  slots()[1].onclick();assert.equal(ops.length,0);assert.equal(get("connectionProvider").value,"claude");
  assert.equal(get("connectionSlot").value,"2");assert.match(get("connectionConnect").textContent,/Inspect dummy Claude slot/);
  await get("connectionConnect").onclick();assert.deepEqual(ops.at(-1),{op:"prepare",provider:"claude",slot:2});
  assert.equal(get("siwcAccountSave").disabled,true);assert.equal(get("connectionSignout").disabled,true);assert.equal(slots()[3].disabled,true);
  assert.match(get("siwcAccountConsent").textContent,/Read only/);
  await get("siwcAccountContinue").onclick();
  assert.deepEqual(ops.at(-1),{op:"inspect",provider:"claude",slot:2,ticket,confirmed:true});
  assert.match(get("siwcAccountNotice").textContent,/identity, billing and model access unverified/);
  assert.equal(slots()[1].children[0].textContent,"Dummy key saved · unverified");assert.equal(get("connectionActivate").disabled,true);
  slots()[4].onclick();await get("connectionConnect").onclick();await get("siwcAccountContinue").onclick();
  assert.equal(slots()[4].children[0].textContent,"No dummy key");assert.equal(slots()[1].children[0].textContent,"Dummy key saved · unverified");
  // A forged response cannot turn a dummy inspection into identity/entitlement.
  slots()[2].onclick();siwcAccountTransport=async d=>{ops.push(d);return reply(d,d.op==="prepare"?"prepared":"record_saved",d.op==="inspect"?{identity_verified:true}:{})};
  await get("connectionConnect").onclick();await get("siwcAccountContinue").onclick();
  assert.match(get("siwcAccountNotice").textContent,/refused or cancelled/);assert.equal(slots()[2].children[0].textContent,"Not verified");
  assert.equal(get("connectionActivate").disabled,true);assert.equal(get("connectionSignout").disabled,true);
  // Reject late results after explicit slot switch and never mark connected.
  slots()[0].onclick();let resolvePrepare;
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")return new Promise(resolve=>resolvePrepare=()=>resolve(reply(d,"prepared")));return reply(d,"cancelled")};
  const pending=get("connectionConnect").onclick();await settle();assert.ok(resolvePrepare);
  get("connectionProvider").value="gemini";get("connectionSlot").value="1";get("connectionProvider").onchange();
  resolvePrepare();await pending;await settle();
  assert.deepEqual(ops.at(-1),{op:"cancel",provider:"claude",slot:1,ticket});
  assert.equal(get("connectionProvider").value,"gemini");assert.equal(slots()[0].children[0].textContent,"Not verified");
  siwcAccountTransport=null;run("setDrawer(null)");
 }
 // ACP status card remains disabled by default; only injected synthetic connection is exercised.
 {
  run('openSettings("agents")');await settle();assert.equal(get("acpPrepare").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,acp_discovery:{fixture_only:true,live_enabled:false,profile:1}});
  await get("connectionRefresh").onclick();assert.equal(get("acpPrepare").disabled,false);
  const ops=[],ticket="a".repeat(32);let state="prepared",current=null;
  acpTransport=async d=>{ops.push(d);if(d.op==="begin"||d.op==="authenticate"||d.op==="select")state="working";
   return {schema:1,ok:true,state,ticket,fixture_only:true,profile:1,independent_profiles_verified:false,live_enabled:false,inference_enabled:false,
    models:["catalog_ready","model_selected"].includes(state)?["synthetic-one","synthetic-two"]:[],current:["catalog_ready","model_selected"].includes(state)?current:null}};
  await get("acpPrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",profile:1});
  await get("acpBegin").onclick();assert.deepEqual(ops[1],{op:"begin",ticket,confirmed:true});
  state="auth_required";await get("acpCheck").onclick();assert.equal(get("acpAuthenticate").disabled,false);
  await get("acpAuthenticate").onclick();assert.deepEqual(ops.at(-1),{op:"authenticate",ticket,confirmed:true});
  state="catalog_ready";current="synthetic-one";await get("acpCheck").onclick();assert.match(get("acpNotice").textContent,/No real account or inference/);
  get("acpModel").value="synthetic-two";await get("acpSelect").onclick();assert.deepEqual(ops.at(-1),{op:"select",ticket,confirmed:true,model:"synthetic-two"});
  state="model_selected";current="synthetic-two";await get("acpCheck").onclick();assert.match(get("acpNotice").textContent,/No live model or inference/);
  run("setDrawer(null)");await settle();assert.deepEqual(ops.at(-1),{op:"cancel",ticket});acpTransport=null;
 }
 // OpenRouter account card: explicit :free candidate and no actual provider result.
 {
  run('openSettings("agents")');await settle();assert.equal(get("routerPrepare").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,openrouter_account_ui:{fixture_only:true}});
  await get("connectionRefresh").onclick();
  get("routerModel").value="dummy/model";get("routerModel").oninput();assert.equal(get("routerPrepare").disabled,true);
  get("routerModel").value="dummy/model:free";get("routerModel").oninput();assert.equal(get("routerPrepare").disabled,false);
  const ops=[],ticket="r".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="begin")state="preparing";if(d.op==="finish")state="exchanging";
   return {schema:1,ok:true,state,ticket,fixture_only:true,profile:1,model:"dummy/model:free",billing_verified:false,inference_enabled:false}};
  await get("routerPrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",profile:1,model:"dummy/model:free"});
  await get("routerBegin").onclick();assert.deepEqual(ops[1],{op:"begin",ticket,confirmed:true});
  state="browser_requested";await get("routerCheck").onclick();assert.match(get("routerNotice").textContent,/Official browser launch requested/);
  state="callback_ready";await get("routerCheck").onclick();assert.equal(get("routerFinish").disabled,false);
  await get("routerFinish").onclick();assert.deepEqual(ops.at(-1),{op:"finish",ticket,confirmed:true});
  state="saved";await get("routerCheck").onclick();assert.match(get("routerNotice").textContent,/billing unverified; no inference/);
  run("setDrawer(null)");await settle();assert.deepEqual(ops.at(-1),{op:"cancel",ticket});siwcAccountTransport=null;
 }
 // Groq account card: exact model, native-only key, local inspection and removal.
 {
  run('openSettings("agents")');await settle();assert.equal(get("groqPrepare").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,groq_account_ui:{fixture_only:true}});await get("connectionRefresh").onclick();
  get("groqModel").value="";get("groqModel").onchange();assert.equal(get("groqPrepare").disabled,true);
  get("groqModel").value="openai/gpt-oss-120b";get("groqModel").onchange();assert.equal(get("groqPrepare").disabled,false);
  const ops=[],ticket="q".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="prepare")state="prepared";if(d.op==="begin")state="preparing";if(d.op==="finish")state="native_dialog";
   return {schema:1,ok:true,state,ticket,fixture_only:true,profile:1,model:"openai/gpt-oss-120b",billing_verified:false,inference_enabled:false}};
  await get("groqPrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",profile:1,model:"openai/gpt-oss-120b",purpose:"save"});
  await get("groqBegin").onclick();state="browser_requested";await get("groqCheck").onclick();assert.match(get("groqNotice").textContent,/Official Groq key page launch requested/);
  await get("groqFinish").onclick();assert.deepEqual(ops.at(-1),{op:"finish",ticket,confirmed:true});
  state="saved";await get("groqCheck").onclick();assert.match(get("groqNotice").textContent,/unverified; no inference/);
  get("groqCancel").onclick();await settle();await get("groqInspect").onclick();assert.equal(ops.at(-1).purpose,"inspect");
  get("groqCancel").onclick();await settle();await get("groqRemove").onclick();assert.equal(ops.at(-1).purpose,"remove");
  run("setDrawer(null)");await settle();assert.deepEqual(ops.at(-1),{op:"cancel",ticket});siwcAccountTransport=null;
 }
 // Claude Code account status is a synthetic command result, never connected.
 {
  run('openSettings("agents")');await settle();assert.equal(get("claudeCodePrepare").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,claude_code_review:{fixture_only:true}});await get("connectionRefresh").onclick();
  get("claudeCodeSlot").value="4";assert.equal(get("claudeCodePrepare").disabled,false);
  const ops=[],ticket="c".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="login"||d.op==="inspect")state="working";
   return {schema:1,ok:true,state,ticket,fixture_only:true,slot:4,connected:false,identity_verified:false,inference_enabled:false}};
  await get("claudeCodePrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",slot:4});
  await get("claudeCodeLogin").onclick();assert.deepEqual(ops.at(-1),{op:"login",slot:4,ticket,confirmed:true,terms_reviewed:true});
  state="login_command_returned";await get("claudeCodeCheck").onclick();assert.match(get("claudeCodeNotice").textContent,/not proof of account/);
  await get("claudeCodeInspect").onclick();assert.deepEqual(ops.at(-1),{op:"inspect",slot:4,ticket,confirmed:true,terms_reviewed:true});
  state="duplicate_or_ambiguous";await get("claudeCodeCheck").onclick();assert.match(get("claudeCodeNotice").textContent,/not verified or connected/);
  run("setDrawer(null)");await settle();assert.deepEqual(ops.at(-1),{op:"cancel",ticket,slot:4});siwcAccountTransport=null;
 }
 // Copilot existing-account review is synthetic, never connected or entitled.
 {
  run('openSettings("agents")');await settle();assert.equal(get("copilotPrepare").disabled,true);
  nextConnectionStatus=async()=>({...connectionFixture,copilot_account_review:{fixture_only:true}});await get("connectionRefresh").onclick();
  assert.equal(get("copilotPrepare").disabled,false);get("copilotProfile").value="2";
  const ops=[],ticket="p".repeat(32);let state="prepared";
  siwcAccountTransport=async d=>{ops.push(d);if(d.op==="login"||d.op==="inspect")state="working";
   return {schema:1,ok:true,state,ticket,fixture_only:true,profile:2,connected:false,identity_verified:false,entitlement_verified:false,billing_verified:false,inference_enabled:false}};
  await get("copilotPrepare").onclick();assert.deepEqual(ops[0],{op:"prepare",profile:2});
  await get("copilotLogin").onclick();assert.deepEqual(ops.at(-1),{op:"login",ticket,profile:2,confirmed:true,plan_reviewed:true});
  state="login_command_returned";await get("copilotCheck").onclick();assert.match(get("copilotNotice").textContent,/not proof of connection/);
  await get("copilotInspect").onclick();assert.deepEqual(ops.at(-1),{op:"inspect",ticket,profile:2,confirmed:true,plan_reviewed:true});
  state="reported";await get("copilotCheck").onclick();assert.match(get("copilotNotice").textContent,/plan, credits, policy and model access unverified; not connected/);
  assert.match(get("copilotNotice").textContent,/not a selected account-ID match/);
  for(const [terminal,label] of [["selected_reported","matches separately reported session account"],["saved_not_selected","No default or fallback selected"],["saved_unavailable","unavailable or not eligible"]]){
   get("copilotCancel").onclick();await settle();state="prepared";await get("copilotPrepare").onclick();await get("copilotInspect").onclick();state=terminal;
   await get("copilotCheck").onclick();assert.match(get("copilotNotice").textContent,new RegExp(label));assert.equal(get("connectionActivate").disabled,true);
  }
  run("setDrawer(null)");await settle();assert.deepEqual(ops.at(-1),{op:"cancel",ticket,profile:2});siwcAccountTransport=null;
 }
 // Global Stop surfaces the confirmed local operation without copying any credential or authority.
 {
  const receipt={provider:"claude",slot:2,purpose:"save",outcome:"saved_commit_confirmed",inference_enabled:false};
  const valid=run("accountCancelReceiptText("+JSON.stringify(receipt)+")");assert.match(valid,/Claude slot 2.*did not undo it/);
  assert.equal(run("accountCancelReceiptText("+JSON.stringify({...receipt,key:"dummy"})+")"),"");
  assert.equal(run("accountCancelReceiptText("+JSON.stringify({...receipt,inference_enabled:true})+")"),"");
  assert.equal(run("accountCancelReceiptText("+JSON.stringify({...receipt,purpose:"remove"})+")"),"");
  const oldFetch=ctx.fetch;ctx.fetch=async(path,opt)=>{if(path==="/api/stop"){await oldFetch(path,opt);return {ok:true,json:async()=>({ok:true,stopped:true,local_record_receipt:receipt})}}return oldFetch(path,opt)};
  await get("stopAll").onclick();assert.match(get("messages").children.at(-1).textContent,/Claude slot 2.*did not undo it/);ctx.fetch=oldFetch;
  await get("resume").onclick();
 }
 // Fixed typed native action request does not route to a model; explicit launch and redacted native report.
 {
  status={...status,projects:["demo"],stopped:false};await run("refresh()");
  get("project").value="demo";get("project").onchange();get("mode").value="gateway";get("remoteConsent").checked=true;
  const task="a".repeat(32),challenge="b".repeat(32),receipt={schema:"hover.calculator-action.v1",action:"calculator.press7",state:"observed",dispatch_started:true,before_sequence:1,after_sequence:2,observed_display:"7",evidence_source:"native-selected-window-local-report",server_verified:false};
  nativeCalcTransport=async(path,body)=>{
   if(path==="/api/native-calculator-preview"){assert.deepEqual(body,{project:"demo",action:"calculator.press7"});return {ok:true,text:"Ready fixture",server_verified:false,task,challenge,launch_enabled:true}}
   if(path==="/api/native-calculator-launch"){assert.deepEqual(body,{task,challenge,confirm:true});return {ok:true,text:"Own companion requested",server_verified:false}}
   if(path==="/api/native-calculator-status")return {ok:true,state:"reported",server_verified:false,receipt,claimed:true};
   if(path==="/api/native-calculator-cancel")return {ok:true,server_verified:false};
  };
  const count=requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length;
  await run('send("/calculator7")');const card=get("messages").children.at(-1);
  assert.equal(get("remoteConsent").checked,false);assert.equal(requests.filter(r=>r.path==="/api/native-calculator-launch").length,0);
  await card.children[3].onclick();assert.equal(requests.filter(r=>r.path==="/api/native-calculator-launch").length,1);
  await run("pollCalculatorChat()");assert.match(card.children[2].textContent,/Server did not independently verify/);
  assert.equal(requests.filter(r=>r.path==="/api/chat"||r.path==="/api/chat-stream").length,count);
  await run('send("/calculator7")');const stale=get("messages").children.at(-1);
  await stale.children[3].onclick();let resolve;
  nativeCalcTransport=(path)=>path.endsWith("-status")?new Promise(r=>resolve=r):Promise.resolve({ok:true,server_verified:false});
  const pending=run("pollCalculatorChat()");await settle();run("cancelCalculatorChat()");resolve({ok:true,state:"reported",server_verified:false,receipt,claimed:true});await pending;
  assert.match(stale.children[2].textContent,/cancelled/);assert.equal(run("calculatorChatTask"),null);
  nativeCalcTransport=null;
 }
 // Missing endpoint identity cannot become automatic conversation context.
 {
  get("newChat").onclick();status.models={...status.models,local_available:true,local_model:"sample:1b",local_destination:"http://127.0.0.1:11435",gateway_ready:true,gateway_configured:true};await run("refresh()");
  get("mode").value="local";get("mode").onchange();
  chatReplies.push(async()=>({ok:true,text:"Answer with no identity",route:"local Ollama (operator-confirmed offline)",model:"sample:1b",model_identity:"not_reported",latency_ms:1}));
  await run('send("Synthetic identity test")');
  const missing=get("messages").children.at(-1);
  assert.ok(missing.children.some(c=>c.textContent.includes("model tag not reported")));
  assert.equal(run("chatHistory.length"),0);
  const id=run("activeChatId");run("openSessionChat("+id+")");
  assert.ok(get("messages").children.at(-1).children.some(c=>c.textContent.includes("model tag not reported")));
  chatReplies.push(async opt=>{assert.deepEqual(JSON.parse(opt.body).history,[]);return {ok:true,text:"Answer with matched tag",route:"local Ollama (operator-confirmed offline)",model:"sample:1b",model_identity:"response_tag_matched",latency_ms:1}});
  await run('send("Another synthetic question")');
  assert.equal(run("chatHistory.length"),2);assert.ok(get("messages").children.at(-1).children.some(c=>c.textContent.includes("weights unverified")));
  get("mode").value="gateway";get("mode").onchange();get("remoteConsent").checked=true;
  chatReplies.push(async opt=>{const body=JSON.parse(opt.body);assert.equal(body.history,undefined);return {ok:true,text:"Gateway answer",route:"opt-in free gateway (may use cloud)",model:"maus-free",model_identity:"gateway_alias_only",latency_ms:1}});
  await run('send("Synthetic gateway request")');
  assert.ok(get("messages").children.at(-1).children.some(c=>c.textContent.includes("actual provider/model unverified")));
 }
 console.log(JSON.stringify({crossref_public_doi_draft_only_no_overwrite_or_auto_send:"pass",haar_transient_catalog_command_visible:"pass",sampled_dc_energy_catalog_visible:"pass",threephase_power_catalog_command_visible:"pass",voltage_sequence_catalog_command_visible:"pass",model_identity_missing_excluded_from_automatic_context:"pass",model_identity_matched_tag_not_weight_proof:"pass",model_identity_gateway_alias_not_actual_model:"pass",preview_voltage_events_pinned_draft_only:"pass",preview_apf_public_source_pinned_draft_only:"pass",preview_waveform_exact_pinned_source_draft_only:"pass",preview_waveform_harmonic_50_60_fixed_sources_draft_only:"pass",waveform_power_explicit_offline_preset_and_scope:"pass",waveform_harmonics_explicit_offline_preset_and_scope:"pass",account_stop_receipt_honest_committed_local_save:"pass",ocr_harmonic_server_receipt_required_for_draft:"pass",copilot_bound_inventory_distinct_synthetic_states:"pass",account_committing_poll_until_cleanup:"pass",account_cleanup_unconfirmed_no_activation_or_retry:"pass",ocr_harmonic_verified_offline_draft_no_auto_send:"pass",ocr_harmonic_explicit_review_no_request_stop_detach:"pass",ocr_table_explicit_private_row_review_redaction_and_stale_refusal:"pass",ocr_strict_numbered_engineering_table_local_consented_card_no_requests:"pass",ocr_fresh_presentation_timeout_and_close_cancel_before_post:"pass",explicit_windows_ocr_enable_without_capture:"pass",explicit_local_ocr_consent_plain_text_and_stale_discard:"pass",ocr_reading_explanation_explicit_native_ocr_result_no_model_history:"pass",ocr_reading_explanation_strict_labels_ambiguous_and_instructions_refused:"pass",ocr_reading_explanation_stop_detach_and_repeated_click_no_request:"pass",ocr_question_explicit_review_local_destination_redaction_no_history:"pass",ocr_question_unavailable_remote_stale_denial_and_repeat:"pass",ocr_question_cancel_discards_late_answer_and_generic_route_refusal:"pass",ocr_region_floating_entry_no_capture_or_request:"pass",ocr_region_exact_keyboard_preview_crop_and_separate_read:"pass",ocr_region_exact_invalid_stale_stop_and_detach_refused:"pass",ocr_region_inward_original_pixel_crop_and_visible_letterbox:"pass",ocr_region_explicit_consent_no_full_frame_and_historical_question:"pass",ocr_region_stale_geometry_pixels_and_cancel_discard:"pass",ocr_layout_user_line_select_and_exact_crop_mapping:"pass",ocr_layout_wrong_digest_bounds_stale_clear_stop:"pass",ocr_layout_no_automatic_model_or_history_and_full_scale_mapping:"pass",calculator_bridge_explicit_chat_and_no_model:"pass",calculator_bridge_native_report_and_stale_discard:"pass",siwc_account_card_explicit_browser_callback_save_cancel:"pass",siwc_standalone_cleanup_quarantine_after_reopen:"pass",gemini_account_card_native_key_local_save_no_billing_or_inference:"pass",claude_account_card_existing_developer_key_native_only:"pass",claude_existing_only_status_no_activation_or_mutation:"pass",account_hub_cleanup_warning_cross_provider_reopen:"pass",account_hub_two_providers_five_manual_slots:"pass",account_hub_optional_claude_read_only_five_slots:"pass",account_hub_claude_forged_identity_and_stale_result_refused:"pass",account_hub_provider_bound_ticket_and_historical_receipts:"pass",account_hub_forged_readiness_and_stale_prepare_cancel:"pass",acp_synthetic_discovery_consent_model_selection_and_close:"pass",openrouter_pkce_account_card_free_candidate_no_dispatch:"pass",groq_native_key_card_explicit_model_inspect_remove:"pass",claude_code_synthetic_slot_status_no_connected_claim:"pass",copilot_synthetic_account_status_no_entitlement:"pass",copilot_exact_three_preference_slots_and_scoped_review:"pass",siwc_protected_selected_status_stale_and_no_live_route:"pass",account_pair_explicit_read_only_provider_hold_all_slots:"pass",account_pair_malformed_and_late_stop_result_refused:"pass",account_triple_explicit_read_only_all_five_slots:"pass",account_triple_partial_forged_stale_and_stop_refused:"pass",siwc_fixture_selected_consent_and_cancel:"pass",real_provider_readiness_empty_slots_and_gates:"pass",provider_setup_exact_slot_identity_entitlement_and_official_docs:"pass",selected_record_evidence_identity_only_expiry_hold_and_synthetic_ready:"pass",real_provider_manual_preference_no_connect:"pass",real_provider_stale_forged_response_refusal:"pass",provider_hold_exact_slot_no_prior_route_draft_or_remote_send:"pass",chooser_explicit_readiness_snapshot_preference_not_authentication_stale_refusal:"pass",chooser_local_friendly_label_exact_slot_no_route_change:"pass",settings_local_names_exact_numbered_preference_and_stale_refusal:"pass",provider_hold_readiness_recovery_historical_usage_and_no_rotation:"pass",provider_hold_candidate_only_explicit_release_and_other_provider:"pass",mock_selector_actual_ui_synthetic_only:"pass",mock_selector_route_and_model_search:"pass",mock_selector_explicit_connect_and_clear:"pass",mock_context_redaction_exact_excerpt_no_hidden_copy:"pass",mock_context_text_only_redacted_receipt:"pass",selected_excerpt_explicit_fingerprint_local_only:"pass",selected_excerpt_draft_stale_and_history_isolation:"pass",portable_unified_diff_explicit_copy_exact_final_lf:"pass",native_composer_self_report_not_independent_verification:"pass",native_composer_invalid_readiness_and_timeout:"pass",native_composer_stop_discards_late_report:"pass",native_composer_profile_discovery_no_autolaunch:"pass",native_composer_fresh_single_confirmation:"pass",native_composer_owned_close_and_unverified_window:"pass",native_composer_malformed_disconnected_stale_refusal:"pass",task_status_and_unverified_launch:"pass",task_metadata_pair_and_text_refusal:"pass",reference_app_directory_and_availability:"pass",preview_quickstart_local_draft_no_request_no_overwrite:"pass",github_account_explicit_consent_and_no_chat:"pass",github_account_close_discards_late_result:"pass",reference_agent_more_and_login_status:"pass",reference_profile_menu:"pass",reference_pin_unpin:"pass",plugin_catalog_actual_fixture_and_planned_no_action:"pass",plugin_code_map_command_visible:"pass",plugin_code_preview_commands_visible:"pass",code_preview_editable_preset_no_autosend:"pass",code_preview_always_local_no_approval_or_context:"pass",code_review_explicit_same_model_no_history_one_use:"pass",cpp_snapshot_explicit_editable_preset:"pass",plugin_filter_permission_display:"pass",plugin_broadened_roadmap_no_fake_install:"pass",plugin_xlsx_preview_catalog_and_editable_tool:"pass",plugin_public_github_explicit_preset:"pass",plugin_docx_preview_explicit_preset:"pass",plugin_pptx_preview_explicit_preset:"pass",plugin_pdf_platform_and_catalog:"pass",plugin_power3_explicit_editable_preset:"pass",plugin_revision_confirmed_toggle:"pass",plugin_stale_or_rejected_settings:"pass",plugin_pending_proposal_revocation:"pass",plugin_malformed_metadata_fail_closed:"pass",plugin_stop_refuses_old_click:"pass",agent_roster_and_unconnected_slots:"pass",agent_antigravity_copilot_manual_slots_only:"pass",agent_acp_offline_fixture_label:"pass",agent_ranking_and_profile_save:"pass",agent_rejected_save_no_change:"pass",agent_own_ai_prevents_remote:"pass",agent_specialist_explicit_template:"pass",agent_gateway_per_message_consent:"pass",agent_status_revocation_no_fallback:"pass",handoff_explicit_editable_excerpt:"pass",handoff_no_autosend_or_hidden_history:"pass",handoff_consent_reset_after_edit:"pass",handoff_gateway_to_local_context_omitted:"pass",same_local_model_context_scope_and_visible_omission:"pass",handoff_command_and_length_refusal:"pass",handoff_session_and_mode_isolation:"pass",agent_malformed_and_no_storage:"pass",gateway_status_not_live_proof:"pass",model_readiness_and_exact_selected_name:"pass",isolated_local_destination_display:"pass",gateway_explicit_catalog_check:"pass",voice_resampling_rates_duration_and_tone:"pass",voice_resampling_alias_rejection:"pass",voice_resampling_chunk_boundary:"pass",voice_resampling_16k_unmodified_and_invalid:"pass",voice_native_rate_fallback_wav:"pass",voice_silence_no_transcription:"pass",voice_revocation_discards_audio:"pass",concurrent_synthetic_screen_mic:"pass",voice_tts_interrupt:"pass",voice_reply_speech_queued_started_stop_and_stale_callbacks:"pass",voice_transcript_interrupt_exact_pending_reply_manual_draft_and_stale_refusal:"pass",voice_no_output_while_mic:"pass",independent_mic_mute:"pass",independent_screen_stop:"pass",voice_preserves_typed_draft:"pass",voice_append_no_autosend:"pass",voice_app_transcript_correction_and_explicit_review:"pass",voice_stop_clears_transcript:"pass",voice_scoped_cancel_id_and_late_result_isolation:"pass",verification_pass_card:"pass",verification_failed_and_incomplete:"pass",verification_raw_evidence_literal:"pass",verification_model_claim_not_card:"pass",verification_bad_metadata_rejected:"pass",verification_final_stream_and_session_replay:"pass",verification_failed_results_retained:"pass",verification_csv_editable_preset:"pass",verification_json_editable_preset:"pass",verification_json_card:"pass",note_endpoint_exact_hash:"pass",note_malformed_uncertain:"pass",note_conflict_network_and_denial:"pass",note_replay_no_request_or_approval_secret:"pass",note_model_claim_not_card:"pass",note_late_stop_result_ignored:"pass",capture_explicit_surface_and_picker_hints:"pass",capture_type_change_clears_annotation:"pass",capture_unknown_preview_only:"pass",capture_monitor_warning_and_mute:"pass",capture_stale_vision_ignored:"pass",capture_extra_tracks_refused:"pass",capture_track_end_and_disable:"pass",chat_copy_final_exact_source:"pass",chat_copy_incomplete_explicit_warning:"pass",chat_edit_draft_no_overwrite_or_send:"pass",chat_message_actions_stale_stop_busy_refusal:"pass",markup_headings_inline_lists:"pass",markup_code_literal_whitespace:"pass",markup_explicit_copy_and_failure:"pass",markup_raw_html_literal:"pass",markup_unclosed_and_limits_fallback:"pass",markup_user_error_plain:"pass",markup_citations_and_raw_history:"pass",markup_replay_no_request:"pass",session_new_chat_restore:"pass",session_local_context_isolation:"pass",session_capture_and_proposal_revoked:"pass",session_project_scope:"pass",session_forget_and_clear:"pass",session_removed_project_purge:"pass",session_memory_bounds_no_persistence:"pass",stream_progressive_before_final:"pass",stream_split_utf8:"pass",stream_final_metadata_and_history:"pass",stream_partial_failure_isolated:"pass",stream_failed_prefix_literal_not_history:"pass",stream_incomplete_markdown_and_raw_tail:"pass",stream_incomplete_context_isolation:"pass",stream_incomplete_shorter_explicit_draft_and_replay:"pass",stream_incomplete_reason_validation:"pass",local_continuation_explicit_once_and_history_isolation:"pass",local_continuation_context_and_part_only_label:"pass",gateway_incomplete_explicit_consent:"pass",auto_gateway_final_only_partial_retained_and_no_context:"pass",auto_gateway_final_only_scope_and_delta_mismatch_refused:"pass",markup_limited_math_literal_fallback:"pass",stream_invalid_events_rejected:"pass",stream_cancel_mid_reply:"pass",stream_explicit_keep_received_partial_no_history_late_or_continue:"pass",stream_offline_and_gateway_paths:"pass",chat_real_wait_status:"pass",chat_cancel_immediate:"pass",chat_stale_result_and_proposal:"pass",chat_global_stop_resume_late:"pass",seyvi_interrupt_media_reply_consent:"pass",approval_detached_card_and_interrupt_refusal:"pass",chat_late_error_isolated:"pass",chat_project_switch_late:"pass",paired_csv_card:"pass",paired_csv_editable_preset:"pass",paired_csv_explicit_send:"pass",rc_simulation_editable_tool:"pass",annotation_style_svg_visibility:"pass",annotation_style_circle:"pass",annotation_style_underline:"pass",annotation_style_pointer:"pass",annotation_style_callout_literal:"pass",annotation_callout_bounds:"pass",annotation_callout_text_fit:"pass",annotation_style_change_cancels_pending:"pass",annotation_geometry_validation:"pass",annotation_pointer_edge_orientation:"pass",annotation_validation:"pass",annotation_geometry:"pass",annotation_no_stream:"pass",annotation_stable_prediction:"pass",annotation_local_only:"pass",annotation_stale_live_frame:"pass",annotation_stale_response:"pass",annotation_resize:"pass",annotation_expiry:"pass",annotation_clear:"pass",annotation_stop_pending:"pass",annotation_invalid_model:"pass",annotation_clear_pending:"pass",synthetic_worklet_pcm_and_escape_stop:"pass",active_close_preserves_stop:"pass",rms_voice_waveform_and_reset:"pass",seyvi_stop_pending_mic:"pass",unified_chat_tools:"pass",new_chat_revokes_capture:"pass",project_switch_cancels_picker:"pass",server_project_change_revokes_capture:"pass",composer_tools:"pass",gateway_consent_visibility:"pass",profile_settings:"pass",wav_encoder:"pass",late_microphone_picker_cancel:"pass",sidebar:"pass",live_launch_no_capture:"pass",late_picker_cancel:"pass",collapsed_stop:"pass",seyvi_explicit_screen_controls:"pass",identical_frame_skipped:"pass",observation_single_inflight:"pass",observation_historical_label:"pass",capture_portrait_and_landscape_bounds:"pass",capture_unready_and_wrong_source_refused:"pass",capture_encoding_size_and_cleanup:"pass",capture_dimensions_in_digest:"pass",observation_historical_label_survives_refresh:"pass",manual_screen_stable_historical_and_resize:"pass",observation_model_unavailable_revokes:"pass",observation_latest_followup:"pass",observation_transport_pause:"pass",observation_bounded_self_schedule:"pass",observation_duplicate_idle_backoff_and_change_reset:"pass",observation_stale_timer_generation_isolation:"pass",observation_cancelled_timer:"pass",observation_numeric_counters:"pass",observation_separate_capture_roundtrip_recheck:"pass",observation_bounded_numeric_history:"pass",observation_pause_drain_timing:"pass",observation_reset_late_callback_isolation:"pass",observation_user_question_priority:"pass",observation_fresh_frame_after_drain:"pass",observation_cancel_queued_chat:"pass",observation_explicit_chat_once:"pass",observation_stop_queued_show:"pass",voice_browser_partial_ambiguous_bounded:"pass",voice_browser_mixed_final_once:"pass",voice_language_cancel:"pass",voice_typed_send_interrupt:"pass",voice_browser_timeout:"pass",late_voice_check_cancel:"pass",stop_resume:"pass"},null,2));
})().catch(e=>{console.error(e);process.exitCode=1});
