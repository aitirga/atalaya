// Only the leader loads the rehearsal. The public song and QR don't include a mix.
import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { shiftChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { fromSheet, sheetCues } from "../songs-arrangement.js";
import { audible } from "../songs-band.js";
import { findBar, linkSheet } from "../songs-cues.js";
import { arrangePart, stylesFor } from "../songs-styles.js";
import { toast } from "../store.js";
import { savedForStage } from "./song-edition.js";
import { PracticeSheet } from "./song-practice-sheet.js";
import { Transport, listeningSettings, useBand } from "./song-transport.js";

function transpose(plan, steps) {
  if (!steps) return plan;
  return { ...plan, parts: plan.parts.map((part) => ({ ...part,
    bars: part.bars.map((bar) => bar.map((chord) => shiftChord(chord, steps))),
  })) };
}

// Remount for each song, so switching songs releases the audio and resets the mix.
export function Performance({ song, notation, live, box, ear, roll, returned, backing }) {
  const desk = useRef(null);
  const [wide, setWide] = useState(false);
  const [rhythm] = useState(() => listeningSettings(song.id));
  const [saved, setSaved] = useState(null);
  const [attempt, retry] = useState(0);
  const [error, setError] = useState(false);
  const [mixed, setMixed] = useState(null);
  const [place, setPlace] = useState(null);
  const plan = backing.on ? mixed ?? saved : null;
  const links = useMemo(() => plan && linkSheet(plan, sheetCues(song)), [plan, song]);
  const sounding = useMemo(() => plan && transpose(plan, live.steps), [plan, live.steps]);
  const current = useRef(sounding);
  current.current = sounding;
  const index = place?.section ?? 0;
  const part = sounding?.parts[index];
  const band = useBand({ plan: sounding, selected: part?.id, read: () => current.current, played: () => {} }, rhythm, { scope: "song" }, backing.on);
  useEffect(() => {
    if (!backing.on || saved) return;
    let active = true;
    setError(false);
    savedForStage(song.id).then((value) => {
      if (active) setSaved(value ?? fromSheet(song, rhythm).plan);
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; };
  }, [attempt, backing.on]);
  useEffect(() => {
    const top = returned(song.id);
    if (top !== null) box.current?.firstElementChild?.scrollTo({ top });
  }, []);
  useEffect(() => {
    if (!band.playing) return;
    ear.backing(true);
    return () => ear.backing(false);
  }, [band.playing]);
  const section = band.cursor?.section ?? index;
  const seek = (sectionIndex, row, chord) => {
    if (!saved) return;
    const at = findBar(links, section, sectionIndex, row, chord);
    if (!at) return toast("Esta parte de la hoja no está en el arreglo.");
    setPlace(at);
    band.setScope("here");
    if (band.playing) band.play(null, { id: plan.parts[at.section].id, bar: at.bar }, true);
  };
  const apply = (next) => {
    current.current = transpose(next, live.steps);
    setMixed(next);
    band.mix();
  };
  const mix = (at, edits, stroke, all) => {
    if (edits.style) {
      const style = stylesFor(plan.meter).find((one) => one.id === edits.style);
      if (style) apply({ ...plan, parts: plan.parts.map((one, i) => all || i === at
        ? arrangePart(one, style, { group: "keep", adapt: all }) : one) });
      return;
    }
    const key = edits.on ? "on" : "levels";
    const changed = edits[key].findIndex((value, i) => value !== plan.parts[at][key][i]);
    if (changed < 0) return;
    const parts = plan.parts.map((one, i) => {
      if (i === at) return { ...one, ...edits };
      if (!all) return one;
      const values = one[key].slice();
      values[changed] = edits[key][changed];
      return { ...one, [key]: values };
    });
    apply({ ...plan, parts });
  };
  const available = !!part && (audible({ ...part, bars: part.bars.slice(place?.bar ?? 0) }) || plan.parts.slice(index + 1).some(audible));
  const toggle = () => {
    if (backing.on) band.stop();
    setError(false);
    backing.set(!backing.on);
  };
  const tools = html`<div class="sa-stage-tools">
    <button type="button" class="btn small sa-backing" aria-pressed=${String(backing.on)} aria-label="Acompañamiento"
      title=${backing.on ? "Parar y ocultar el acompañamiento" : "Mostrar el acompañamiento"} onClick=${toggle}>
      <${Icon} name=${backing.on ? "check" : "plus"} />Acompañamiento</button>
    ${sounding ? html`<small>${sounding.bpm} BPM</small>` : backing.on && !error && html`<small role="status">Abriendo…</small>`}
  </div>`;
  return html`<div class="sa-desk sa-performance" ref=${desk} data-wide=${wide ? "" : null}>
    ${sounding && html`<${Transport} plan=${sounding} index=${index} band=${band} notation=${notation}
      start=${place && { id: part.id, bar: place.bar }} available=${available}
      mix=${mix} reset=${() => apply(saved)} disableBacking=${toggle} />`}
    ${backing.on && error && html`<div class="sg-warn sg-row" role="alert">No se pudo abrir el ensayo.
      <button type="button" class="btn small" onClick=${() => retry(attempt + 1)}>Reintentar</button></div>`}
    <${PracticeSheet} song=${song} notation=${notation} workspace=${{ live, ear, box, tools, rolling: roll.on }}
      desk=${desk} wide=${wide} setWide=${setWide} band=${band} link=${links?.[section]}
      bar=${band.cursor?.bar ?? place?.bar ?? 0} seek=${plan && seek} available=${!plan || available} />
  </div>`;
}
