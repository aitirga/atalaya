// Ensayo: a private arrangement and an audio transport, independent of the shared stand.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import {
  MAX_BARS, MAX_PARTS, PART_BARS, barCount, changeMeter, copyPart, duration, fromSheet, newPart, patternFor, pulses, resizeBars, splitPart,
} from "../songs-arrangement.js";
import { audible, exportBand, playBand } from "../songs-band.js";
import { MIN_BPM, MAX_BPM } from "../songs-pulse.js";
import { readPref, toast, writePref } from "../store.js";
import { BarEditor, Generator, Mixer, Parts, chordText } from "./song-arranger.js";
import { useEdition } from "./song-edition.js";
import { Output, useSongOutput } from "./song-output.js";
import { rhythmSettings, useTempoInput } from "./song-rhythm.js";

const timeOf = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

function useBand(editor, rhythm) {
  const [scope, setScope] = useState("part");
  const [playing, setPlaying] = useState(false);
  const [cursor, setCursor] = useState(null);
  const [volume, setVolume] = useState(rhythm.volume);
  const [countIn, setCountIn] = useState(rhythm.countIn);
  const [error, setError] = useState("");
  const player = useRef(null);
  const stop = () => {
    player.current?.close();
    player.current = null;
    setPlaying(false);
    setCursor(null);
  };
  const output = useSongOutput(stop);
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  const config = (patch) => {
    if ("volume" in patch) { setVolume(patch.volume); player.current?.volume(patch.volume); }
    if ("countIn" in patch) setCountIn(patch.countIn);
    writePref("songs.monitor", JSON.stringify({ volume, countIn, ...patch }));
  };
  const play = () => {
    if (player.current) return stop();
    setError("");
    const failed = (reason) => {
      stop();
      setError(reason === "sink" ? "La salida elegida no está disponible. Conecta el piano o cambia la salida." : "No se pudo iniciar el audio. Comprueba la salida elegida.");
    };
    try {
      const startId = scope === "song" ? editor.plan.parts[0].id : editor.selected;
      player.current = playBand({
        read: editor.read, startId, loop: scope === "part", countIn, volume, sink: output.sink,
        position: setCursor, done: stop, failed,
      });
      setPlaying(true);
    } catch { failed(); }
  };
  return { scope, setScope, playing, cursor, volume, countIn, error, output, config, play, stop, mix: () => player.current?.mix() };
}

function Download({ plan, disabled }) {
  const job = useRef(null);
  const [progress, setProgress] = useState(null);
  useEffect(() => () => job.current?.abort(), []);
  const download = async () => {
    if (job.current) return job.current.abort();
    const controller = new AbortController();
    job.current = controller;
    setProgress(0);
    try {
      const wav = await exportBand(plan, (at, total) => setProgress(Math.round(at * 100 / total)), controller.signal);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(wav);
      link.download = `ensayo-${plan.bpm}bpm-${barCount(plan)}-compases.wav`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    } catch (error) {
      if (!controller.signal.aborted) toast("No se pudo exportar la mezcla. Prueba con menos compases.");
    } finally { job.current = null; setProgress(null); }
  };
  return html`<button type="button" class="btn small" disabled=${progress === null && disabled} aria-busy=${String(progress !== null)}
    title="Exportar la mezcla completa sin entrada" onClick=${download}><${Icon} name="download" />${progress === null ? "WAV" : `Cancelar · ${progress} %`}</button>`;
}

