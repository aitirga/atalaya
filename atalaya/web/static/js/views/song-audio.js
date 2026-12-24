// A recording of a song, to hear how it goes while its chords are looked at: play, pause, go back, and slower. The
// sound of a YouTube video comes from its own player, which stays as a small picture; a file, from the browser's.
// On its own: <SongAudio id audio title notation />, wherever a song is shown.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { songsApi } from "./songs.js";

const YOUTUBE = "https://www.youtube-nocookie.com";
const SPEEDS = [1, 0.75, 0.5];
const LISTEN_MS = 250; // the player tells its state once it is asked to; asked again until it does
const LISTEN_TRIES = 60;
const OTHERS = 4; // recordings tried by themselves when one is not allowed to be heard here
export const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

/** YouTube's player, told what to do and heard from. `heard({ time, length, playing, ended, error })`. */
function Tube({ audio, control, heard }) {
  const frame = useRef(null);
  const answered = useRef(false);
  const post = (message) => frame.current?.contentWindow?.postMessage(JSON.stringify(message), YOUTUBE);
  const send = (func, ...args) => post({ event: "command", func, args });
  control.current = { play: () => send("playVideo"), pause: () => send("pauseVideo"), seek: (at) => send("seekTo", at, true), speed: (rate) => send("setPlaybackRate", rate) };
  useEffect(() => {
    const listen = (event) => {
      if (event.origin !== YOUTUBE || event.source !== frame.current?.contentWindow) return;
      let data;
      try {
        data = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
      } catch {
        return;
      }
      answered.current = true;
      if (data?.event === "onError") return heard({ error: true });
      const info = data?.info;
      if (!info || typeof info !== "object") return;
      heard({
        ...(typeof info.currentTime === "number" && { time: info.currentTime }),
        ...(info.duration > 0 && { length: info.duration }),
        ...(typeof info.playerState === "number" && { playing: info.playerState === 1 || info.playerState === 3, ended: info.playerState === 0 }),
      });
    };
    addEventListener("message", listen);
    return () => removeEventListener("message", listen);
  }, []);
  const loaded = () => {
    let tries = 0;
    const ask = () => {
      if (answered.current || tries++ > LISTEN_TRIES || !frame.current) return;
      post({ event: "listening", id: audio.id, channel: "widget" });
      setTimeout(ask, LISTEN_MS);
    };
    ask();
  };
  const query = new URLSearchParams({ autoplay: "1", playsinline: "1", controls: "0", rel: "0", enablejsapi: "1", origin: location.origin });
  return html`<span class="sa-tube"><iframe ref=${frame} title="Reproductor de YouTube" src=${`${YOUTUBE}/embed/${audio.id}?${query}`} allow="autoplay; encrypted-media" referrerpolicy="strict-origin-when-cross-origin" onLoad=${loaded}></iframe></span>`;
}

function File({ audio, control, heard }) {
  const player = useRef(null);
  control.current = { play: () => player.current?.play().catch(() => {}), pause: () => player.current?.pause(), seek: (at) => { player.current.currentTime = at; }, speed: (rate) => { player.current.playbackRate = rate; } };
  const tell = ({ target }) => heard({ time: target.currentTime, playing: !target.paused, ended: target.ended, ...(Number.isFinite(target.duration) && { length: target.duration }) });
  return html`<audio ref=${player} src=${audio.url} autoplay onTimeUpdate=${tell} onPlay=${tell} onPause=${tell} onEnded=${tell} onLoadedMetadata=${tell} onError=${() => heard({ error: true })}></audio>`;
}

