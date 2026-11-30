// Talking to the assistant: the chat over HTTP, the voice over WebRTC straight to OpenAI.
//
// Nothing is kept: the conversation lives in this tab while it is open, and is sent
// whole with each message. The server forgets it as soon as it has answered.

const OPENAI_CALLS = "https://api.openai.com/v1/realtime/calls";
const VOICE_IDLE_MS = 75_000; // hang up after this long without anyone speaking
const VOICE_MAX_MS = 15 * 60_000;

const url = (path) => new URL(path, document.baseURI); // relative: works behind a proxy path too

async function post(path, body) {
  const response = await fetch(url(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    /* an empty or non-JSON error */
  }
  if (!response.ok || payload?.ok === false) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

export async function getJson(path) {
  const response = await fetch(url(path));
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.ok === false) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

/** Send the conversation; `onEvent` receives tool calls, drafts and the reply as they come. */
export async function chat({ messages, mode, lang, onEvent, signal }) {
  const response = await fetch(url("api/ai/chat"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages, mode, lang }),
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
}

export const saveDraft = (draft) => post("api/ai/save", { kind: draft.kind, config: draft.config });
export const runTool = (name, args) => post("api/ai/tool", { name, arguments: args }).catch((error) => ({ ok: false, error: error.message }));

/** Whether this page may use the microphone: browsers only lend it to HTTPS pages and localhost. */
export const canListen = () => window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && "RTCPeerConnection" in window;

/** The same page over HTTPS, when Atalaya serves it (inside Home Assistant, port 8443). */
export function secureUrl(httpsPort) {
  if (!httpsPort || location.protocol === "https:") return null;
  return `https://${location.hostname}:${httpsPort}${location.pathname}`;
}

/**
 * A voice conversation. Events for the page:
 *   {type: "state", state: "connecting" | "listening" | "hearing" | "thinking" | "speaking" | "ended", error?}
 *   {type: "user", text}            what the person said, once transcribed
 *   {type: "assistant", text, done} what the assistant says, growing as it speaks
 *   {type: "tool", ...}             an action it took (as in the chat)
 */
export async function startVoice({ lang, recent, onEvent }) {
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
    mic?.getTracks().forEach((track) => track.stop());
    pc?.close();
    if (audio) audio.srcObject = null;
  };
  const awake = () => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => stop(), VOICE_IDLE_MS);
  };

  emit({ type: "state", state: "connecting" });
  try {
    mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const session = await post("api/ai/voice", { lang, recent });
    pc = new RTCPeerConnection();
    audio = new Audio();
    audio.autoplay = true;
    pc.ontrack = (event) => {
      audio.srcObject = event.streams[0];
    };
    pc.addTrack(mic.getAudioTracks()[0], mic);
    pc.onconnectionstatechange = () => {
      if (["failed", "closed", "disconnected"].includes(pc.connectionState)) stop(pc.connectionState === "failed" ? "connection" : undefined);
    };
    const channel = pc.createDataChannel("oai-events");
    const send = (message) => channel.readyState === "open" && channel.send(JSON.stringify(message));

    channel.onopen = () => {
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
    const answer = await fetch(OPENAI_CALLS, {
      method: "POST",
      body: offer.sdp,
      headers: { Authorization: `Bearer ${session.key}`, "Content-Type": "application/sdp" },
    });
    if (!answer.ok) throw new Error(`OpenAI ${answer.status}`);
    await pc.setRemoteDescription({ type: "answer", sdp: await answer.text() });
    maxTimer = setTimeout(() => stop(), VOICE_MAX_MS);
  } catch (error) {
    stop(error.name === "NotAllowedError" ? "denied" : error.message);
    throw error;
  }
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