function Transport({ plan, part, index, band, tempo, notation, changeMeterTo, mark, canSplit, maxBars, reset }) {
  const { scope, playing, cursor, volume, countIn, output, config } = band;
  const { measuring, tap, detect, help } = tempo;
  const full = plan.parts.some(audible);
  const available = scope === "song" ? full : scope === "part" ? audible(part) : plan.parts.slice(index).some(audible);
  const current = plan.parts[cursor?.section ?? (scope === "song" ? 0 : index)];
  const bar = cursor?.bar ?? 0;
  const number = cursor?.number + 1;
  const first = cursor?.count;
  const beats = pulses(plan.meter);
  const status = first ? "Entrada" : chordText(current.bars[bar], notation) || "—";
  const next = current.bars[bar + 1] ?? (scope === "part" ? current.bars[0] : plan.parts[(cursor?.section ?? (scope === "song" ? 0 : index)) + 1]?.bars[0]);
  const [sure, setSure] = useState(false);
  return html`<section class="sa-transport card" aria-label="Reproducción de ensayo">
    <div class="sa-now">
      <div class="sa-chord">
        <small>${current.name} · ${bar + 1}/${current.bars.length}</small>
        <strong>${status}</strong>
        <span>${first ? "Prepárate" : next ? `Después · ${chordText(next, notation) || "—"}` : "Último compás"}</span>
      </div>
      <div class="sa-beats" aria-label=${`${beats} pulsos por compás`}>
        ${Array.from({ length: beats }, (_, i) => html`<i data-active=${String(cursor?.beat === i)}></i>`)}
      </div>
      <button type="button" class="sg-primary sa-play" aria-pressed=${String(playing)} disabled=${!playing && (measuring || !available)} onClick=${band.play}>
        <${Icon} name=${playing ? "stop" : "play"} />${playing ? "Parar" : "Tocar"}
      </button>
    </div>
    <div class="sa-transport-main">
      <${Pills} label="Qué tocar" disabled=${playing} value=${scope} onChange=${band.setScope} options=${[
        { value: "part", label: "En bucle", icon: "repeat" }, { value: "here", label: "Desde aquí" }, { value: "song", label: "Canción" },
      ]} />
      <label class="sr-check"><input type="checkbox" checked=${countIn} disabled=${playing} onChange=${(e) => config({ countIn: e.target.checked })} /> Entrada de un compás</label>
      <label class="sa-volume"><${Icon} name="volume" /><input type="range" min="0" max="100" aria-label="Volumen de escucha" value=${Math.round(volume * 100)} onInput=${(e) => config({ volume: +e.target.value / 100 })} /></label>
    </div>
    ${cursor && !first && html`<div class="sa-mark sg-row">
      <span>${`Compás ${number} de ensayo`}</span>
      ${scope === "part" && number <= maxBars && number !== part.bars.length && html`<button type="button" class="btn small" onClick=${() => mark(false)}>Fijar ${number} ${number === 1 ? "compás" : "compases"}</button>`}
      ${canSplit && bar + 1 < current.bars.length && html`<button type="button" class="btn small" onClick=${() => mark(true)}>Dividir tras el compás ${bar + 1}</button>`}
    </div>`}
    <div class="sa-tempo">
      <select aria-label="Compás del arreglo" disabled=${playing || measuring} value=${plan.meter} onChange=${(e) => changeMeterTo(e.target.value)}>
        ${["4/4", "3/4", "6/8"].map((meter) => html`<option value=${meter}>${meter}</option>`)}
      </select>
      <div class="sa-tempo-value"><output>${plan.bpm} <small>BPM</small></output>
        <input type="range" min=${MIN_BPM} max=${MAX_BPM} aria-label="Tempo en BPM" disabled=${playing || measuring} value=${plan.bpm} onInput=${(e) => tempo.tempo(+e.target.value)} />
      </div>
      <div class="sa-tempo-actions">
        <button type="button" class="btn small" aria-label="Mitad de tempo" disabled=${playing || measuring || plan.bpm < MIN_BPM * 2} onClick=${() => tempo.tempo(plan.bpm / 2)}>½</button>
        <button type="button" class="btn small" aria-label="Doble de tempo" disabled=${playing || measuring || plan.bpm > MAX_BPM / 2} onClick=${() => tempo.tempo(plan.bpm * 2)}>×2</button>
        <button type="button" class="btn small" disabled=${playing || measuring} onClick=${tap}><${Icon} name="pulse" />Marcar</button>
        <button type="button" class="btn small" disabled=${playing} onClick=${detect}><${Icon} name="mic" />${measuring ? "Cancelar" : "Detectar"}</button>
      </div>
    </div>
    ${!playing && html`<p class="sg-note" role="status">${help} ${plan.meter === "6/8" ? "En 6/8 marca dos pulsos grandes." : ""}</p>`}
    ${!available && html`<p class="sg-warn">Activa alguna pista con volumen y comprueba los acordes de esta parte.</p>`}
    ${band.error && html`<p class="sg-warn" role="alert">${band.error}</p>`}
    <div class="sa-summary">
      <${Output} output=${output} disabled=${playing} />
      <div class="sg-row"><span>${barCount(plan)} compases · ${timeOf(duration(plan))}</span><${Download} plan=${plan} disabled=${!full || measuring} /></div>
    </div>
    <details class="sa-options"><summary>Opciones del arreglo</summary>
      <p class="sg-note">El WAV incluye todas las partes y sus volúmenes, sin la entrada. El volumen de escucha solo se usa al tocar. El arreglo es independiente de la hoja.</p>
      <button type="button" class="btn small" data-sure=${sure || null} disabled=${playing || measuring}
        onClick=${() => { if (sure) reset(); setSure(!sure); }} onBlur=${() => setSure(false)}><${Icon} name="refresh" />${sure ? "¿Volver a empezar desde la hoja?" : "Volver a importar las partes de la hoja"}</button>
    </details>
  </section>`;
}

