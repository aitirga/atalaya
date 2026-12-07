// The intercom: say something on the house's speakers, recorded or written, after a sound,
// in the rooms chosen (see announce.py). The same composer is Casa's Interfono panel, Life's
// sheet, the shortcut behind holding Life, and a section of each room's panel (its rooms fixed).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store, toast } from "../store.js";
import { Sheet } from "../sheet.js";
import { canRecord, startRecording } from "../recorder.js";
import { secureUrl } from "../assistant.js";
import { roomIcon } from "./robot.js";

const MAX_MESSAGE = 300;
const MAX_SECONDS = 60;
const LIVE_BARS = 36;
const VOLUMES = [
  ["low", 0.3],
  ["normal", 0.5],
  ["high", 0.75],
];
const DEFAULT_SOUND = "aviso";
const PHRASES = ["dinner", "come", "leaving", "help", "phone"];

const url = (path) => new URL(path, document.baseURI);
const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
const soundLabel = (name) => {
  const key = `announce.sound.${name}`;
  const known = t(key);
  return known === key ? name.charAt(0).toUpperCase() + name.slice(1).replace(/[_-]+/g, " ") : known;
};

/** The areas among these that have a speaker. */
export function speakerAreas(areas) {
  const heard = new Set(store.announce.rooms.map((room) => room.area));
  return areas.filter((area) => heard.has(area));
}

