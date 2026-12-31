// Only the leader loads the rehearsal. The public song and QR don't include a mix.
import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { shiftChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { fromSheet, mixPlan, sheetCues } from "../songs-arrangement.js";
import { audible } from "../songs-band.js";
import { findBar, linkSheet } from "../songs-cues.js";
import { useLead } from "../songs-lead.js";
import { toast } from "../store.js";
import { savedForStage } from "./song-edition.js";
import { FloatingMixer } from "./song-arranger.js";
import { Groove } from "./song-groove.js";
import { Monitor } from "./song-output.js";
import { PracticeSheet, SpotSwitch, ViewMenu, useView } from "./song-practice-sheet.js";
import { Transport, listeningSettings, useBand } from "./song-transport.js";

function transpose(plan, steps) {
  if (!steps) return plan;
  return { ...plan, parts: plan.parts.map((part) => ({ ...part,
    bars: part.bars.map((bar) => bar.map((chord) => shiftChord(chord, steps))),
  })) };
}

// Remount for each song, so switching songs releases the audio and resets the mix.
export function Performance({ song, notation, live, box, ear, roll, returned, backing, room }) {
  const desk = useRef(null), trigger = useRef(null);
  const view = useView();
  const { wide, setWide } = view;
  const [open, setOpen] = useState(null); // over the sheet: "rhythm" | "mixer"
  const shut = () => setOpen(null);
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
  const { leads, heard } = useLead({ ear, band, links, plan });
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
  const apply = (next, requeue = true) => {
    if (next === plan) return;
    current.current = transpose(next, live.steps);
    setMixed(next);
    band.mix(requeue);
  };
  const mix = (at, edits, stroke, all) => apply(mixPlan(plan, at, edits, all), !!(edits.base || edits.style || edits.bpm));
  const available = !!part && (band.repeat ? audible(part) :
    audible({ ...part, bars: part.bars.slice(place?.bar ?? 0) }) || plan.parts.slice(index + 1).some(audible));
  const toggle = () => {
    if (backing.on) band.stop();
    setError(false);
    shut();
    backing.set(!backing.on);
  };
  const switcher = (name, close = () => {}) => html`<button type="button" class=${name} aria-pressed=${String(backing.on)} aria-label="Acompañamiento"
    title=${backing.on ? "Parar y ocultar el acompañamiento" : "Mostrar el acompañamiento"} onClick=${() => { close(); toggle(); }}>
    <${Icon} name=${backing.on ? "check" : "plus"} /><span>Acompañamiento${backing.on && html`<small>Pulsa para quitarlo</small>`}</span></button>`;
  return html`<div class="sa-desk sa-performance" ref=${desk} data-wide=${wide ? "" : null}>
    <${Transport} label="Reproducción en directo" plan=${sounding} index=${index} band=${band} notation=${notation}
      start=${place && { id: part?.id, bar: place.bar }} heard=${heard} available=${available} warning="Activa una pista con volumen en Ritmo, Más ajustes."
      lead=${wide && html`<strong class="sa-song">${song.title}</strong>`}
      before=${sounding ? html`<button type="button" class="btn small sa-hold" aria-pressed=${String(band.repeat)} aria-label="Repetir parte"
          title=${band.repeat ? "Continuar al terminar esta parte" : "Repetir esta parte hasta que lo desactives"} onClick=${band.hold}>
          <${Icon} name="repeat" /><span>${band.repeat ? "En bucle" : "Repetir"}</span></button>`
        : backing.on ? !error && html`<small class="sa-opening" role="status">Abriendo…</small>` : switcher("btn small sa-backing")}
      rhythm=${{ trigger, open: open === "rhythm", toggle: () => setOpen(open === "rhythm" ? null : "rhythm") }}
      menu=${(close) => html`${plan && html`<div class="sa-menu-volume"><${Monitor} volume=${band.volume} change=${(volume) => band.config({ volume })} /></div>`}
        <${ViewMenu} view=${view} seek=${plan && seek} close=${close} expand=${() => setWide(true)} />
        ${plan && html`<${SpotSwitch} view=${view} />`}
        ${backing.on && switcher("sa-option sa-backing", close)}`}>
      ${wide && html`<button type="button" class="btn small" aria-label="Reducir atril" title="Volver a los mandos" onClick=${() => setWide(false)}><${Icon} name="shrink" /></button>`}
    <//>
    ${backing.on && error && html`<div class="sg-warn sg-row" role="alert">No se pudo abrir el ensayo.
      <button type="button" class="btn small" onClick=${() => retry(attempt + 1)}>Reintentar</button></div>`}
    <div class="sa-workspace">
      <${PracticeSheet} song=${song} notation=${notation} workspace=${{ live, ear, box, room, rolling: roll.on }}
        desk=${desk} view=${view} band=${band} link=${links?.[section]}
        bar=${band.cursor?.bar ?? place?.bar ?? 0} seek=${plan && seek} />
      ${plan && open === "rhythm" && html`<${Groove} plan=${plan} band=${band} song=${song} leads=${leads} temporary apply=${(next) => apply(next)}
        more=${() => setOpen("mixer")} close=${shut} />`}
    </div>
    ${plan && open === "mixer" && html`<${FloatingMixer} plan=${sounding} section=${section} trigger=${trigger} dismiss=${shut}
      band=${band} reset=${() => apply(saved)} disableBacking=${toggle} mix=${mix} />`}
  </div>`;
}
