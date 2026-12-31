"use strict";
// Numerical synthetic fixture only. Load the exact local source function.
const fs=require("node:fs"),assert=require("node:assert/strict"),{performance}=require("node:perf_hooks");
const source=fs.readFileSync("app.js","utf8");
const start=source.indexOf("function resampleDictation("),end=source.indexOf("function nearSilent(",start);
assert.ok(start>=0&&end>start);
const resample=new Function(source.slice(start,end)+"\nreturn resampleDictation;")();
const tone=(rate,hz,seconds)=>Float32Array.from({length:rate*seconds},(_,i)=>.5*Math.sin(2*Math.PI*hz*i/rate));
const rms=a=>Math.sqrt(a.subarray(64,a.length-64).reduce((n,x)=>n+x*x,0)/(a.length-128));
const rows=[];
for(const rate of [44100,48000,96000]){
 const input=tone(rate,1000,12),times=[];
 let result;
 for(let i=0;i<3;i++){const start=performance.now();result=resample([input],input.length,rate);times.push(performance.now()-start)}
 assert.equal(result.total,192000);
 const passRms=rms(result.chunks[0]);assert.ok(Math.abs(passRms-.5/Math.sqrt(2))<.005);
 const high=tone(rate,12000,1),rejectedRms=rms(resample([high],high.length,rate).chunks[0]);assert.ok(rejectedRms<.01);
 times.sort((a,b)=>a-b);
 rows.push({source_hz:rate,output_hz:16000,input_seconds:12,output_samples:result.total,
  passband_1khz_rms:+passRms.toFixed(6),alias_12khz_rms:+rejectedRms.toFixed(6),
  alias_suppression_db:+(20*Math.log10(rejectedRms/passRms)).toFixed(2),median_ms:+times[1].toFixed(3),max_ms:+times[2].toFixed(3)});
}
console.log(JSON.stringify({scope:"Actual production resampler, generated tones, cloud Node CPU only. No microphone, real speech, transcription, or Windows inference test.",rows},null,2));
