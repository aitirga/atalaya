// Ensayo: a private arrangement and an audio transport, independent of the shared stand. The words have the screen:
// one bar over them, and what is changed now and then opens on top without moving them.
import { html, useEffect, useLayoutEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { showChord } from "../../songbook/model.js";
import { setPianoLevel } from "../chord-sound.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import {
  MAX_BARS, MAX_PARTS, PART_BARS, barCount, changeMeter, copyPart, duration, fromSheet, mixPlan, newPart, patternFor, practiceFor, resizeBars, sheetCues, splitPart,
} from "../songs-arrangement.js";
import { audible, exportBand } from "../songs-band.js";
import { findBar, followEdits, linkSheet } from "../songs-cues.js";
import { useLead } from "../songs-lead.js";
import { useListening } from "../songs-listen.js";
import { MIN_BPM, MAX_BPM } from "../songs-pulse.js";
import { toast } from "../store.js";
import { BarEditor, FloatingMixer, Generator, Mixer, Parts, countOf } from "./song-arranger.js";
import { Drawer } from "./song-drawer.js";
import { lastPractice, rememberPractice, useEdition } from "./song-edition.js";
import { FollowButton, heard, useFollowProblems } from "./song-follow.js";
import { Groove } from "./song-groove.js";
import { PracticeSheet, SpotSwitch, ViewMenu, useView } from "./song-practice-sheet.js";
import { StyleBrowser } from "./song-styles.js";
import { METERS, styleOf } from "../songs-styles.js";
import { MidiButton } from "./song-midi.js";
import { Output } from "./song-output.js";
import { useTempoInput } from "./song-rhythm.js";
import { Transport, listeningSettings, useBand, useLiveBacking } from "./song-transport.js";
import { Walk } from "./songs.js";

const timeOf = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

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

function LoopControls({ part, notation, loop, update, bpm, disabled }) {
  const { first, last, initial, step } = loop;
  const choices = () => part.bars.map((bar, i) =>
    html`<option value=${i}>${i + 1} · ${bar.length ? showChord(bar[0], notation) : "—"}</option>`);
  return html`<section class="sa-loop" aria-label="Ajustes del bucle">
    <div class="sa-loop-row">
      <label>Desde<select aria-label="Primer compás del bucle" value=${first} disabled=${disabled}
        onChange=${(e) => update({ first: +e.target.value, last: Math.max(last, +e.target.value) })}>${choices()}</select></label>
      <label>Hasta<select aria-label="Último compás del bucle" value=${last} disabled=${disabled}
        onChange=${(e) => update({ last: +e.target.value, first: Math.min(first, +e.target.value) })}>${choices()}</select></label>
      <button type="button" class="btn small" disabled=${disabled || !(loop.partial || step)} aria-label="Restablecer bucle"
        onClick=${() => update(null)}><${Icon} name="refresh" /><span>Restablecer</span></button>
    </div>
    <label class="sr-check"><input type="checkbox" checked=${step > 0} disabled=${disabled || bpm === MIN_BPM}
      onChange=${(e) => update({ step: e.target.checked ? 4 : 0 })} />Subir el tempo en cada vuelta</label>
    ${step > 0 && html`<div class="sa-loop-row">
      <label class="sa-loop-speed">Empezar a ${initial} BPM
        <input type="range" min=${MIN_BPM} max=${bpm - 1} aria-label="Tempo inicial en BPM" disabled=${disabled || bpm === MIN_BPM + 1}
          value=${initial} style=${{ "--fill": (initial - MIN_BPM) / Math.max(1, bpm - 1 - MIN_BPM) }}
          onInput=${(e) => update({ initial: +e.target.value })} /></label>
      <label>Por vuelta<select aria-label="Incremento por vuelta" value=${step} disabled=${disabled}
        onChange=${(e) => update({ step: +e.target.value })}>
        ${[2, 4, 6, 8].map((n) => html`<option value=${n}>+${n} BPM</option>`)}
      </select></label>
    </div>`}
    <p class="sg-note">${bpm === MIN_BPM ? "Ya estás al tempo mínimo. " : ""}El arreglo y el WAV conservan todos los compases a ${bpm} BPM.</p>
  </section>`;
}

