// Try a complete backing against the selected part. Previews never enter
// rehearsal history, automatic saving, or the choice to show a band live.
import { html, useMemo, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Portal, Sheet } from "../sheet.js";
import { audible } from "../songs-band.js";
import { makeBase } from "../songs-bases.js";
import { BASSES, METERS, applyBase, arrangePart, intensityOf, maxSwing, styleOf, stylesFor } from "../songs-styles.js";
import { AuditionCue, useAudition } from "./song-audition.js";
import { Bases } from "./song-bases.js";
import { Monitor, MutedMonitor } from "./song-output.js";

const groups = [
  { value: "drums", label: "Batería" }, { value: "duo", label: "Batería y bajo" },
  { value: "band", label: "Grupo" }, { value: "keep", label: "Mis pistas" },
];
const intensity = ["Suave", "Media", "Alta"].map((label, value) => ({ label, value }));

export function BassPicker({ value = "root", change, label = "Movimiento del bajo" }) {
  return html`<div class="sa-bass-picker">
    <${Pills} label=${label} wrap options=${BASSES.map(({ value, label }) => ({ value, label }))} value=${value} onChange=${change} />
    <small>${BASSES.find((one) => one.value === value)?.hint}</small>
  </div>`;
}

function RhythmPicture({ rows }) {
  return html`<span class="sa-picture" aria-hidden="true">${rows.map((row) =>
    html`<span>${[...row].map((hit) => html`<i data-hit=${hit}></i>`)}</span>`)}</span>`;
}