export function SongAudio({ id, audio: kept, title }) {
  const [audio, setAudio] = useState(kept);
  const [open, setOpen] = useState(false); // its player is here
  const [choosing, setChoosing] = useState(false);
  const [now, setNow] = useState({});
  const [speed, setSpeed] = useState(1);
  const control = useRef(null);
  const name = (one) => one && (one.id || one.url);
  const mute = useRef([]); // the ones YouTube does not let be heard here: only its player knows
  const trial = useRef(null); // one of the others, kept once it sounds
  useEffect(() => { setAudio(kept); }, [name(kept)]);
  useEffect(() => {
    if (trial.current !== name(audio)) setOpen(false);
    setNow({});
    setSpeed(1);
  }, [name(audio)]);
  const another = async () => {
    mute.current.push(name(audio));
    try {
      if (audio.kind === "youtube" && mute.current.length <= OTHERS) {
        const { found } = await songsApi(`/${id}/audio`, "POST", {});
        const next = found.find((one) => one.sure && !mute.current.includes(one.id));
        if (next) {
          trial.current = next.id;
          return setAudio(next);
        }
      }
    } catch {
      // it is said below
    }
    setOpen(false);
    toast("Esa grabación no se deja oír aquí. Elige otra.");
  };
  const heard = (told) => {
    if (told.error) return another();
    if (told.playing && trial.current === name(audio)) {
      trial.current = null;
      songsApi(`/${id}/audio`, "PUT", { audio }).catch(() => {}); // next time it starts with this one
    }
    setNow((old) => ({ ...old, ...told }));
  };
  const toggle = () => {
    if (!open) return setOpen(true);
    if (now.playing) control.current.pause();
    else control.current.play();
  };
  const seek = (at) => {
    control.current?.seek(at);
    setNow((old) => ({ ...old, time: at }));
  };
  const chosen = (next) => {
    mute.current = [];
    setAudio(next);
    setChoosing(false);
  };
  const length = now.length || audio?.seconds || 0;
  const next = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length];
  return html`<div class=${`card sa-bar${open ? " open" : ""}`}>
      ${audio
        ? html`<button type="button" class="round sa-play" aria-label=${now.playing ? "Pausar" : "Oír la canción"} onClick=${toggle}><${Icon} name=${now.playing ? "pause" : "play"} /></button>
          ${open && html`<${audio.kind === "file" ? File : Tube} key=${name(audio)} audio=${audio} control=${control} heard=${heard} />`}
          <span class="sa-text"><b>${audio.title || title}</b><small>${audio.by}${length > 0 && !open ? ` · ${clock(length)}` : ""}</small></span>
          ${open && html`<button type="button" class="round" aria-label="10 segundos atrás" title="10 segundos atrás" onClick=${() => seek(Math.max(0, (now.time || 0) - 10))}><${Icon} name="undo" /></button>`}
          <button type="button" class="round" aria-label="Elegir otra grabación" title="Otra grabación" onClick=${() => setChoosing(true)}><${Icon} name="list" /></button>
          ${open && length > 0 && html`<div class="sa-seek"><span>${clock(now.time || 0)}</span><input type="range" min="0" max=${Math.floor(length)} value=${Math.floor(now.time || 0)} aria-label="Momento de la canción" aria-valuetext=${clock(now.time || 0)} onChange=${(event) => seek(Number(event.target.value))} /><span>${clock(length)}</span>
            <button type="button" class="btn small sa-speed" aria-label=${`Velocidad ${speed}. Cambiar a ${next}`} title="Más despacio" onClick=${() => { control.current.speed(next); setSpeed(next); }}>${String(speed).replace(".", ",")}×</button></div>`}`
        : html`<${Icon} name="headphones" /><span class="sa-text"><b>Sin grabación</b><small>Para oír cómo es mientras miras los acordes</small></span><button type="button" class="btn small" onClick=${() => setChoosing(true)}>Buscar</button>`}
    </div>
    ${choosing && html`<${Recordings} id=${id} title=${title} audio=${audio} onChosen=${chosen} onClose=${() => setChoosing(false)} />`}`;
}

function Recordings({ id, title, audio, onChosen, onClose }) {
  const [asked, setAsked] = useState(title);
  const [found, setFound] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const turn = useRef(0);
  const attempt = async (run) => {
    const mine = ++turn.current;
    setBusy(true);
    setProblem("");
    try {
      await run(() => mine === turn.current);
    } catch (error) {
      if (mine === turn.current) setProblem(error.message);
    }
    if (mine === turn.current) setBusy(false);
  };
  const search = () => attempt(async (still) => {
    const words = asked.trim() === title ? "" : asked.trim();
    const answer = await songsApi(`/${id}/audio`, "POST", { words });
    if (still()) setFound(answer.found);
  });
  const choose = (one) => attempt(async () => {
    const answer = await songsApi(`/${id}/audio`, "PUT", { audio: one });
    onChosen(answer.songs.find((song) => song.id === id)?.audio || null);
  });
  const link = /^https?:\/\/\S+$/i.test(asked.trim());
  useEffect(() => {
    search();
    return () => { turn.current++; };
  }, []);
  return html`<${Sheet} expanded title="Grabaciones" subtitle="Escribe qué buscar, o pega un enlace" label="Elegir la grabación" onClose=${onClose} className="sf-sheet">
    <form class="sf-search" onSubmit=${(event) => { event.preventDefault(); if (link) choose(asked.trim()); else search(); }}>
      <input type="search" value=${asked} maxlength="400" aria-label="Qué buscar, o un enlace" enterkeyhint="search" onInput=${(event) => setAsked(event.target.value)} />
      <button class="round" aria-label=${link ? "Usar el enlace" : "Buscar"} disabled=${busy || !asked.trim()}><${Icon} name=${link ? "check" : "search"} /></button>
    </form>
    ${busy && !found && html`<p class="card empty" role="status">Buscando grabaciones…</p>`}
    ${problem && html`<p class="card empty" role="alert">${problem}</p>`}
    ${found && !found.length && !busy && html`<p class="card empty">No hay ninguna. Prueba con otras palabras.</p>`}
    ${found?.length > 0 && html`<ul class="sf-list">${found.map((one) => html`<li key=${one.id}><button type="button" class="card sf-one" disabled=${busy} aria-pressed=${String(audio?.id === one.id)} onClick=${() => choose(one)}>
      <span class="grow"><b>${one.title}</b><small>${one.by}</small></span><span class="sf-fit"><small>${clock(one.seconds)}</small></span>${audio?.id === one.id && html`<${Icon} name="check" />`}</button></li>`)}</ul>`}
    ${audio && html`<button type="button" class="btn small quiet sf-all" disabled=${busy} onClick=${() => choose(null)}><${Icon} name="trash" />Sin grabación</button>`}
  <//>`;
}
