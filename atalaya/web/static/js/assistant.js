// Talking to the assistant: the chat over HTTP, the voice over WebRTC straight to OpenAI
// (Atalaya opens the call with the page's offer, so no OpenAI key reaches the browser).
//
// Nothing is kept: the conversation lives in this tab while it is open, and is sent
// whole with each message. The server forgets it as soon as it has answered.

const VOICE_IDLE_MS = 75_000; // hang up after this long without anyone speaking
const VOICE_MAX_MS = 15 * 60_000;

import { t } from "./i18n.js";

const url = (path) => new URL(path, document.baseURI); // relative: works behind a proxy path too

/**
 * fetch, with a connection cut half way said plainly: iOS says «Software caused connection abort»
 * (and others «Load failed», «Failed to fetch») when Atalaya restarts, while it is updated, or the
 * phone changes network, in the middle of an order.
 */
async function reach(...args) {
  try {
    return await fetch(...args);
  } catch (error) {
    if (error?.name === "AbortError" || error?.name === "TimeoutError") throw error;
    throw new Error(t("net.cut"));
  }
}

export async function post(path, body, method = "POST") {
  const response = await reach(url(path), {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    /* an empty or non-JSON error */
  }
  if (!response.ok || payload?.ok === false) {
    // `force`: something is in the way, and the same asked with force takes its place (views/mac-games.js)
    throw Object.assign(new Error(payload?.error || `HTTP ${response.status}`), { force: payload?.force === true });
  }
  return payload;
}

export async function getJson(path) {
  const response = await reach(url(path));
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.ok === false) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

/** Send the conversation; `onEvent` receives tool calls, drafts and the reply as they come. */
export const chat = ({ messages, mode, lang, cards, onEvent, signal }) => streamed("api/ai/chat", { messages, mode, lang, cards }, onEvent, signal);

/** Post, and give `onEvent` each JSON line of the answer as it comes. */
export async function streamed(path, body, onEvent, signal) {
  const response = await fetch(url(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.error || `HTTP ${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer)); // an answer that is not in lines
}

export const saveDraft = (draft) => post("api/ai/save", { kind: draft.kind, config: draft.config });

const creationPath = (item) => `api/ai/creations/${item.kind}/${encodeURIComponent(item.id)}`;
/** Give an automation or script the assistant wrote to a person (their entity id), or to nobody (null). */
export const assignCreation = (item, person) => post(creationPath(item), { person }, "PUT");
/** Delete it from Home Assistant. Only what the assistant wrote can go this way. */
export const deleteCreation = (item) => post(creationPath(item), undefined, "DELETE");
export const runTool = (name, args) => post("api/ai/tool", { name, arguments: args }).catch((error) => ({ ok: false, error: error.message }));

/** Whether this page may use the microphone: browsers only lend it to HTTPS pages and localhost. */
export const canListen = () => window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && "RTCPeerConnection" in window;

/** The same page over HTTPS, when Atalaya serves it (inside Home Assistant, port 8443). */
export function secureUrl(httpsPort) {
  if (!httpsPort || location.protocol === "https:") return null;
  return `https://${location.hostname}:${httpsPort}${location.pathname}`;
}

const MIC = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } };

/**
 * The microphone, recording from the first instant. Its track carries nothing until
 * `release()`; then it plays what was said meanwhile and catches up during the pauses
 * (voice-buffer.worklet.js). Without AudioWorklet it is the bare microphone and
 * `buffered` is false: what is said before the call connects is lost, as it used to be.
 */
async function openMicrophone() {
  // Made before any await, while the click still counts as a gesture (Safari needs it).
  const context = window.AudioContext && "audioWorklet" in AudioContext.prototype ? new AudioContext() : null;
  context?.resume().catch(() => {});
  let mic;
  try {
    mic = await navigator.mediaDevices.getUserMedia(MIC);
  } catch (error) {
    context?.close().catch(() => {});
    throw error;
  }
  const stopMic = () => mic.getTracks().forEach((track) => track.stop());
  const bare = { track: mic.getAudioTracks()[0], stream: mic, buffered: false, release() {}, close: stopMic };
  if (!context) return bare;
  try {
    await context.audioWorklet.addModule(new URL("./voice-buffer.worklet.js", import.meta.url));
    const node = new AudioWorkletNode(context, "voice-buffer", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      outputChannelCount: [1],
      channelCount: 1,
      channelCountMode: "explicit",
    });
    const out = context.createMediaStreamDestination();
    context.createMediaStreamSource(mic).connect(node).connect(out);
    return {
      track: out.stream.getAudioTracks()[0],
      stream: out.stream,
      buffered: true,
      release: () => node.port.postMessage("release"),
      close: () => {
        stopMic();
        context.close().catch(() => {});
      },
    };
  } catch (error) {
    console.warn("[Atalaya voice] no buffer, using the bare microphone:", error);
    context.close().catch(() => {});
    return bare;
  }
}

