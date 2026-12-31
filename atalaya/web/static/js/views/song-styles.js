// Try a complete backing against the selected part. Previews never enter
// rehearsal history, automatic saving, or the choice to show a band live.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Portal, Sheet } from "../sheet.js";
import { audible, playBand } from "../songs-band.js";
import { BASSES, arrangePart, intensityOf, styleOf, stylesFor } from "../songs-styles.js";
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

export function StyleBrowser({ plan, part, band, close, accept, generate }) {
  const first = styleOf(part, plan.meter) ?? stylesFor(plan.meter)[0];
  const [settings, configure] = useState(() => ({
    style: first, group: part.on.slice(1).some(Boolean) ? "keep" : "duo",
    energy: intensityOf(part, first), all: false, adapt: true, tempo: false, fills: part.fills ?? true,
    bass: part.bass ?? first.bass, swing: part.swing ?? first.swing,
  }));
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const player = useRef(null);
  const stop = () => {
    player.current?.close();
    player.current = null;
    setPlaying(false);
  };
  const exit = () => { stop(); close(); };
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  useEffect(() => { if (band.output.warning) stop(); }, [band.output.warning]);
  const make = (config) => {
    const { style } = config;
    const all = config.all || style.meter !== plan.meter;
    const parts = plan.parts.map((one) => all || one === part
      ? arrangePart(one, style, { ...config, adapt: all && config.adapt }) : one);
    return { parts, bpm: config.tempo ? style.bpm : plan.bpm, meter: style.meter };
  };
  const selected = (next) => next.parts.find((one) => one.id === part.id);
  const play = (next) => {
    stop();
    const take = selected(next);
    if (!audible(take)) return;
    const preview = { ...next, parts: [take] };
    const failed = () => { stop(); setError("Comprueba la salida de audio y prueba otra vez."); };
    try {
      band.output.claim();
      player.current = playBand({ read: () => preview, startId: take.id, countIn: false, loop: true,
        volume: band.volume, sink: band.output.sink, position: () => {}, done: stop, failed });
      setPlaying(true);
    } catch { failed(); }
  };
  const update = (patch, listen = playing) => {
    const next = { ...settings, ...patch };
    setError("");
    configure(next);
    if (listen) play(make(next));
  };
  const pick = (style, listen) => update({ style, bass: style.bass, swing: style.swing }, listen);
  const { style, group, bass, energy, fills, swing, tempo } = settings;
  const changedMeter = plan.meter !== style.meter;
  const all = changedMeter || settings.all;
  const next = make(settings);
  const take = selected(next);
  const canPlay = audible(take);
  const volume = (level) => { band.config({ volume: level }); player.current?.volume(level); };
  const withBass = take.on[1] && take.bars.some((bar) => bar.length);
  return html`<${Portal}><${Sheet} label="Estilos de acompañamiento" title="Estilos de acompañamiento"
      subtitle=${`${part.name} · ${next.bpm} BPM · ${style.meter}`} expanded onClose=${exit}>
    <div class="sa-styles">
      <div class="sa-style-head">
        <${Pills} label="Compás del estilo" options=${["4/4", "3/4", "6/8"].map((value) => ({ value, label: value }))}
          value=${style.meter} onChange=${(meter) => pick(stylesFor(meter)[0])} />
        ${!changedMeter && html`<button type="button" class="btn small" onClick=${() => { stop(); generate(style.id); }}><${Icon} name="sparkles" />Variaciones</button>`}
      </div>
      <div class="sa-presets" role="group" aria-label="Estilos">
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
      </div>
      ${withBass && html`<div class="sa-style-section"><strong>Bajo</strong>
        <${BassPicker} value=${bass} change=${(bass) => update({ bass })} /></div>`}
      <div class="sa-style-head"><strong>Intensidad</strong>
        <${Pills} label="Intensidad" options=${intensity} value=${energy} onChange=${(energy) => update({ energy })} /></div>
      ${style.meter !== "6/8" && html`<label class="sa-swing">Swing
        <input type="range" min="50" max="67" value=${swing} onInput=${(e) => update({ swing: +e.target.value }, false)}
          onChange=${(e) => update({ swing: +e.target.value })} />
        <output>${swing === 50 ? "Recto" : `${swing} %`}</output></label>`}
      <label class="sr-check"><input type="checkbox" checked=${fills} onChange=${() => update({ fills: !fills })} />Remates de batería cada cuatro compases y al final</label>
      <label class="sr-check"><input type="checkbox" checked=${tempo} onChange=${() => update({ tempo: !tempo })} />
        Usar ${style.bpm} BPM en toda la canción</label>
      ${!changedMeter && html`<${Pills} label="Aplicar estilo a" value=${all} onChange=${(all) => update({ all })}
          options=${[{ value: false, label: "Esta parte" }, { value: true, label: "Toda la canción" }]} />`}
      ${all && html`<label class="sr-check"><input type="checkbox" checked=${settings.adapt}
        onChange=${() => update({ adapt: !settings.adapt })} />Aligerar intro, puentes y final y reforzar estribillos</label>`}
      <button type="button" class="btn quiet" onClick=${exit}>Cerrar sin cambios</button>
      <div class="sa-style-footer">
        ${changedMeter && html`<small>Al pasar a ${style.meter} cambian todas las partes. Se mantienen los acordes y el número de compases.</small>`}
        ${!canPlay && html`<small>Activa pistas con volumen para escuchar esta parte.</small>`}
        ${(error || band.output.warning) && html`<p class="sg-warn" role="alert">${error || band.output.warning}</p>`}
        ${playing ? html`<${Monitor} volume=${band.volume} label="Volumen de la prueba" change=${volume} />` :
          html`<${MutedMonitor} volume=${band.volume} change=${volume} />`}
        <div class="sa-style-actions"><button type="button" class="btn" aria-label=${playing ? "Parar prueba" : "Escuchar estilo"} disabled=${!canPlay}
          onClick=${() => playing ? stop() : (setError(""), play(next))}>
          <${Icon} name=${playing ? "stop" : "play"} />${playing ? "Parar" : "Escuchar"}</button>
          <button type="button" class="sg-primary" onClick=${() => { stop(); accept(next); }}>${all ? "Aplicar a toda la canción" : "Aplicar a esta parte"}</button>
        </div>
      </div>
    </div>
  <//><//>`;
}