function Setup({ plan, part, band, tempo, notation, changeMeterTo, mark, canSplit, maxBars, piano, loop, updateLoop }) {
  const [expanded, expand] = useState(false);
  const { scope, playing, cursor } = band;
  const { measuring, tap, detect, help } = tempo;
  const locked = measuring || playing && !!loop?.step;
  const number = (cursor?.number ?? 0) + 1;
  return html`<div class="sa-setup card">
    <div class="sa-setup-row">
      <div class="sa-transport-main">
        <${Pills} label="Qué tocar" disabled=${playing} value=${scope} onChange=${band.setScope} options=${[
          { value: "part", label: "En bucle", icon: "repeat" }, { value: "here", label: "Desde aquí" }, { value: "song", label: "Canción" },
        ]} />
      </div>
      <div class="sa-tempo">
        <select aria-label="Compás del arreglo" disabled=${playing || measuring} value=${plan.meter} onChange=${(e) => changeMeterTo(e.target.value)}>
          ${Object.keys(METERS).map((meter) => html`<option value=${meter}>${meter}</option>`)}
        </select>
        <div class="sa-tempo-value"><output>${plan.bpm} <small>BPM</small></output>
          <input type="range" min=${MIN_BPM} max=${MAX_BPM} aria-label="Tempo en BPM" disabled=${locked} value=${plan.bpm}
            style=${{ "--fill": (plan.bpm - MIN_BPM) / (MAX_BPM - MIN_BPM) }} onInput=${(e) => tempo.tempo(+e.target.value)} />
        </div>
        <div class="sa-tempo-actions">
          <button type="button" class="btn small" aria-label="Mitad de tempo" disabled=${playing || measuring || plan.bpm < MIN_BPM * 2} onClick=${() => tempo.tempo(plan.bpm / 2)}>½</button>
          <button type="button" class="btn small" aria-label="Doble de tempo" disabled=${playing || measuring || plan.bpm > MAX_BPM / 2} onClick=${() => tempo.tempo(plan.bpm * 2)}>×2</button>
          <button type="button" class="btn small" disabled=${locked} onClick=${tap}><${Icon} name="pulse" />Marcar</button>
          <button type="button" class="btn small" disabled=${playing} onClick=${detect}><${Icon} name="mic" />${measuring ? "Cancelar" : "Detectar"}</button>
        </div>
      </div>
    </div>
    <div class="sa-live" data-playing=${String(playing)}>
      ${!playing && html`<p class="sg-note" role="status">${help} ${plan.meter === "6/8" ? "En 6/8 marca dos pulsos grandes." : ""}</p>`}
      ${!playing && loop && html`<button type="button" class="btn small sa-loop-open" aria-expanded=${String(expanded)}
        onClick=${() => expand(!expanded)}><${Icon} name="repeat" />Ajustar bucle</button>`}
      ${!playing && piano}
      ${playing && loop?.partial && html`<p class="sg-note">Para cambiar los compases del bucle, pulsa Parar.</p>`}
      ${cursor && !cursor.count && !loop?.partial && html`<div class="sa-mark sg-row">
        <span>${`Compás ${number} de ensayo`}</span>
        ${scope === "part" && number <= maxBars && number !== part.bars.length && html`<button type="button" class="btn small" onClick=${() => mark(false)}>Fijar ${number} ${number === 1 ? "compás" : "compases"}</button>`}
        ${canSplit && cursor.bar + 1 < plan.parts[cursor.section].bars.length && html`<button type="button" class="btn small" onClick=${() => mark(true)}>Dividir tras el compás ${cursor.bar + 1}</button>`}
      </div>`}
    </div>
    ${loop && expanded && html`<${LoopControls} part=${part} notation=${notation} bpm=${plan.bpm} loop=${loop} update=${updateLoop} disabled=${playing || measuring} />`}
  </div>`;
}