/**
 * A voice conversation, returned at once (hang up with `stop()` even while it connects).
 * It records from the first instant: what is said while the call connects is kept and
 * sent as soon as it opens. Events for the page:
 *   {type: "state", state: "connecting" | "listening" | "hearing" | "thinking" | "speaking" | "ended", error?}
 *   {type: "user", text}            what the person said, once transcribed
 *   {type: "assistant", text, done} what the assistant says, growing as it speaks
 *   {type: "tool", ...}             an action it took (as in the chat)
 * "listening" comes as soon as the microphone records, before the call has connected.
 */
export function startVoice({ lang, recent, onEvent }) {
  let ended = false;
  let idleTimer;
  let maxTimer;
  let pc;
  let mic;
  let audio;
  const pending = new Map(); // response id -> [promises of tool outputs]
  let spoken = "";

  const emit = (event) => !ended && onEvent(event);
  const stop = (error) => {
    if (ended) return;
    emit({ type: "state", state: "ended", error });
    ended = true;
    clearTimeout(idleTimer);
    clearTimeout(maxTimer);
    mic?.close();
    pc?.close();
    if (audio) audio.srcObject = null;
  };
  const awake = () => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => stop(), VOICE_IDLE_MS);
  };

  const connect = async () => {
    const microphone = openMicrophone();
    microphone.then((opened) => (ended ? opened.close() : null)).catch(() => {}); // hung up meanwhile
    // Made inside the click, like the microphone, so Safari lets it play the answer.
    audio = new Audio();
    audio.autoplay = true;

    mic = await microphone;
    if (ended) return;
    if (mic.buffered) emit({ type: "state", state: "listening" }); // recording already: speak now

    pc = new RTCPeerConnection();
    pc.ontrack = (event) => {
      audio.srcObject = event.streams[0];
    };
    pc.addTrack(mic.track, mic.stream);
    pc.onconnectionstatechange = () => {
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) stop(pc.connectionState === "failed" ? "connection" : undefined);
    };
    const channel = pc.createDataChannel("oai-events");
    const send = (message) => channel.readyState === "open" && channel.send(JSON.stringify(message));

    channel.onopen = () => {
      mic.release(); // what was said while connecting goes out now
      emit({ type: "state", state: "listening" });
      awake();
    };
    channel.onmessage = async (message) => {
      const event = JSON.parse(message.data);
      switch (event.type) {
        case "input_audio_buffer.speech_started":
          awake();
          emit({ type: "state", state: "hearing" });
          break;
        case "input_audio_buffer.speech_stopped":
          emit({ type: "state", state: "thinking" });
          break;
        case "conversation.item.input_audio_transcription.completed":
          if (event.transcript?.trim()) emit({ type: "user", text: event.transcript.trim() });
          break;
        case "response.output_audio_transcript.delta":
          spoken += event.delta || "";
          emit({ type: "state", state: "speaking" });
          emit({ type: "assistant", text: spoken, done: false });
          break;
        case "response.output_audio_transcript.done":
          emit({ type: "assistant", text: event.transcript || spoken, done: true });
          spoken = "";
          break;
        case "response.function_call_arguments.done": {
          awake();
          let args = {};
          try {
            args = JSON.parse(event.arguments || "{}");
          } catch {
            /* the model sent broken JSON: the tool answers with an error */
          }
          const job = runTool(event.name, args).then((outcome) => {
            emit({ type: "tool", name: event.name, arguments: args, ...toolCard(event.name, outcome) });
            send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: event.call_id, output: JSON.stringify(outcome) } });
          });
          const list = pending.get(event.response_id) || [];
          list.push(job);
          pending.set(event.response_id, list);
          break;
        }
        case "response.done": {
          const jobs = pending.get(event.response?.id);
          pending.delete(event.response?.id);
          if (jobs?.length) {
            await Promise.all(jobs);
            send({ type: "response.create" }); // let it say what happened
          } else {
            emit({ type: "state", state: "listening" });
          }
          awake();
          break;
        }
        case "error":
          console.warn("[Atalaya voice]", event.error);
          if (event.error?.type === "invalid_request_error" && /expired|session/i.test(event.error?.message || "")) stop("expired");
          break;
        default:
          break;
      }
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    // One trip: Atalaya hands OpenAI the offer and the session together, and returns its answer.
    const { sdp } = await post("api/ai/voice", { lang, recent, sdp: offer.sdp });
    if (ended) return;
    await pc.setRemoteDescription({ type: "answer", sdp });
    maxTimer = setTimeout(() => stop(), VOICE_MAX_MS);
  };

  connect().catch((error) => stop(error.name === "NotAllowedError" ? "denied" : error.message));
  return { stop: () => stop() };
}

/** The small card the page shows for a tool call, from the tool's outcome. */
export function toolCard(name, outcome) {
  const result = outcome?.result;
  if (result && typeof result === "object" && result.draft) return { draft: result.draft };
  if (name.startsWith("shopping_") && outcome?.ok) return { ok: true, shopping: { name, result } };
  let summary = null;
  if (result?.called) {
    const target = result.target || {};
    summary = `${result.called} → ${[...(target.entity_id || []), ...(target.area_id || [])].join(", ")}`;
  }
  return { ok: !!outcome?.ok, error: outcome?.error || null, summary };
}