/** The sounds in /media/avisos, asked for again each time a composer opens (a new file shows up at once). */
function useSounds() {
  const [sounds, setSounds] = useState(store.announce.sounds);
  useEffect(() => {
    let live = true;
    fetch(url("api/announce"))
      .then((response) => (response.ok ? response.json() : null))
      .then((options) => live && options && setSounds(options.sounds))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);
  return sounds;
}

async function post(path, body, type = "application/json") {
  const response = await fetch(url(path), { method: "POST", headers: { "Content-Type": type }, body });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

/** Keep a take where the speakers can play it: a promise of its name, retried when it is sent if it failed. */
function upload(blob) {
  const kept = post("api/announce/recording", blob, "audio/wav").then((answer) => answer.recording);
  kept.catch(() => {}); // seen when it is sent
  return kept;
}

// -- recording ---------------------------------------------------------------------

/**
 * The microphone for one message: idle, starting (asking for the microphone), recording (with
 * how loud it has been lately and for how long) and done (a take, ready to be heard and sent).
 */
function useTake() {
  const [state, setState] = useState("idle");
  const [levels, setLevels] = useState([]);
  const [elapsed, setElapsed] = useState(0);
  const [take, setTake] = useState(null); // { blob, seconds, peaks, url, upload }
  const session = useRef(null);
  const timer = useRef(null);
  const latestTake = useRef(null);
  latestTake.current = take;

  const clear = () => {
    clearInterval(timer.current);
    timer.current = null;
  };
  const stop = async () => {
    const running = session.current;
    if (!running) return;
    session.current = null;
    clear();
    const done = running.stop();
    if (!done) {
      setState("idle");
      toast(t("intercom.silent"));
      return;
    }
    navigator.vibrate?.(8);
    // On its way to Home Assistant while it is listened to, so sending it does not wait for it.
    setTake({ ...done, url: URL.createObjectURL(done.blob), upload: upload(done.blob) });
    setState("done");
  };
  const start = async () => {
    if (session.current) return;
    setState("starting");
    setLevels([]);
    setElapsed(0);
    try {
      session.current = await startRecording({
        onLevel: (level) => setLevels((recent) => [...recent.slice(1 - LIVE_BARS), level]),
      });
    } catch (error) {
      setState("idle");
      toast(error?.name === "NotAllowedError" ? t("intercom.mic_denied") : t("intercom.mic_failed"));
      return;
    }
    navigator.vibrate?.(10);
    const began = performance.now();
    setState("recording");
    timer.current = setInterval(() => {
      const seconds = (performance.now() - began) / 1000;
      setElapsed(seconds);
      if (seconds >= MAX_SECONDS) stop();
    }, 200);
  };
  const discard = () => {
    if (take) URL.revokeObjectURL(take.url);
    setTake(null);
    setState("idle");
  };
  useEffect(
    () => () => {
      clear();
      session.current?.cancel();
      if (latestTake.current) URL.revokeObjectURL(latestTake.current.url);
    },
    [],
  );
  return { state, levels, elapsed, take, start, stop, discard };
}

/** A take to listen to before sending it: play, its waveform filling as it plays, its length. */
function TakePlayer({ take, onDiscard, onRedo }) {
  const audio = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  useEffect(() => {
    const element = new Audio(take.url);
    audio.current = element;
    let frame = 0;
    const tick = () => {
      setProgress(element.duration ? element.currentTime / element.duration : 0);
      if (!element.paused) frame = requestAnimationFrame(tick);
    };
    element.onplay = () => {
      setPlaying(true);
      frame = requestAnimationFrame(tick);
    };
    element.onpause = () => setPlaying(false);
    element.onended = () => {
      setPlaying(false);
      setProgress(0);
    };
    return () => {
      cancelAnimationFrame(frame);
      element.pause();
      element.removeAttribute("src");
    };
  }, [take.url]);
  const toggle = () => (audio.current.paused ? audio.current.play().catch(() => {}) : audio.current.pause());
  const played = Math.round(progress * take.peaks.length);
  return html`<div class="ic-take">
    <button type="button" class="ic-play" onClick=${toggle} aria-label=${playing ? t("intercom.pause") : t("intercom.listen")}>
      <${Icon} name=${playing ? "pause" : "play"} />
    </button>
    <div class="ic-wave" aria-hidden="true">
      ${take.peaks.map((peak, i) => html`<i key=${i} class=${i < played ? "on" : ""} style=${{ "--h": Math.max(0.08, peak) }}></i>`)}
    </div>
    <span class="ic-time">${clock(playing ? progress * take.seconds : take.seconds)}</span>
    <span class="ic-take-tools">
      <button type="button" class="ic-tool" onClick=${onRedo} aria-label=${t("intercom.redo")} title=${t("intercom.redo")}><${Icon} name="repeat" /></button>
      <button type="button" class="ic-tool" onClick=${onDiscard} aria-label=${t("intercom.discard")} title=${t("intercom.discard")}><${Icon} name="trash" /></button>
    </span>
  </div>`;
}

function TalkPanel({ mic }) {
  if (mic.state === "done" && mic.take) {
    return html`<div class="ic-stage done">
      <${TakePlayer}
        take=${mic.take}
        onDiscard=${mic.discard}
        onRedo=${() => {
          mic.discard();
          mic.start();
        }}
      />
    </div>`;
  }
  const recording = mic.state === "recording";
  const bars = recording ? [...Array(Math.max(0, LIVE_BARS - mic.levels.length)).fill(0), ...mic.levels] : Array(LIVE_BARS).fill(0);
  const left = Math.max(0, MAX_SECONDS - mic.elapsed);
  return html`<div class=${`ic-stage${recording ? " is-rec" : ""}`}>
    <div class="ic-live" aria-hidden="true">
      ${bars.map((level, i) => html`<i key=${i} style=${{ "--h": Math.max(0.06, level) }}></i>`)}
    </div>
    <button
      type="button"
      class=${`ic-rec${recording ? " on" : ""}`}
      disabled=${mic.state === "starting"}
      aria-label=${recording ? t("intercom.stop") : t("intercom.record")}
      onClick=${recording ? mic.stop : mic.start}
    >
      <span class="ic-rec-ring"></span>
      <${Icon} name=${recording ? "stop" : "mic"} />
    </button>
    <div class="ic-stage-text">
      ${recording
        ? html`<strong class="ic-clock"><span class="ic-dot"></span>${clock(mic.elapsed)}</strong><small>${t("intercom.left", { s: Math.ceil(left) })}</small>`
        : html`<strong>${mic.state === "starting" ? t("intercom.starting") : t("intercom.tap_to_record")}</strong><small>${t("intercom.up_to", { s: MAX_SECONDS })}</small>`}
    </div>
  </div>`;
}

function WritePanel({ message, setMessage }) {
  const field = useRef(null);
  return html`<div class="ic-write">
    <div class="ic-text">
      <textarea
        ref=${field}
        rows="3"
        maxlength=${MAX_MESSAGE}
        placeholder=${t("announce.placeholder")}
        aria-label=${t("announce.placeholder")}
        value=${message}
        onInput=${(event) => setMessage(event.target.value)}
      ></textarea>
      <span class=${`ic-count${message.length > MAX_MESSAGE - 30 ? " near" : ""}`}>${message.length}/${MAX_MESSAGE}</span>
    </div>
    <div class="ic-scroll" role="group" aria-label=${t("intercom.phrases")}>
      ${PHRASES.map((key) => {
        const phrase = t(`intercom.phrase.${key}`);
        return html`<button
          type="button"
          key=${key}
          class="chip small"
          aria-pressed=${String(message.trim() === phrase)}
          onClick=${() => {
            setMessage(phrase);
            field.current?.focus({ preventScroll: true });
          }}
        >
          ${phrase}
        </button>`;
      })}
    </div>
  </div>`;
}

// -- the composer ------------------------------------------------------------------

/** What to say, where, after which sound and how loud. `areas` fixes the rooms (a room's own panel). */
export function Intercom({ areas, onSent }) {
  const rooms = store.announce.rooms;
  const speaks = store.announce.speaks;
  const records = canRecord();
  const [chosen, setChosen] = useState(areas || (rooms.length === 1 ? [rooms[0].area] : []));
  const [mode, setMode] = useState(records ? "talk" : "write");
  const [message, setMessage] = useState("");
  const [picked, setPicked] = useState(undefined); // undefined: the chime, when there is one
  const [volume, setVolume] = useState(0.5);
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const mic = useTake();
  const sounds = useSounds();
  const sound = picked === undefined ? (sounds.includes(DEFAULT_SOUND) ? DEFAULT_SOUND : null) : picked;
  const text = mode === "write" ? message.trim() : "";
  const take = mode === "talk" && mic.state === "done" ? mic.take : null;
  const busy = mic.state === "recording" || mic.state === "starting";
  const ready = chosen.length > 0 && Boolean(text || take || sound) && !sending && !busy;
  const everywhere = rooms.length > 1 && chosen.length === rooms.length;
  const modes = [records && ["talk", "mic"], speaks && ["write", "pen"]].filter(Boolean);
  const secure = records ? null : secureUrl(store.assistant?.https_port);

  const toggle = (area) => setChosen(chosen.includes(area) ? chosen.filter((item) => item !== area) : [...chosen, area]);
  const names = rooms.filter((room) => chosen.includes(room.area)).map((room) => room.name);
  const target = everywhere ? t("intercom.whole_house") : names.join(", ");

  const send = async (event) => {
    event?.preventDefault();
    if (!ready) return;
    setSending(true);
    try {
      let recording = null;
      if (take) {
        try {
          recording = await take.upload;
        } catch {
          take.upload = upload(take.blob); // a second chance (the same take may be sent again elsewhere)
          recording = await take.upload;
        }
      }
      const done = await post("api/announce", JSON.stringify({ rooms: chosen, message: text || null, sound, volume, recording }));
      navigator.vibrate?.(14);
      toast(t("announce.sent", { rooms: done.rooms.join(", ") }));
      setSent(true);
      setTimeout(() => setSent(false), 1800);
      if (mode === "write") setMessage("");
      onSent?.();
    } catch (error) {
      toast(error.message);
    } finally {
      setSending(false);
    }
  };

  let label = t("intercom.play_in", { where: target });
  if (sending) label = t("intercom.sending");
  else if (sent) label = t("intercom.sent");
  else if (chosen.length === 0) label = t("intercom.choose_room");
  else if (areas) label = t("intercom.play");

  return html`<form class="ic" onSubmit=${send}>
    ${!areas &&
    html`<section class="ic-block">
      <div class="ic-label"><span>${t("announce.where")}</span>${chosen.length > 0 && html`<small>${t("intercom.n_rooms", { n: chosen.length })}</small>`}</div>
      <div class="ic-rooms" role="group" aria-label=${t("announce.where")}>
        ${rooms.length > 1 &&
        html`<button type="button" class="ic-room all" aria-pressed=${String(everywhere)} onClick=${() => setChosen(everywhere ? [] : rooms.map((room) => room.area))}>
          <span class="ic-room-icon"><${Icon} name="home" /></span>
          <span class="ic-room-name">${t("announce.everywhere")}</span>
          <span class="ic-check"><${Icon} name="check" /></span>
        </button>`}
        ${rooms.map(
          (room) => html`<button type="button" key=${room.area} class="ic-room" aria-pressed=${String(chosen.includes(room.area))} onClick=${() => toggle(room.area)}>
            <span class="ic-room-icon"><${Icon} name=${roomIcon({ name: room.name })} /></span>
            <span class="ic-room-name">${room.name}</span>
            <span class="ic-check"><${Icon} name="check" /></span>
          </button>`,
        )}
      </div>
    </section>`}
    ${modes.length > 0 &&
    html`<section class="ic-block">
      <div class="ic-label"><span>${t("intercom.message")}</span></div>
      ${modes.length > 1 &&
      html`<div class="ic-modes" role="tablist" style=${{ "--at": modes.findIndex(([key]) => key === mode) }}>
        <span class="ic-modes-pill" aria-hidden="true"></span>
        ${modes.map(
          ([key, icon]) => html`<button type="button" role="tab" key=${key} aria-selected=${String(mode === key)} disabled=${busy} onClick=${() => setMode(key)}>
            <${Icon} name=${icon} /><span>${t(`intercom.mode.${key}`)}</span>
          </button>`,
        )}
      </div>`}
      ${mode === "talk" ? html`<${TalkPanel} mic=${mic} />` : html`<${WritePanel} message=${message} setMessage=${setMessage} />`}
      ${secure && html`<p class="hint"><${Icon} name="mic" /><span>${t("intercom.needs_https")} <a href=${secure}>${t("intercom.open_https")}</a></span></p>`}
    </section>`}
    ${sounds.length > 0 &&
    html`<section class="ic-block">
      <div class="ic-label"><span>${t("intercom.before")}</span></div>
      <div class="ic-scroll" role="group" aria-label=${t("announce.sound")}>
        <button type="button" class="chip small" aria-pressed=${String(sound === null)} onClick=${() => setPicked(null)}>${t("announce.no_sound")}</button>
        ${sounds.map(
          (name) => html`<button type="button" key=${name} class="chip small" aria-pressed=${String(sound === name)} onClick=${() => setPicked(name)}>
            <${Icon} name="bell" />${soundLabel(name)}
          </button>`,
        )}
      </div>
    </section>`}
    <section class="ic-block">
      <div class="ic-label"><span>${t("announce.volume")}</span></div>
      <div class="ic-volume" role="group" aria-label=${t("announce.volume")}>
        ${VOLUMES.map(
          ([key, level], i) => html`<button type="button" key=${key} aria-pressed=${String(volume === level)} onClick=${() => setVolume(level)}>
            <span class="ic-vol-bars">${[0, 1, 2].map((bar) => html`<i key=${bar} class=${bar <= i ? "on" : ""}></i>`)}</span>
            <span>${t(`announce.volume.${key}`)}</span>
          </button>`,
        )}
      </div>
    </section>
    ${!speaks && !records && sounds.length === 0 && html`<p class="hint"><${Icon} name="alert" />${t("announce.nothing")}</p>`}
    <button type="submit" class=${`ic-send${sent ? " sent" : ""}`} disabled=${!ready && !sent}>
      <${Icon} name=${sent ? "check" : sending ? "clock" : "speaker"} />
      <span>${label}</span>
    </button>
  </form>`;
}

/** The intercom on its own sheet (Life's button and its shortcut): rooms chosen there. */
export function IntercomSheet({ onClose }) {
  return html`<${Sheet} label=${t("intercom.title")} title=${t("intercom.title")} subtitle=${t("intercom.subtitle")} className="ic-sheet" onClose=${onClose}>
    <${Intercom} />
  <//>`;
}

/** The intercom as a page (Casa › Interfono): the same composer, on a card with the sheet's title. */
export function IntercomPage() {
  return html`<section class="card ic-page">
    <header class="ic-page-head">
      <span class="ic-page-icon"><${Icon} name="speaker" /></span>
      <span><h2>${t("intercom.title")}</h2><small>${t("intercom.subtitle")}</small></span>
    </header>
    <${Intercom} />
  </section>`;
}