function Desk({ id, song, notation, editor, rhythm, band }) {
  const { plan, selected, change } = editor;
  const index = plan.parts.findIndex((one) => one.id === selected);
  const part = plan.parts[index], count = barCount(plan);
  const [generating, generate] = useState(false);
  const [capture, setCapture] = useState(null);
  const tempo = useTempoInput(null, (bpm) => {
    const current = editor.read();
    if (bpm !== current.bpm) change({ ...current, bpm }, selected, "tempo");
  }, (mic) => setCapture({ id: selected, meter: plan.meter, row: mic.groove(plan.meter) }));
  const canSplit = plan.parts.length < MAX_PARTS;
  const room = MAX_BARS - count;
  const canDuplicate = canSplit && room >= part.bars.length;
  const maxBars = Math.min(PART_BARS, room + part.bars.length);
  const setParts = (parts, choice = selected) => { band.stop(); change({ ...plan, parts }, choice); };
  const patch = (edits, stroke, structural = false) => {
    if (structural) band.stop();
    const latest = editor.read();
    change({ ...latest, parts: latest.parts.map((one) => one.id === selected ? { ...one, ...edits } : one) }, selected, stroke && `${selected}/${stroke}`);
    if (!structural) band.mix();
  };
  const insert = (made) => setParts([...plan.parts.slice(0, index + 1), made, ...plan.parts.slice(index + 1)], made.id);
  const add = () => {
    const fresh = newPart(patternFor(plan.meter));
    insert({ ...fresh, bars: fresh.bars.slice(0, room) });
  };
  const move = (offset) => {
    const parts = [...plan.parts];
    parts.splice(index, 1);
    parts.splice(index + offset, 0, part);
    setParts(parts);
  };
  const remove = () => {
    const parts = plan.parts.filter((one) => one.id !== selected);
    setParts(parts, parts[Math.min(index, parts.length - 1)].id);
  };
  const mark = (split) => {
    const { section, bar, number } = band.cursor;
    if (!split) return patch({ bars: resizeBars(part.bars, number + 1) }, null, true);
    const parts = [...plan.parts];
    const pair = splitPart(parts[section], bar + 1);
    parts.splice(section, 1, ...pair);
    setParts(parts, pair[1].id);
  };
  const select = (ident) => {
    if (band.scope === "part" && selected !== ident) band.stop();
    editor.select(ident);
  };
  const reset = () => {
    const initial = fromSheet(song, rhythm);
    change(initial.plan, initial.plan.parts[0].id);
    if (initial.overflow || initial.unread) toast("Comprueba los acordes y el número de partes importadas.");
  };
  const groove = capture?.id === selected && capture.meter === plan.meter && capture.row;
  const applyGroove = () => {
    const rows = [...part.rows];
    rows[2] = groove;
    patch({ rows, on: [true, ...part.on.slice(1)] });
    setCapture(null);
  };
  return html`<div class="sa-desk">
    <${Transport} plan=${plan} part=${part} index=${index} band=${band} tempo=${tempo} notation=${notation}
      changeMeterTo=${(meter) => change(changeMeter(plan, meter))} mark=${mark} canSplit=${canSplit} maxBars=${maxBars} reset=${reset} />
    ${editor.info && html`<p class="sg-note sa-origin">Punto de partida editable. Hemos asignado un compás por acorde de la hoja y cuatro vacíos a cada parte sin acordes.${song.capo ? ` Se ha aplicado la cejilla de ${song.capo} semitonos.` : ""}</p>`}
    ${editor.info?.unread > 0 && html`<p class="sg-warn">${editor.info.unread} acordes sin reconocer. Revisa los compases vacíos.</p>`}
    ${editor.info?.overflow && html`<p class="sg-warn">La hoja supera la capacidad del arreglo. Se han importado solo las primeras partes.</p>`}
    <${Parts} plan=${plan} selected=${selected} cursor=${band.cursor} select=${select} add=${add} canAdd=${canSplit && room > 0} />
    <div class="sa-editors">
      <${BarEditor} key=${part.id} part=${part} index=${index} length=${plan.parts.length} maxBars=${maxBars} notation=${notation}
        playingBar=${band.cursor?.section === index && !band.cursor.count ? band.cursor.bar : -1} patch=${patch} move=${move} remove=${remove}
        canDuplicate=${canDuplicate} duplicate=${() => insert(copyPart(part))} groove=${groove} applyGroove=${applyGroove} />
      <${Mixer} part=${part} meter=${plan.meter} patch=${patch} measuring=${tempo.measuring} generate=${() => { band.stop(); generate(true); }} />
    </div>
    ${generating && html`<${Generator} id=${id} plan=${plan} part=${part} ai=${editor.ai} canDuplicate=${canDuplicate}
      volume=${band.volume} sink=${band.output.sink} close=${() => generate(false)}
      accept=${(take, suffix) => { generate(false); if (suffix) insert(copyPart(take, suffix)); else patch(take); }} />`}
  </div>`;
}