/** Set once and left alone: how it is heard here and what leaves this device. */
function Listening({ plan, band, measuring, reset, auto, automatic }) {
  const { playing, countIn, output, config } = band;
  const [sure, setSure] = useState(false);
  return html`<section class="sa-listen card">
    <div class="sa-heading"><h3>Escucha y descarga</h3><${Download} plan=${plan} disabled=${measuring || !plan.parts.some(audible)} /></div>
    <div class="sa-listen-row">
      <label class="sr-check"><input type="checkbox" checked=${countIn} disabled=${playing} onChange=${(e) => config({ countIn: e.target.checked })} /> Entrada de un compás</label>
    </div>
    <p class="sg-note">Puedes subir el volumen de escucha hasta el 600 % con el botón del altavoz. Toca el porcentaje para volver al 100 %. Si el sonido se distorsiona, baja el nivel.</p>
    <${Output} output=${output} disabled=${playing} />
    <details class="sa-options"><summary>Opciones del arreglo</summary>
      <label class="sr-check"><input type="checkbox" checked=${auto} onChange=${(e) => automatic(e.target.checked)} />Guardar automáticamente en Atalaya</label>
      <p class="sg-note">${auto ? "Al tocar o editar, el arreglo queda guardado para la próxima vez." : "Guarda con el botón Guardar. Los cambios se quedan en este navegador hasta entonces."} Esta preferencia se aplica a los ensayos de este navegador.</p>
      <p class="sg-note">El WAV incluye todas las partes y sus volúmenes, sin la entrada. El volumen de escucha solo se usa al tocar. Los cambios del arreglo se guardan aparte de la letra y los acordes de la hoja.</p>
      ${reset && html`<button type="button" class="btn small" data-sure=${sure || null} disabled=${playing || measuring}
        onClick=${() => { if (sure) reset(); setSure(!sure); }} onBlur=${() => setSure(false)}><${Icon} name="refresh" />${sure ? "¿Volver a empezar desde la hoja?" : "Volver a importar las partes de la hoja"}</button>`}
    </details>
  </section>`;
}

/** Undo and redo of the arrangement, where it is changed: the ones of the words are another thing. */
function History({ editor, step }) {
  return html`<button type="button" class="round" aria-label="Deshacer arreglo" title="Deshacer" disabled=${!editor.canUndo} onClick=${() => step(editor.undo)}><${Icon} name="undo" /></button>
    <button type="button" class="round" aria-label="Rehacer arreglo" title="Rehacer" disabled=${!editor.canRedo} onClick=${() => step(editor.redo)}><${Icon} name="redo" /></button>`;
}

const SILENT = { frame: () => null, sheet: () => null };

