// The leader and the rehearsal desk share the same audio clock and controls.
import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { pulses } from "../songs-arrangement.js";
import { playBand } from "../songs-band.js";
import { rhythmName } from "../songs-groove.js";
import { validVolume } from "../songs-volume.js";
import { readPref, toast, writePref } from "../store.js";
import { Pop } from "./song-drawer.js";
import { Monitor, MutedMonitor, useSongOutput } from "./song-output.js";
import { rhythmSettings } from "./song-rhythm.js";

// A draft, a saved sheet or an audition isn't a decision to bring a band on
// stage. An explicit off survives subsequent rehearsals of this song.
export function useLiveBacking(id) {
  const key = `songs.liveBacking.${id}`;
  const initial = useMemo(() => id && readPref(key), [id]);
  const [choice, setChoice] = useState(null);
  const value = choice && choice.id === id ? choice.value : initial;
  const choose = (next) => {
    writePref(key, next);
    setChoice({ id, value: next });
  };
  return {
    on: value === "on" || value === "played",
    set: (on) => choose(on ? "on" : "off"),
    played: () => { if (!value && !readPref(key)) choose("played"); },
  };
}

export function listeningSettings(id) {
  const base = rhythmSettings(`songs.rhythm.${id}`);
  try {
    const { countIn, volume } = JSON.parse(readPref("songs.monitor"));
    if (typeof countIn === "boolean" && validVolume(volume)) return { ...base, countIn, volume };
  } catch { /* use the practice settings of this song */ }
  return base;
}

export function useBand(editor, rhythm, practice, enabled = true) {
  const [scope, setScope] = useState(["song", "here"].includes(practice?.scope) ? practice.scope : "part");
  const [playing, setPlaying] = useState(false);
  const [repeat, setRepeat] = useState(false);
  const [cursor, setCursor] = useState(null);
  const [volume, setVolume] = useState(rhythm.volume);
  const [countIn, setCountIn] = useState(rhythm.countIn);
  const [error, setError] = useState("");
  const player = useRef(null);
  const leader = useRef(null); // who says how fast the next bar goes, when it is not the arrangement (songs-lead.js)
  const stop = () => {
    player.current?.close();
    player.current = null;
    setPlaying(false);
    setRepeat(false);
    setCursor(null);
  };
  const output = useSongOutput(stop, enabled);
  useEffect(() => { if (output.warning) setError(""); }, [output.warning]);
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  const config = (patch) => {
    if ("volume" in patch) { setVolume(patch.volume); player.current?.volume(patch.volume); }
    if ("countIn" in patch) setCountIn(patch.countIn);
    writePref("songs.monitor", JSON.stringify({ volume, countIn, ...patch }));
  };
  const hold = () => {
    const on = player.current ? player.current.repeat(!repeat) : !repeat;
    if (!repeat && !on) toast("Ya está entrando la siguiente parte.");
    setRepeat(on);
  };
  const refresh = () => player.current?.refresh();
  const mix = (requeue = false) => {
    player.current?.mix();
    if (requeue) refresh();
  };
  const play = (practice, at, jump = false) => {
    if (player.current) {
      stop();
      if (!jump) return;
    }
    setError("");
    const failed = (reason) => {
      stop();
      setError(reason === "sink" ? "La salida elegida no está disponible. Conecta el piano o cambia la salida." : "No se pudo iniciar el audio. Comprueba la salida elegida.");
    };
    try {
      const startId = at?.id ?? (scope === "song" ? editor.plan.parts[0].id : editor.selected);
      let started = false;
      output.claim();
      player.current = playBand({
        read: editor.read, startId, startBar: at?.bar, loop: !at && scope === "part", practice, repeat, countIn: countIn && !jump, volume, sink: output.sink,
        lead: (bar, usual) => leader.current?.(bar, usual),
        position: (at, source) => {
          setCursor({ ...at, pattern: source.parts[at.section] });
          if (!started) { started = true; editor.played(); }
        },
        done: stop, failed,
      });
      setRepeat(repeat);
      setPlaying(true);
    } catch { failed(); }
  };
  const jump = (section, bar) => !!player.current?.jump(section, bar);
  return { leader, jump, scope, setScope, playing, cursor, volume, countIn, error, output, config, play, stop, mix, refresh, repeat, hold };
}

