// Recording a spoken message for the intercom (see announce.py).
//
// The microphone goes through an AudioWorklet (recorder.worklet.js) that hands its samples
// over; when the recording stops they become a WAV file: mono, 16-bit, 24 kHz, the quiet
// before and after the voice cut off and the voice brought up to a good level, because a
// speaker across the house plays it at the volume chosen for every announcement.
// WAV, not what MediaRecorder makes (WebM/Opus or MP4/AAC): HomePods are reached over
// AirPlay, whose player in Home Assistant only decodes MP3, WAV, FLAC and Ogg.

const RATE = 24000;
const QUIET = 0.012; // RMS below this, at either end of the message, is not the voice
const MARGIN = 0.2; // seconds of quiet kept around the voice
const TARGET_PEAK = 0.89; // about -1 dBFS
const MAX_GAIN = 8;
const MIC = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } };

/** Whether this page may record: browsers only lend the microphone to HTTPS pages and localhost. */
export const canRecord = () =>
  window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && !!window.AudioContext && "audioWorklet" in AudioContext.prototype;

/**
 * Open the microphone. `onBatch({ samples, level })` is called for each batch, and `onEnd()` if it is taken away.
 * Resolves to `{ rate, close }`.
 */
export async function openMicrophone(wanted, onBatch, onEnd) {
  // Told to only play (chord-sound.js), an iPad hears nothing.
  if (navigator.audioSession) navigator.audioSession.type = "play-and-record";
  // Made before any await, while the tap still counts as a gesture (Safari needs it).
  const context = new AudioContext();
  context.resume().catch(() => {});
  let mic;
  let node;
  const awake = () => { if (!document.hidden && context.state !== "running") context.resume().catch(() => {}); };
  const close = () => {
    if (node) node.port.onmessage = null;
    document.removeEventListener("visibilitychange", awake);
    mic?.getTracks().forEach((track) => track.stop());
    context.close().catch(() => {});
    if (navigator.audioSession) navigator.audioSession.type = "auto";
  };
  try {
    mic = await navigator.mediaDevices.getUserMedia(wanted);
    await context.audioWorklet.addModule(new URL("./recorder.worklet.js", import.meta.url));
    node = new AudioWorkletNode(context, "recorder", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: "explicit" });
    node.port.onmessage = ({ data }) => onBatch(data);
    // Its output is silence; joined to the speakers only so every browser keeps it running.
    context.createMediaStreamSource(mic).connect(node).connect(context.destination);
    document.addEventListener("visibilitychange", awake); // after a call, or another app
    mic.getTracks().forEach((track) => track.addEventListener("ended", () => onEnd?.()));
  } catch (error) {
    close();
    throw error;
  }
  return { rate: context.sampleRate, close };
}

/**
 * Start recording at once. `onLevel(level)` is called for each batch (0..1, for drawing).
 * Returns `{ stop, cancel }`: `stop()` resolves to `{ blob, seconds, peaks }` (null when nothing
 * was said), `cancel()` drops it.
 */
export async function startRecording({ onLevel } = {}) {
  const chunks = [];
  const { rate, close } = await openMicrophone(MIC, ({ samples, level }) => {
    chunks.push(samples);
    onLevel?.(Math.min(1, level * 6));
  });
  return {
    stop() {
      close();
      return finish(join(chunks), rate);
    },
    cancel: close,
  };
}

function join(chunks) {
  const all = new Float32Array(chunks.reduce((sum, chunk) => sum + chunk.length, 0));
  let at = 0;
  for (const chunk of chunks) {
    all.set(chunk, at);
    at += chunk.length;
  }
  return all;
}

/** Down to 24 kHz, averaging the samples each new one stands for (enough of a filter for a voice). */
function resample(samples, from) {
  if (from === RATE) return samples;
  const ratio = from / RATE;
  const out = new Float32Array(Math.floor(samples.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.max(start + 1, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += samples[j];
    out[i] = sum / (end - start);
  }
  return out;
}

/** The part with the voice in it, with a little quiet around it; null when it is all quiet. */
function trim(samples) {
  const span = Math.round(RATE * 0.02);
  const loud = (at) => {
    let sum = 0;
    for (let i = at; i < at + span; i++) sum += samples[i] * samples[i];
    return Math.sqrt(sum / span) >= QUIET;
  };
  let first = -1;
  let last = -1;
  for (let at = 0; at + span <= samples.length; at += span) {
    if (loud(at)) {
      if (first < 0) first = at;
      last = at + span;
    }
  }
  if (first < 0) return null;
  const margin = Math.round(RATE * MARGIN);
  return samples.subarray(Math.max(0, first - margin), Math.min(samples.length, last + margin));
}

function finish(raw, rate) {
  const voice = trim(resample(raw, rate));
  if (!voice) return null;
  let peak = 0;
  for (const sample of voice) peak = Math.max(peak, Math.abs(sample));
  const gain = Math.min(MAX_GAIN, TARGET_PEAK / Math.max(peak, 1e-4));
  const seconds = voice.length / RATE;
  return { blob: wav(voice, gain), seconds, peaks: peaksOf(voice, gain, 56) };
}

/** How loud each of `count` slices is, 0..1, to draw the message. */
function peaksOf(samples, gain, count) {
  const size = Math.max(1, Math.floor(samples.length / count));
  const peaks = [];
  for (let i = 0; i < count; i++) {
    let top = 0;
    for (let j = i * size; j < Math.min(samples.length, (i + 1) * size); j++) top = Math.max(top, Math.abs(samples[j]));
    peaks.push(Math.min(1, top * gain));
  }
  return peaks;
}

export function wav(samples, gain, rate = RATE) {
  return wavFile([pcm16(samples, gain)], rate);
}

// Encode a long rehearsal one bar at a time without allocating another full-length Float32Array.
export function pcm16(samples, gain = 1) {
  const view = new DataView(new ArrayBuffer(samples.length * 2));
  for (let i = 0; i < samples.length; i++) {
    const value = Math.max(-1, Math.min(1, samples[i] * gain));
    view.setInt16(i * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true);
  }
  return view.buffer;
}

export function wavFile(chunks, rate) {
  const bytes = chunks.reduce((sum, chunk) => sum + chunk.byteLength, 0);
  const buffer = new ArrayBuffer(44);
  const view = new DataView(buffer);
  const text = (at, value) => [...value].forEach((char, i) => view.setUint8(at + i, char.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + bytes, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, bytes, true);
  return new Blob([buffer, ...chunks], { type: "audio/wav" });
}