function Desk({ id, song, notation, editor, rhythm, band, practice, workspace, lead, save, pending, step, finish, walk }) {
  const { plan, selected, change } = editor;
  const backing = useLiveBacking(id);
  const at = band.cursor;
  useEffect(() => {
    if (!at || at.count || !band.volume || editor.conflict || editor.hold || editor.unsaved && !editor.auto) return;
    const active = plan.parts[at.section];
    if (active && audible({ ...active, bars: [at.chords] })) backing.played();
  }, [at, band.volume]);
  const index = plan.parts.findIndex((one) => one.id === selected);
  const part = plan.parts[index], count = barCount(plan);
  const [settings, configure] = useState(practice);
  const match = settings?.selected === selected && settings.length === part.bars.length;
  const loop = band.scope === "part" ? practiceFor(part, plan.bpm, match ? settings : {}) : null;
  const [place, setPlace] = useState(() => match && Number.isInteger(practice.startBar) && practice.startBar >= 0
    ? { id: selected, bar: practice.startBar } : null);
  const start = band.scope === "here" && place?.id === selected && place.bar < part.bars.length ? place : null;
  const updateLoop = (edits) => configure({ ...(match && edits ? settings : {}), ...edits, selected, length: part.bars.length });
  useLayoutEffect(() => {
    if (!match) { updateLoop(null); return; }
    const { first, last, initial, step, length } = settings;
    rememberPractice(id, { selected, scope: band.scope, startBar: start?.bar, length, first, last, initial, step });
  }, [selected, part.bars.length, settings, band.scope, start]);
  const range = loop ? part.bars.slice(loop.first, loop.last + 1) : part.bars.slice(start?.bar || 0);
  const available = band.scope === "song" ? plan.parts.some(audible) :
    audible({ ...part, bars: range }) || (!loop && plan.parts.slice(index + 1).some(audible));
  const [generating, generate] = useState(false);
  const [browsing, browse] = useState(false);
  const [capture, setCapture] = useState(null);
  const box = useRef(null);
  const [taking, take] = useState(false); // the keys are writing chords, not playing the song
  const ear = useListening({ paused: taking || !!(workspace?.editing || workspace?.adding || workspace?.details), ...(workspace ? { song, inset: [10, 14], frame: () => box.current?.firstElementChild,
    sheet: () => box.current?.querySelector(".sb-sheet") } : { ...SILENT, song: null }), say: () => {} });
  useFollowProblems(ear);
  useEffect(() => {
    if (!band.playing) return undefined;
    ear.backing(true);
    return () => ear.backing(false);
  }, [band.playing]);
  const said = heard(ear);
  const tempo = useTempoInput(ear, (bpm) => {
    const current = editor.read();
    if (bpm !== current.bpm) {
      change({ ...current, bpm }, selected, "tempo");
      band.refresh();
    }
  }, (mic) => setCapture({ id: selected, meter: plan.meter, row: mic.groove(plan.meter) }));
  const canSplit = plan.parts.length < MAX_PARTS;
  const room = MAX_BARS - count;
  const canDuplicate = canSplit && room >= part.bars.length;
  const maxBars = Math.min(PART_BARS, room + part.bars.length);
  const setParts = (parts, choice = selected) => { band.stop(); setPlace(null); change({ ...plan, parts }, choice); };
  const patch = (edits, stroke, structural = false) => {
    if (structural) { band.stop(); setPlace(null); }
    const latest = editor.read();
    change({ ...latest, parts: latest.parts.map((one) => one.id === selected ? { ...one, ...edits } : one) }, selected, stroke && `${selected}/${stroke}`);
    if (!structural) band.mix(!edits.on && !edits.levels);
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
    setPlace(null);
    if (band.scope === "part" && selected !== ident) band.stop();
    editor.select(ident);
  };
  const reset = () => {
    const initial = fromSheet(song, rhythm);
    change(initial.plan, initial.plan.parts[0].id);
    if (initial.overflow || initial.unread) toast("Comprueba los acordes y el número de partes importadas.");
  };
  const groove = capture?.id === selected && capture.meter === plan.meter && capture.row;
  const withAccents = (row) => {
    const rows = [...part.rows];
    rows[2] = row;
    return { rows, on: [true, ...part.on.slice(1)] };
  };
  const applyGroove = () => {
    patch(withAccents(groove));
    setCapture(null);
  };
  const acceptMidi = ({ chords, variation, bpm, groove }) => {
    if (chords) {
      const bars = chords.map((name) => [name]);
      if (variation) insert({ ...copyPart(part, "MIDI"), bars });
      else patch({ bars }, null, true);
    } else if (groove) {
      const parts = plan.parts.map((one) => one === part ? { ...part, ...withAccents(groove) } : one);
      change({ ...plan, bpm, parts });
      setCapture(null);
    } else if (plan.bpm !== bpm) change({ ...plan, bpm });
  };
  const view = useView();
  const { wide, setWide } = view;
  const desk = useRef(null), trigger = useRef(null);
  const [open, setOpen] = useState(null); // over the sheet: "rhythm" | "settings" | "mixer"
  const [settled, settle] = useState(false); // Ajustes stays alive once opened
  const show = (what) => {
    finish();
    if (what && open !== what) workspace?.close();
    if (what === "settings") settle(true);
    setOpen(what === open ? null : what);
  };
  const shut = () => show(null);
  // Going to the words puts away what is over them.
  const away = !!(workspace?.editing || workspace?.details || workspace?.adding || wide);
  useEffect(() => { if (away) shut(); }, [away]);
  const cues = useMemo(() => workspace && sheetCues(song), [song]);
  const links = useMemo(() => cues && linkSheet(plan, cues), [plan, cues]);
  const { leads, heard: there } = useLead({ ear, band, links, plan, loop });
  const previous = useRef(cues);
  useLayoutEffect(() => {
    const before = previous.current;
    previous.current = cues;
    if (!before || !workspace.local || editor.conflict) return;
    const updated = followEdits(plan, before, cues);
    if (updated === plan) return;
    if (updated.parts.some((one, i) => one.bars.length !== plan.parts[i].bars.length)) {
      band.stop();
      setPlace(null);
    }
    change(updated, selected, "sheet");
  }, [cues]);
  const position = band.cursor?.section ?? (band.scope === "song" ? 0 : index);
  const bar = band.cursor?.bar ?? loop?.first ?? start?.bar ?? 0;
  const seek = (section, row, chord) => {
    const at = findBar(links, position, section, row, chord);
    if (!at) return toast("Esta parte de la hoja no está en el arreglo.");
    const from = { id: plan.parts[at.section].id, bar: at.bar };
    editor.select(from.id);
    band.setScope("here");
    setPlace(from);
    if (band.playing) band.play(null, from, true);
  };
  const link = links?.[index];
  const mix = (at, edits, stroke, all) => {
    if (edits.bpm) return tempo.tempo(edits.bpm);
    const current = editor.read();
    const next = mixPlan(current, at, edits, all);
    if (next === current) return;
    change(next, selected, stroke && `${all ? "all" : current.parts[at].id}/${stroke}`);
    band.mix(!!(edits.base || edits.style));
  };
  const apply = (next, stroke) => {
    change(next, selected, stroke && `groove/${stroke}`);
    band.mix(true);
  };
  const history = html`<${History} editor=${editor} step=${step} />`;
  const locked = tempo.measuring || band.playing && !!loop?.step;
  const controls = html`
    <div class="sa-quick">
      <button type="button" class="btn small sa-browse" aria-label="Estilos de acompañamiento" disabled=${tempo.measuring}
        onClick=${() => { band.stop(); browse(true); }}><${Icon} name="pulse" />Estilo de esta parte <span>${styleOf(part, plan.meter)?.name || "Propio"}</span></button>
      <button type="button" class="btn small" aria-label="Mezclador" title="Volumen de cada instrumento, sobre la hoja" onClick=${() => show("mixer")}><${Icon} name="settings" />Mezcla</button>
    </div>
    <${Setup} plan=${plan} part=${part} band=${band} tempo=${tempo} notation=${notation}
      piano=${html`<${MidiButton} songId=${id} editor=${editor} taking=${take} disabled=${tempo.measuring} part=${part} meter=${plan.meter}
        notation=${notation} limit=${maxBars} extra=${canSplit ? room : 0} accept=${acceptMidi} />`} loop=${loop} updateLoop=${updateLoop}
      changeMeterTo=${(meter) => change(changeMeter(plan, meter))} mark=${mark} canSplit=${canSplit} maxBars=${maxBars} />
    ${editor.info?.unread > 0 && html`<p class="sg-warn">${editor.info.unread} acordes sin reconocer. Revisa los compases vacíos.</p>`}
    ${editor.info?.overflow && html`<p class="sg-warn">La hoja supera la capacidad del arreglo. Se han importado solo las primeras partes.</p>`}
    <${Parts} plan=${plan} total=${`${countOf(count)} · ${timeOf(duration(plan))}`} selected=${selected} cursor=${band.cursor} select=${select} add=${add} canAdd=${canSplit && room > 0} />
    ${link && !link.exact && !link.split && html`<div class="sa-different sg-row">
      <span class="sg-note">«${part.name}» tiene compases propios. La hoja conserva sus acordes.</span>
      <button type="button" class="btn small" disabled=${band.playing || tempo.measuring || link.cue.bars.length > maxBars}
        onClick=${() => patch({ bars: link.cue.bars }, null, true)}>Usar acordes de la hoja</button>
    </div>`}
    <div class="sa-editors">
      <${Mixer} part=${part} meter=${plan.meter} patch=${patch} measuring=${tempo.measuring} generate=${() => { band.stop(); generate(true); }} />
      <${BarEditor} key=${part.id} part=${part} index=${index} length=${plan.parts.length} maxBars=${maxBars} notation=${notation} loop=${loop}
        cursor=${band.cursor?.section === index && !band.cursor.count ? band.cursor : null} patch=${patch} move=${move} remove=${remove}
        canDuplicate=${canDuplicate} duplicate=${() => insert(copyPart(part))} groove=${groove} applyGroove=${applyGroove} />
    </div>
    ${editor.info && html`<p class="sg-note sa-origin">Punto de partida editable. Hemos asignado un compás por acorde de la hoja y cuatro vacíos a cada parte sin acordes.${song.capo ? ` Se ha aplicado la cejilla de ${song.capo} semitonos.` : ""}</p>`}
    <div class="sa-switches card">
      ${workspace && html`<${SpotSwitch} view=${view} />`}
      <label class="sr-check" title="Mostrar los controles de acompañamiento al dirigir esta canción en este dispositivo">
        <input type="checkbox" aria-label="Acompañamiento en directo" checked=${backing.on} onChange=${(e) => backing.set(e.target.checked)} />Llevar este acompañamiento a En directo</label>
    </div>
    <${Listening} plan=${plan} band=${band} measuring=${tempo.measuring} reset=${song.sections && reset}
      auto=${editor.auto} automatic=${editor.automatic} />`;
  return html`<div class="sa-desk" ref=${desk} data-sheet=${workspace ? "" : null} data-wide=${wide ? "" : null}>
    <${Transport} label="Reproducción de ensayo" plan=${plan} index=${index} band=${band} measuring=${tempo.measuring} notation=${notation}
      loop=${loop} start=${start} heard=${there} available=${available} lead=${lead}
      warning=${`Activa alguna pista con volumen y comprueba los acordes de ${loop?.partial ? "los compases seleccionados" : "esta parte"}.`}
      before=${html`<${FollowButton} ear=${ear} small />`}
      rhythm=${{ trigger, open: open === "rhythm", toggle: () => show("rhythm") }}
      menu=${workspace && ((close) => html`${walk && html`<${Walk} id=${id} />`}
        <${ViewMenu} view=${view} seek=${seek} close=${close} expand=${() => { workspace.close(); setWide(true); }} />`)}>
      ${workspace && !wide && workspace.tools}
      ${workspace && !wide && pending && open !== "settings" && save}
      ${workspace && !wide && html`<button type="button" class="btn small sa-settings" aria-label="Ajustes" title="Ajustes del arreglo" aria-expanded=${String(open === "settings")}
        onClick=${() => show("settings")}><${Icon} name="settings" /></button>`}
      ${wide && html`<button type="button" class="btn small" aria-label="Reducir atril" title="Volver al ensayo" onClick=${() => setWide(false)}><${Icon} name="shrink" /></button>`}
    <//>
    <div class="sa-workspace">
    ${workspace && html`<${PracticeSheet} song=${song} notation=${notation} workspace=${{ ...workspace, ear, box }} desk=${desk} view=${view}
      link=${links[position]} bar=${bar} band=${band} seek=${seek} />`}
    ${said && html`<p class="sa-said" role="status">${said}</p>`}
    ${open === "rhythm" && html`<${Groove} plan=${plan} band=${band} song=${song} leads=${leads} locked=${locked} apply=${apply} history=${history}
      more=${() => workspace ? show("settings") : shut()} close=${shut} />`}
    ${!workspace ? html`<div class="sa-controls"><div class="sa-heading"><h3>Ajustes</h3><div class="sg-row">${history}${save}</div></div>${controls}</div>`
      : settled && html`<${Drawer} class="sa-controls" title="Ajustes" subtitle=${part.name} hidden=${open !== "settings"} close=${shut} actions=${html`${history}${save}`}>${controls}<//>`}
    ${workspace?.tray}
    </div>
    ${open === "mixer" && html`<${FloatingMixer} plan=${plan} section=${position} locked=${locked} trigger=${trigger} dismiss=${shut} band=${band} mix=${mix} />`}
    ${browsing && html`<${StyleBrowser} plan=${plan} part=${part} notation=${notation} band=${band} close=${() => browse(false)}
      accept=${(next) => { browse(false); change(next, selected); }}
      generate=${(style) => { browse(false); generate(style); }} />`}
    ${generating && html`<${Generator} id=${id} plan=${plan} part=${part} ai=${editor.ai} canDuplicate=${canDuplicate}
      initialStyle=${typeof generating === "string" ? generating : null}
      band=${band} notation=${notation} close=${() => generate(false)}
      accept=${(take, suffix) => { generate(false); if (suffix) insert(copyPart(take, suffix)); else patch(take); }} />`}
  </div>`;
}

export function Rehearsal({ id, song, notation, home, workspace, openSheet }) {
  const [rhythm] = useState(() => listeningSettings(id));
  const [practice] = useState(() => lastPractice(id));
  const editor = useEdition(id, song, rhythm, notation, practice);
  const band = useBand(editor, rhythm, practice);
  useLayoutEffect(() => { setPianoLevel(band.volume); }, [band.volume]);
  useLayoutEffect(() => () => setPianoLevel(1), []);
  const [typing, setTyping] = useState(false);
  // Another rhythm or tempo is undone without stopping, as it was chosen. With other bars, where it was is not there.
  const bars = () => JSON.stringify(editor.read()?.parts.map((part) => [part.id, part.bars.length]));
  const step = (action) => {
    const before = bars();
    action();
    if (bars() !== before) band.stop();
    else band.mix(true);
  };
  // The number of bars must be committed as a whole (typing "12" should
  // never shorten it to one first). A phone can leave without firing blur.
  const finish = () => {
    const field = document.activeElement;
    if (field?.matches(".sa-bar-editor input")) field.blur();
  };
  useEffect(() => {
    const leave = () => { finish(); editor.flush(true); };
    const hide = () => { if (document.hidden) leave(); };
    document.addEventListener("visibilitychange", hide);
    addEventListener("pagehide", leave);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      removeEventListener("pagehide", leave);
    };
  }, []);
  useEffect(() => {
    const key = (event) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "z" || event.target.closest?.("input, textarea") || document.querySelector('[role="dialog"]')) return;
      if (workspace && !event.target.closest?.(".sa-drawer, .sa-controls, .sa-floating, .se-head")) return;
      event.preventDefault();
      step(event.shiftKey ? editor.redo : editor.undo);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  });
  // Saved by itself, there is nothing to press. The button is for when it is not, or when it is taking too long.
  const waiting = !!editor.plan && (typing || editor.unsaved);
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!waiting || editor.info) return setLate(false);
    const timer = setTimeout(() => setLate(true), 2500);
    return () => clearTimeout(timer);
  }, [waiting, !!editor.info]);
  const saving = workspace && !["saved", "error", "refused"].includes(workspace.status);
  const said = editor.saving ? "Guardando…" : typing ? "Editando…" : editor.status === "loading" ? "Abriendo ensayo…" : editor.status === "failed" ? "No se pudo abrir" : editor.status + (editor.offline ? " · Sin conexión" : "");
  const lead = html`<header class="se-head">
    <a class="btn small" href=${home} aria-label="Volver a las canciones"><${Icon} name="back" /></a>
    <div class="grow"><h2>${song.title || "Sin título"}</h2>
      <span class="sa-status">${saving ? workspace.songStatus : html`<small role="status">${said}</small>`}</span></div>
  </header>`;
  const save = html`<button type="button" class="btn small sa-save" disabled=${!waiting || editor.saving || editor.conflict}
    onClick=${() => { finish(); editor.save(); }}>Guardar</button>`;
  return html`<div class="song-editor sa-rehearsal"
    onInput=${(event) => { if (event.target.matches(".sa-bar-editor input")) setTyping(true); }}
    onBlurCapture=${() => setTyping(false)}>
    ${!editor.plan && html`<section class="sa-transport"><div class="sa-now">${lead}</div></section>`}
    ${!workspace && html`<div class="se-bar">${editor.offline
      ? html`<p class="sg-note">Puedes ensayar y editar aquí. ${editor.auto && !editor.hold ? "Los cambios se sincronizarán al recuperar la conexión." : "Cuando vuelva la conexión, podrás guardar en Atalaya."}</p>`
      : openSheet ? html`<a class="btn small" href=${`${home}/${id}`} onClick=${openSheet}>Abrir la canción</a>`
        : html`<p class="sg-note" role="status">Recuperando la hoja… Puedes seguir ensayando.</p>`}</div>`}
    ${editor.error && html`<p class="sg-warn" role="alert">${editor.error}</p>`}
    ${editor.hold && !editor.conflict && html`<p class="sg-warn" role="status">Guardado automático en pausa. Pulsa Guardar para sustituir la edición de Atalaya por este borrador.</p>`}
    ${editor.status === "failed" && html`<button type="button" class="btn" onClick=${editor.load}>Volver a abrir el ensayo</button>
      ${workspace && html`<div class="sa-workspace"><div>${workspace.tools}${workspace.paper(() => {})}</div>${workspace.tray}</div>`}`}
    ${editor.conflict && html`<div class="sg-warn" role="alert">
      <p>${editor.removed ? "Este arreglo ya no está en Atalaya. Puedes conservar tu copia para volver a guardarla." : "Hay una edición más reciente en otro dispositivo. Puedes abrirla y recuperar tu borrador con Deshacer, o conservar el tuyo para guardarlo después."}</p>
      <div class="sg-row">${!editor.removed && html`<button type="button" class="btn small" onClick=${() => step(() => editor.resolve(false))}>Abrir la guardada</button>`}
        <button type="button" class="btn small" onClick=${() => editor.resolve(true)}>Conservar mi borrador</button></div>
    </div>`}
    ${editor.plan && html`<${Desk} id=${id} song=${song} notation=${notation} editor=${editor} rhythm=${rhythm} band=${band} practice=${practice} workspace=${workspace}
      lead=${lead} save=${save} pending=${waiting && (late || !editor.auto || editor.hold)} step=${step} finish=${finish} walk=${!home.endsWith("/directo")} />`}
  </div>`;
}