/** What sounds and what comes next, small enough for the bar. */
function Sounding({ plan, section, bar, cursor, following, notation, repeat, loop }) {
  const current = plan.parts[section];
  const chords = cursor?.chords ?? current.bars[bar];
  const chord = cursor?.chord ?? 0;
  const first = cursor?.count;
  const label = (name) => name ? showChord(name, notation) : "—";
  const status = first ? cursor.upbeat ? "¡Entra!" : "Entrada" : label(chords[chord]);
  const after = chords[chord + 1] ?? following?.[0];
  const next = first ? label(chords[0]) : (after || following ? label(after) : null);
  const bpm = cursor?.bpm ?? loop?.initial;
  return html`<div class="sa-chord">
    ${loop ? html`<small class="sa-loop-cue"><i>${loop.first === loop.last ? `Compás ${loop.first + 1}` : `Compases ${loop.first + 1}–${loop.last + 1}`}${cursor && !first ? ` · Vuelta ${cursor.lap}` : ""}</i><b>${bpm}${bpm < plan.bpm ? ` → ${plan.bpm}` : ""} BPM</b></small>`
      : html`<small>${repeat && html`<${Icon} name="repeat" />`}<b>${current.name} ·</b><i> ${bar + 1}/${current.bars.length}</i></small>`}
    <div class="sa-chord-line">
      <strong data-long=${String(status.length > 5)}>${status}</strong>
      <span title=${next ? "Después" : null}>${next ? html`→ <b>${next}</b>` : "Final"}</span>
    </div>
  </div>`;
}

/** The only bar above the words, in Ensayo and En directo. `plan` is null when there is nothing to play. What is not
 * needed while playing is behind «⋯» (`menu`), and each thing that opens says which one it is. */
export function Transport({ label, plan, index, band, measuring, notation, loop, start, heard, available, warning, ready = true,
  lead, rhythm, menu, before, children }) {
  const [open, setOpen] = useState(null); // "volume" | "menu"
  const loudness = useRef(null), more = useRef(null);
  const { scope, playing, cursor } = band;
  const practicing = loop && (loop.partial || loop.step > 0) ? loop : null;
  const there = practicing ? null : heard; // the piano says where, also for the band to come in
  const section = cursor?.section ?? there?.section ?? (scope === "song" ? 0 : index);
  const current = plan?.parts[section];
  const bar = cursor?.bar ?? there?.bar ?? loop?.first ?? start?.bar ?? 0;
  const followingPart = band.repeat ? current : plan?.parts[section + 1];
  const following = cursor?.queued ?? (bar === loop?.last ? current?.bars[loop.first] : current?.bars[bar + 1] ?? followingPart?.bars[0]);
  const beats = plan ? pulses(plan.meter) : 0;
  const percent = Math.round(band.volume * 100);
  const toggle = (what) => setOpen(open === what ? null : what);
  const close = () => setOpen(null);
  return html`<section class="sa-transport" aria-label=${label}>
    <div class="sa-now" data-playing=${playing ? "" : null}>
      ${lead}
      ${plan && html`<${Sounding} plan=${plan} section=${section} bar=${bar} cursor=${cursor} following=${following} notation=${notation}
        repeat=${band.repeat} loop=${practicing} />
      <button type="button" class="sa-play" aria-pressed=${String(playing)} disabled=${!playing && (!ready || measuring || !available)} onClick=${() => { if (there && !playing) band.setScope("here"); band.play(there ? null : loop, there ?? start, !!there && !playing); }}>
        <${Icon} name=${playing ? "stop" : "play"} /><span>${playing ? "Parar" : "Tocar"}</span>
      </button>`}
      ${before}
      ${plan && rhythm && html`<button type="button" class="btn small sa-rhythm" ref=${rhythm.trigger} aria-expanded=${String(rhythm.open)}
        aria-label=${`Ritmo · ${rhythmName(plan)} · ${plan.bpm} BPM`} title="Ritmo" onClick=${rhythm.toggle}>
        <${Icon} name="pulse" /><span><b>${rhythmName(plan)}</b><small>${Math.round(cursor?.bpm ?? plan.bpm)} BPM</small></span></button>`}
      ${children}
      ${plan && html`<button type="button" class="btn small sa-loudness" ref=${loudness} aria-expanded=${String(open === "volume")} aria-label="Volumen"
        title=${`Volumen · ${percent} %`} onClick=${() => toggle("volume")}><${Icon} name=${percent ? "volume" : "mute"} /><span>${percent} %</span></button>`}
      ${menu && html`<button type="button" class="btn small sa-dots" ref=${more} aria-expanded=${String(open === "menu")} aria-label="Más opciones"
        title="Más opciones" onClick=${() => toggle("menu")}><${Icon} name="more" /></button>`}
      ${beats > 0 && html`<div class="sa-beats" aria-label=${`${beats} pulsos por compás`}>
        ${Array.from({ length: beats }, (_, i) => html`<i data-active=${String(cursor?.beat === i)}></i>`)}
      </div>`}
    </div>
    ${open === "volume" && plan && html`<${Pop} label="Volumen de lo que suena aquí" trigger=${loudness} close=${close}>
      <${Monitor} volume=${band.volume} change=${(volume) => band.config({ volume })} /><//>`}
    ${open === "menu" && menu && html`<${Pop} label="Más opciones de la hoja" trigger=${more} close=${close}>${menu(close)}<//>`}
  </section>
  ${plan && !available && !measuring && html`<p class="sg-warn">${warning}</p>`}
  ${plan && available && html`<${MutedMonitor} volume=${band.volume} change=${(volume) => band.config({ volume })} />`}
  ${(band.output.warning || band.error) && html`<p class="sg-warn" role="alert">${band.output.warning || band.error}</p>`}`;
}