export function Rehearsal({ id, song, notation, home, modes }) {
  const [rhythm] = useState(() => {
    const base = rhythmSettings(`songs.rhythm.${id}`);
    try {
      const { countIn, volume } = JSON.parse(readPref("songs.monitor"));
      if (typeof countIn === "boolean" && Number.isFinite(volume) && volume >= 0 && volume <= 1) return { ...base, countIn, volume };
    } catch { /* use the practice settings of this song */ }
    return base;
  });
  const editor = useEdition(id, song, rhythm);
  const band = useBand(editor, rhythm);
  const step = (action) => { band.stop(); action(); };
  useEffect(() => {
    const key = (event) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "z" || event.target.closest?.("input, textarea, [role=dialog]")) return;
      event.preventDefault();
      step(event.shiftKey ? editor.redo : editor.undo);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });
  return html`<div class="song-editor sa-rehearsal">
    <header class="se-head">
      <a class="round" href=${home} aria-label="Volver a las canciones"><${Icon} name="back" /></a>
      <div class="grow"><h2>${song.title || "Sin título"}</h2><small role="status">${editor.saving ? "Guardando…" : editor.status === "loading" ? "Abriendo ensayo…" : editor.status === "failed" ? "Sin conexión" : editor.status}</small></div>
      <button type="button" class="round" aria-label="Deshacer arreglo" disabled=${!editor.canUndo} onClick=${() => step(editor.undo)}><${Icon} name="undo" /></button>
      <button type="button" class="round" aria-label="Rehacer arreglo" disabled=${!editor.canRedo} onClick=${() => step(editor.redo)}><${Icon} name="redo" /></button>
      <button type="button" class="btn small" disabled=${!editor.unsaved || editor.saving || editor.conflict} onClick=${editor.save}>Guardar</button>
    </header>
    <div class="se-bar">${modes}</div>
    ${editor.error && html`<p class="sg-warn" role="alert">${editor.error}</p>`}
    ${editor.status === "failed" && html`<button type="button" class="btn" onClick=${editor.load}>Volver a abrir el ensayo</button>`}
    ${editor.conflict && html`<div class="sg-warn" role="alert">
      <p>Hay una edición más reciente en otro dispositivo. Puedes abrirla y recuperar tu borrador con Deshacer, o conservar el tuyo para guardarlo después.</p>
      <div class="sg-row"><button type="button" class="btn small" onClick=${() => step(() => editor.resolve(false))}>Abrir la guardada</button>
        <button type="button" class="btn small" onClick=${() => editor.resolve(true)}>Conservar mi borrador</button></div>
    </div>`}
    ${editor.plan && html`<${Desk} id=${id} song=${song} notation=${notation} editor=${editor} rhythm=${rhythm} band=${band} />`}
  </div>`;
}