export function StyleBrowser({ plan, part, notation, band, close, accept, generate }) {
  const first = styleOf(part, plan.meter) ?? stylesFor(plan.meter)[0];
  const current = useMemo(() => makeBase("Parte actual", plan, part), [plan, part]);
  const [settings, configure] = useState(() => ({
    style: first, group: part.on.slice(1).some(Boolean) ? "keep" : "duo",
    energy: intensityOf(part, first), all: false, adapt: true, tempo: false, fills: part.fills ?? true,
    bass: part.bass ?? first.bass, swing: part.swing ?? first.swing, vary: !!part.vary,
  }));
  const audition = useAudition(band);
  const { picked, stop, error, volume } = audition;
  const comparing = picked?.key === "before";
  const exit = () => { stop(); close(); };
  const make = (config) => {
    const { style } = config;
    const all = config.all || style.meter !== plan.meter;
    const parts = plan.parts.map((one) => {
      if (!all && one !== part) return one;
      if (style.pattern) return applyBase(one, style, config);
      return arrangePart(one, style, { ...config, adapt: all && config.adapt });
    });
    return { parts, bpm: config.tempo ? style.bpm : plan.bpm, meter: style.meter,
      ...(plan.pickup < METERS[style.meter].cells && { pickup: plan.pickup }) };
  };
  const selected = (next) => next.parts.find((one) => one.id === part.id);
  const play = (next, label) => audition.listen(next, selected(next), "after", label);
  const update = (patch, listen = !!picked) => {
    const next = { ...settings, ...patch };
    configure(next);
    if (listen) play(make(next), next.style.name);
  };
  const pick = (style) => update({ style, bass: style.bass, swing: style.swing,
    ...(settings.style.pattern && { vary: !!part.vary, fills: part.fills ?? true, tempo: false }) });
  const recall = (style) => {
    const { bass, swing, fills, vary } = style.pattern;
    update({ style, bass, swing, fills, vary, tempo: false, useLevels: false, keepTracks: false });
  };
  const { style, group, bass, energy, fills, vary, swing, tempo } = settings;
  const custom = !!style.pattern;
  const changedMeter = plan.meter !== style.meter;
  const all = changedMeter || settings.all;
  const next = useMemo(() => make(settings), [settings, plan, part]);
  const take = selected(next);
  const canPlay = audible(take);
  const withBass = take.on[1] && take.bars.some((bar) => bar.length);
  return html`<${Portal}><${Sheet} label="Estilos de acompañamiento" title="Estilos de acompañamiento"
      subtitle=${`${part.name} · ${next.bpm} BPM · ${style.meter}`} expanded onClose=${exit}>
    <div class="sa-styles">
      <div class="sa-style-head">
        <${Pills} label="Compás del estilo" options=${[...Object.keys(METERS), { value: "mine", label: "Mis bases" }]}
          value=${custom ? "mine" : style.meter} onChange=${(meter) => meter === "mine" ? recall(current) : pick(stylesFor(meter)[0])} />
        ${!custom && !changedMeter && html`<button type="button" class="btn small" onClick=${() => { stop(); generate(style.id); }}><${Icon} name="sparkles" />Variaciones</button>`}
      </div>
      ${custom ? html`<${Bases} current=${current} selected=${style} pick=${recall} />
        ${style !== current && html`<label class="sr-check"><input type="checkbox" checked=${settings.keepTracks}
          onChange=${() => update({ keepTracks: !settings.keepTracks })} />Conservar mis pistas activas</label>
          <label class="sr-check"><input type="checkbox" checked=${settings.useLevels}
            onChange=${() => update({ useLevels: !settings.useLevels })} />Usar también los volúmenes de la base</label>`}` :
        html`<div class="sa-presets" role="group" aria-label="Estilos">
        ${stylesFor(style.meter).map((one) => html`<button type="button" key=${one.id} aria-pressed=${String(style === one)}
          aria-label=${one.name} onClick=${() => pick(one)}>
          <strong>${one.name}</strong><small>${one.bpm} BPM</small>
          <${RhythmPicture} rows=${one.rows} />
        </button>`)}
      </div>
      <div class="sa-style-section">
        <strong>Instrumentos</strong>
        <${Pills} label="Instrumentos del estilo" options=${groups} wrap value=${group} onChange=${(group) => update({ group })} />
        ${!part.bars.some((bar) => bar.length) ? html`<p class="sg-note">Sin acordes en esta parte solo sonará la batería.</p>` :
          group === "keep" ? html`<p class="sg-note">Conserva las pistas activas de cada parte.</p>` :
          group === "band" && html`<p class="sg-note">Batería, bajo y guitarra con cuerdas o fondo según la parte.</p>`}
      </div>`}
      ${withBass && html`<div class="sa-style-section"><strong>Bajo</strong>
        <${BassPicker} value=${bass} change=${(bass) => update({ bass })} /></div>`}
      ${!custom && html`<div class="sa-style-head"><strong>Intensidad</strong>
        <${Pills} label="Intensidad" options=${intensity} value=${energy} onChange=${(energy) => update({ energy })} /></div>`}
      ${maxSwing(style.meter) > 50 && html`<label class="sa-swing">Swing
        <input type="range" min="50" max=${maxSwing(style.meter)} value=${swing} onInput=${(e) => update({ swing: +e.target.value }, false)}
          onChange=${(e) => update({ swing: +e.target.value })} />
        <output>${swing === 50 ? "Recto" : `${swing} %`}</output></label>`}
      <label class="sr-check"><input type="checkbox" checked=${fills} onChange=${() => update({ fills: !fills })} />Remates de batería cada cuatro compases y al final</label>
      <label class="sr-check"><input type="checkbox" checked=${vary} onChange=${() => update({ vary: !vary })} />Variar batería, bajo y guitarra en los compases pares</label>
      ${vary && take.bars.length < 2 && html`<p class="sg-note">Esta parte tiene un solo compás. Las variaciones se oyen a partir del segundo.</p>`}
      <label class="sr-check"><input type="checkbox" checked=${tempo} onChange=${() => update({ tempo: !tempo })} />
        Usar ${style.bpm} BPM en toda la canción</label>
      ${!changedMeter && html`<${Pills} label="Aplicar estilo a" value=${all} onChange=${(all) => update({ all })}
          options=${[{ value: false, label: "Esta parte" }, { value: true, label: "Toda la canción" }]} />`}
      ${all && !custom && html`<label class="sr-check"><input type="checkbox" checked=${settings.adapt}
        onChange=${() => update({ adapt: !settings.adapt })} />Aligerar intro, puentes y final y reforzar estribillos</label>`}
      <button type="button" class="btn quiet" onClick=${exit}>Cerrar sin cambios</button>
      <div class="sa-style-footer">
        ${changedMeter && html`<small>Al pasar a ${style.meter} cambian todas las partes. Se mantienen los acordes y el número de compases.</small>`}
        ${!canPlay && html`<small>Activa pistas con volumen para escuchar esta parte.</small>`}
        ${(error || band.output.warning) && html`<p class="sg-warn" role="alert">${error || band.output.warning}</p>`}
        ${picked && html`<${AuditionCue} audition=${audition} notation=${notation} />
          ${audible(part) && html`<button type="button" class="btn small sa-compare" aria-pressed=${String(comparing)}
            onClick=${() => comparing ? play(next, style.name) : audition.listen(plan, part, "before", "Mi arreglo")}>
            ${comparing ? `Volver a ${style.name}` : "Comparar con mi arreglo"}</button>`}`}
        ${picked ? html`<${Monitor} volume=${band.volume} label="Volumen de la prueba" change=${volume} />` :
          html`<${MutedMonitor} volume=${band.volume} change=${volume} />`}
        <div class="sa-style-actions"><button type="button" class="btn" aria-label=${picked ? "Parar prueba" : "Escuchar estilo"} disabled=${!picked && !canPlay}
          onClick=${() => picked ? stop() : play(next, style.name)}>
          <${Icon} name=${picked ? "stop" : "play"} />${picked ? "Parar" : "Escuchar"}</button>
          <button type="button" class="sg-primary" onClick=${() => { stop(); accept(next); }}>${all ? "Aplicar a toda la canción" : "Aplicar a esta parte"}</button>
        </div>
      </div>
    </div>
  <//><//>`;
}
