"use strict";
const $=id=>document.getElementById(id), token=document.querySelector('meta[name="localfirst-token"]').content;
let latestReply="", pending=null, chatHistory=[], currentProject="", busy=false, stopped=false, models={}, stream=null, observationTimer=null, observationBusy=false, activeRequest=null, speech=null, tts=[], visionGeneration=0, syntheticTimer=null;
function el(tag,text,className){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node}
async function api(path,body,signal){
 const opt={headers:{"X-LocalFirst-Token":token},cache:"no-store",signal};
 if(body!==undefined){opt.method="POST";opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(body)}
 const r=await fetch(path,opt);let result=await r.json();if(!r.ok)throw Error(result.text||"Local request failed");return result
}
function showResult(result,kind="assistant"){
 const box=el("div",result.text||"", "message "+kind+(result.ok===false?" error":""));
 if(result.route){const m=el("div",result.route+" · "+result.latency_ms+" ms"+(result.model?" · "+result.model:""),"meta");box.append(m);$("routeInfo").textContent=result.route}
 for(const c of result.citations||[]){const block=el("section",undefined,"citation");block.append(el("b",(c.path||c.title||"Source")+" · "+(c.lines||"")));if(c.text)block.append(el("pre",c.text));box.append(block)}
 for(const l of result.links||[]){try{const url=new URL(l.url);if(url.protocol!=="https:")continue; const a=el("a",l.label,"source-link");a.href=url.href;a.target="_blank";a.rel="noopener noreferrer";box.append(a)}catch{}}
 $("messages").append(box);$("messages").scrollTop=$("messages").scrollHeight;
 if(kind==="assistant"&&result.ok!==false){latestReply=result.text||"";if($("autoSpeak")?.checked&&result.route&&!result.proposal)speakLatest()}
}
function updateAudit(rows){$("audit").replaceChildren();for(const r of [...(rows||[])].reverse())$("audit").append(el("div",(r.ok?"✓ ":"× ")+r.route+" · "+r.latency_ms+" ms","audit-row"));if(!rows||!rows.length)$("audit").textContent="No requests yet."}
async function refresh(){
 try{const s=await api("/api/status");models=s.models||{};stopped=s.stopped;
   const sel=$("project"),old=sel.value;sel.replaceChildren();for(const p of s.projects||[]){const o=el("option",p);o.value=p;sel.append(o)}if([...sel.options].some(o=>o.value===old))sel.value=old;
   if(currentProject&&currentProject!==sel.value){chatHistory=[];clearProposal()}currentProject=sel.value;
   $("status").textContent=stopped?"Stopped":models.local_available?"Local model ready":models.gateway_configured?"Free gateway ready":"Offline tools ready";
   $("observe").disabled=!stream||!models.vision_available||stopped;$("askScreen").disabled=!stream||!models.vision_available||stopped;
   $("visionStatus").textContent=models.vision_available?"Local vision model available. Turn on periodic analysis to interpret the live video.":"Live video preview is separate from AI analysis. Install and configure a local vision model to analyze it.";
   $("resume").hidden=!stopped;$("send").disabled=stopped||busy;$("project").disabled=busy;updateAudit(s.audit);
 }catch(e){$("status").textContent="Server disconnected"}
}
function clearProposal(){pending=null;$("pending").hidden=true;$("pending").replaceChildren()}
function showProposal(p){pending=p;const box=$("pending");box.hidden=false;box.replaceChildren(el("strong","Review exact action"),el("p",JSON.stringify(p.payload,null,2)));const buttons=el("div",undefined,"buttons");for(const [label,yes] of [["Approve once",true],["Deny",false]]){const b=el("button",label,yes?"primary":"");b.onclick=()=>handleApproval(yes);buttons.append(b)}box.append(buttons)}
async function handleApproval(yes){
 if(!pending)return;const p=pending;clearProposal();
 try{const r=await api("/api/approval",{project:currentProject,id:p.id,digest:p.digest,approve:yes});showResult(r);await refresh()}catch(e){showResult({ok:false,text:e.message})}
}
async function send(text){
 if(stopped||busy||!text.trim())return;
 if(/^\/screen(?:\s|$)/i.test(text.trim())){await askScreen(text.trim().replace(/^\/screen\s*/i,""));return}
 const mode=$("mode").value,allow=$("remoteConsent").checked;
 if(mode==="gateway"&&!allow){showResult({ok:false,text:"Confirm this message may be sent through the free gateway."});return}
 busy=true;$("send").disabled=true;clearProposal();showResult({text}, "user");$("prompt").value="";$("remoteConsent").checked=false;
 const thinking=el("div","Working…","message assistant");$("messages").append(thinking);$("messages").scrollTop=$("messages").scrollHeight;
 activeRequest=new AbortController();
 try{
  const data={project:currentProject,prompt:text,mode,allow_remote:(mode==="gateway"||mode==="auto")&&allow};
  if(mode==="local"||mode==="auto")data.history=chatHistory.slice(-8);
  const r=await api("/api/chat",data,activeRequest.signal);
  thinking.remove();showResult(r);
  if(r.ok&&r.route?.startsWith("local Ollama")&&!text.startsWith("/")){chatHistory.push({role:"user",content:text},{role:"assistant",content:r.text});chatHistory=chatHistory.slice(-8)}
  if(r.proposal)showProposal(r.proposal);
 }catch(e){thinking.remove();if(e.name!=="AbortError")showResult({ok:false,text:e.message})}
 finally{busy=false;activeRequest=null;await refresh()}
}
$("composer").addEventListener("submit",e=>{e.preventDefault();send($("prompt").value)});
document.querySelectorAll("[data-prompt]").forEach(b=>b.onclick=()=>{$("prompt").value=b.dataset.prompt;$("prompt").focus()});
$("prompt").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();send($("prompt").value)}});
$("mode").onchange=()=>{$("cloudWarning").hidden=!["gateway","auto"].includes($("mode").value);$("remoteConsent").checked=false}
$("project").onchange=()=>{if(activeRequest)activeRequest.abort();currentProject=$("project").value;chatHistory=[];clearProposal();$("messages").replaceChildren(el("article","Project changed. Previous chat context cleared.","message assistant"))}
$("refresh").onclick=refresh;
function stopScreen(){visionGeneration++;$("askScreen").disabled=true;if(syntheticTimer)clearInterval(syntheticTimer);syntheticTimer=null;$("demoStream").disabled=false;if(observationTimer)clearInterval(observationTimer);observationTimer=null;$("observe").checked=false;$("observe").disabled=true;if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$("preview").srcObject=null;$("preview").style.display="none";$("screenEmpty").hidden=false;$("stopShare").disabled=true;$("share").disabled=false;$("liveStatus").textContent="Off";$("visionText").textContent="";observationBusy=false}
$("share").onclick=async()=>{
 if(stopped)return;
 if(!navigator.mediaDevices?.getDisplayMedia){$("liveStatus").textContent="Unsupported";return}
 try{stream=await navigator.mediaDevices.getDisplayMedia({video:{frameRate:{ideal:10,max:15}},audio:false});const video=$("preview");video.srcObject=stream;video.style.display="block";$("screenEmpty").hidden=true;$("demoStream").disabled=true;$("liveStatus").textContent="Live · local";$("share").disabled=true;$("stopShare").disabled=false;$("observe").disabled=!models.vision_available;$("askScreen").disabled=!models.vision_available;stream.getVideoTracks()[0].addEventListener("ended",stopScreen,{once:true})}
 catch{$("liveStatus").textContent="Sharing not started"}
};
$("stopShare").onclick=stopScreen;
$("demoStream").onclick=()=>{
 if(stopped||stream)return;
 const c=document.createElement("canvas");c.width=640;c.height=360;
 const x=c.getContext("2d");if(!x||!c.captureStream)return;
 const t0=performance.now();
 function draw(){
  const seconds=Math.floor((performance.now()-t0)/1000), even=seconds%10<5;
  x.fillStyle="#132131";x.fillRect(0,0,c.width,c.height);
  x.fillStyle="#f5f8ff";x.font="24px sans-serif";x.fillText("SYNTHETIC LIVE TEST",32,44);
  x.fillStyle=even?"#e64e4e":"#46bdf1";x.fillRect(40,83,270,174);
  x.fillStyle="#f5f8ff";x.font="30px sans-serif";x.fillText(even?"RED":"BLUE",340,175);
  x.font="19px sans-serif";x.fillText("Elapsed: "+seconds+" s",40,312);
 }
 draw();syntheticTimer=setInterval(draw,125);
 stream=c.captureStream(8);const video=$("preview");video.srcObject=stream;video.style.display="block";$("screenEmpty").hidden=true;
 $("liveStatus").textContent="Synthetic live demo";$("share").disabled=true;$("demoStream").disabled=true;$("stopShare").disabled=false;$("observe").disabled=!models.vision_available;$("askScreen").disabled=!models.vision_available;
};
function currentFrame(){
 const video=$("preview");if(!stream||!video.videoWidth)throw Error("Start the live stream first.");
 const canvas=document.createElement("canvas");const ratio=Math.min(1,960/video.videoWidth);
 canvas.width=Math.round(video.videoWidth*ratio);canvas.height=Math.round(video.videoHeight*ratio);
 canvas.getContext("2d").drawImage(video,0,0,canvas.width,canvas.height);
 const frame=canvas.toDataURL("image/jpeg",0.65).split(",")[1];canvas.width=0;canvas.height=0;
 return frame;
}
$("askScreen").onclick=()=>{$("prompt").value="/screen What is visible?";$("prompt").focus()};
async function askScreen(question){
 if(!stream||!models.vision_available||stopped){showResult({ok:false,text:"Start a live stream and configure local vision first."});return}
 if(observationBusy){showResult({ok:false,text:"A local vision request is busy. Try again when it finishes."});return}
 if(!question.trim()||question.length>600){showResult({ok:false,text:"Enter a screen question up to 600 characters."});return}
 if(observationTimer)clearInterval(observationTimer);observationTimer=null;$("observe").checked=false;
 const generation=++visionGeneration;observationBusy=true;busy=true;$("send").disabled=true;$("prompt").value="";
 showResult({text:"Screen question: "+question},"user");
 activeRequest=new AbortController();
 try{
   const r=await api("/api/vision",{frame:currentFrame(),prompt:question,allow_local:true},activeRequest.signal);
   if(generation===visionGeneration&&stream&&!stopped)showResult(r);
 }catch(e){if(e.name!=="AbortError")showResult({ok:false,text:e.message})}
 finally{busy=false;observationBusy=false;activeRequest=null;await refresh()}
}
async function observeOnce(){
 if(!stream||!$("observe").checked||observationBusy||stopped)return;
 const video=$("preview");if(!video.videoWidth)return;
 const generation=visionGeneration,capturedAt=new Date();observationBusy=true;
 try{const canvas=document.createElement("canvas");const ratio=Math.min(1,960/video.videoWidth);canvas.width=Math.round(video.videoWidth*ratio);canvas.height=Math.round(video.videoHeight*ratio);canvas.getContext("2d").drawImage(video,0,0,canvas.width,canvas.height);const frame=canvas.toDataURL("image/jpeg",0.65).split(",")[1];canvas.width=0;canvas.height=0;
 const r=await api("/api/vision",{frame,prompt:"Describe the current image in one short sentence.",allow_local:true});if(generation===visionGeneration&&stream&&$("observe").checked&&!stopped){$("visionText").textContent=r.text+" · Captured "+capturedAt.toLocaleTimeString()+" · "+r.latency_ms+" ms";if(!r.ok){$("observe").checked=false;if(observationTimer)clearInterval(observationTimer);observationTimer=null}}}
 catch(e){if(generation===visionGeneration)$("visionText").textContent="Local vision unavailable"}
 finally{if(generation===visionGeneration)observationBusy=false}
}
$("observe").onchange=()=>{if(observationTimer)clearInterval(observationTimer);observationTimer=null;visionGeneration++;observationBusy=false;if($("observe").checked&&stream&&models.vision_available&&!stopped){observeOnce();observationTimer=setInterval(observeOnce,6000)}};
function populateVoices(){
 if(!window.speechSynthesis)return;tts=window.speechSynthesis.getVoices().filter(v=>v.localService===true);const select=$("voice");select.replaceChildren();for(let i=0;i<tts.length;i++){const o=el("option",tts[i].name+" ("+tts[i].lang+")");o.value=String(i);select.append(o)}
 if(!tts.length)select.append(el("option","No local voice found"));
 $("voiceStatus").textContent=tts.length?tts.length+" local voices available. Speech recognition is checked separately.":"No verified local TTS voice; remote speech is not used."
}
if(window.speechSynthesis){populateVoices();window.speechSynthesis.onvoiceschanged=populateVoices}
function speakLatest(){if(stopped||!latestReply||!window.speechSynthesis||!tts.length)return;const v=tts[Number($("voice").value)];if(!v?.localService)return;window.speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(latestReply.slice(0,2000));u.voice=v;u.lang=v.lang;window.speechSynthesis.speak(u)}
$("speak").onclick=speakLatest;
function recognitionClass(){return window.SpeechRecognition||window.webkitSpeechRecognition}
async function voiceAvailability(){
 const R=recognitionClass();if(!R||typeof R.available!=="function"||!("processLocally" in R.prototype)){$("voiceStatus").textContent="This browser lacks verified on-device speech recognition. No cloud microphone fallback.";$("installVoicePack").hidden=true;return null}
 try{const v=await R.available({langs:[$("lang").value],processLocally:true});$("installVoicePack").hidden=!(["downloadable","downloading"].includes(v)&&typeof R.install==="function");$("voiceStatus").textContent="On-device recognition: "+v+" ("+$("lang").value+")";return v}catch{$("voiceStatus").textContent="Local recognition availability unknown";return null}
}
$("lang").onchange=voiceAvailability;
$("installVoicePack").onclick=async()=>{const R=recognitionClass();if(!R||typeof R.install!=="function")return;try{$("voiceStatus").textContent="Installing browser-supported local language pack…";const ok=await R.install({langs:[$("lang").value]});await voiceAvailability();if(!ok)$("voiceStatus").textContent="Local language pack was not installed. Try a regular Chrome profile or another supported language."}catch{$("voiceStatus").textContent="Local language pack installation failed"}};
$("listen").onclick=async()=>{
 if(stopped)return;if(speech){speech.abort();speech=null;$("listen").textContent="🎙 Speak";return}
 if(await voiceAvailability()!=="available")return;
 const R=recognitionClass();try{speech=new R();speech.processLocally=true;if(speech.processLocally!==true){speech=null;return}
 speech.lang=$("lang").value;speech.continuous=false;speech.interimResults=false;speech.onresult=e=>{$("prompt").value=e.results[0][0].transcript;$("prompt").focus()};speech.onerror=()=>{$("voiceStatus").textContent="Local recognition stopped or unavailable"};speech.onend=()=>{speech=null;$("listen").textContent="🎙 Speak"};speech.start();$("listen").textContent="■ Listening"}catch{speech=null;$("voiceStatus").textContent="Microphone could not start"}
};
$("stopAll").onclick=async()=>{stopped=true;stopScreen();clearProposal();if(activeRequest)activeRequest.abort();if(speech){speech.abort();speech=null}if(window.speechSynthesis)window.speechSynthesis.cancel();try{await api("/api/stop",{})}catch{}await refresh()};
$("resume").onclick=async()=>{await api("/api/resume",{});await refresh()};
window.addEventListener("pagehide",()=>{stopScreen();if(speech)speech.abort();if(window.speechSynthesis)window.speechSynthesis.cancel()});
refresh();voiceAvailability();setInterval(()=>{if(!busy)refresh()},20000);


