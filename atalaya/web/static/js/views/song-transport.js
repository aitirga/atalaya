// The leader and the rehearsal desk share the same audio clock and controls.
import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { pulses } from "../songs-arrangement.js";
import { playBand } from "../songs-band.js";
import { validVolume } from "../songs-volume.js";
import { readPref, toast, writePref } from "../store.js";
import { FloatingMixer } from "./song-arranger.js";
import { Monitor, useSongOutput } from "./song-output.js";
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
  return { scope, setScope, playing, cursor, volume, countIn, error, output, config, play, stop, mix, refresh, repeat, hold };
}

/** Always visible above both the stand and the arrangement. */
export function Transport({ plan, index, band, measuring, notation, loop, start, available, mix, reset, disableBacking, ready = true }) {
  const [mixing, setMixing] = useState(false);
  const trigger = useRef(null);
  const { scope, playing, cursor } = band;
  const practicing = loop && (loop.partial || loop.step > 0);
  const section = cursor?.section ?? (scope === "song" ? 0 : index);
  const current = plan.parts[section];
  const bar = cursor?.bar ?? loop?.first ?? start?.bar ?? 0;
  const bpm = cursor?.bpm ?? loop?.initial;
  const first = cursor?.count;
  const beats = pulses(plan.meter);
  const chords = cursor?.chords ?? current.bars[bar];
  const chord = cursor?.chord ?? 0;
  const followingPart = band.repeat ? current : plan.parts[section + 1];
  const nextBar = cursor?.queued ?? (bar === loop?.last ? current.bars[loop.first] : current.bars[bar + 1] ?? followingPart?.bars[0]);
  const label = (name) => name ? showChord(name, notation) : "—";
  const status = first ? "Entrada" : label(chords[chord]);
  const following = chords[chord + 1] ?? nextBar?.[0];
  const next = first ? label(chords[0]) : (following || nextBar ? label(following) : null);
  return html`<section class="sa-transport" aria-label=${reset ? "Reproducción en directo" : "Reproducción de ensayo"}>
    <div class="sa-now">
      <div class="sa-chord">
        <small>${band.repeat && html`<${Icon} name="repeat" />`}<b>${current.name} ·</b><i> ${bar + 1}/${current.bars.length}</i></small>
        <div class="sa-chord-line">
          <strong data-long=${String(status.length > 8)}>${status}</strong>
          <span>${next ? html`Después · <b>${next}</b>` : "Final"}</span>
        </div>
      </div>
      <div class="sa-beats" aria-label=${`${beats} pulsos por compás`}>
        ${Array.from({ length: beats }, (_, i) => html`<i data-active=${String(cursor?.beat === i)}></i>`)}
      </div>
      <${Monitor} volume=${band.volume} change=${(volume) => band.config({ volume })} />
      <button type="button" class="sa-mix-open" ref=${trigger} aria-expanded=${String(mixing)} aria-label="Mezclador"
        title="Mezclador" disabled=${!ready} onClick=${() => setMixing(!mixing)}><${Icon} name="settings" /><span>Mezcla</span></button>
      <button type="button" class="sg-primary sa-play" aria-pressed=${String(playing)} disabled=${!playing && (!ready || measuring || !available)} onClick=${() => band.play(loop, start)}>
        <${Icon} name=${playing ? "stop" : "play"} />${playing ? "Parar" : "Tocar"}
      </button>
      ${practicing && html`<div class="sa-loop-cue">
        <span>${loop.first === loop.last ? `Compás ${loop.first + 1}` : `Compases ${loop.first + 1}–${loop.last + 1}`}${cursor && !first ? ` · Vuelta ${cursor.lap}` : ""}</span>
        <b>${bpm}${bpm < plan.bpm ? ` → ${plan.bpm}` : ""} BPM</b>
      </div>`}
    </div>
  </section>
  ${mixing && html`<${FloatingMixer} plan=${plan} section=${section} locked=${measuring || playing && !!loop?.step}
    trigger=${trigger} dismiss=${() => setMixing(false)}
    band=${band} reset=${reset} disableBacking=${disableBacking} mix=${mix} />`}`;
}
