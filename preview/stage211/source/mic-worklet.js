/* A private, explicit dictation capture. No playback and no network access. */
class LocalFirstMic extends AudioWorkletProcessor {
 process(inputs) {
  const channel=inputs[0]&&inputs[0][0];
  if(channel&&channel.length){const chunk=channel.slice();this.port.postMessage(chunk,[chunk.buffer])}
  return true;
 }
}
registerProcessor("localfirst-mic",LocalFirstMic);
