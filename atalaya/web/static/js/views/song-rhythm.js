// The same practice controls in the editor and on the live stand. Nothing here is shared
// with the audience. The stand's microphone takes precedence over a temporary measurement.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Portal, Sheet } from "../sheet.js";
import { MIC_PROBLEMS, useSongMic } from "../songs-listen.js";
import { MIN_BPM, MAX_BPM, tapTempo } from "../songs-pulse.js";
import { PATTERNS, DRUMS, division, editHit, exportRhythm, playRhythm } from "../songs-rhythm.js";
import { METERS } from "../songs-styles.js";
import { validVolume } from "../songs-volume.js";
import { readPref, writePref } from "../store.js";
import { Monitor, MutedMonitor, Output, useSongOutput } from "./song-output.js";

export function rhythmSettings(key) {
  try {
    const { pattern, bpm, volume, countIn } = JSON.parse(readPref(key));
    const base = PATTERNS.find((one) => one.name === pattern.name);
    if (base && Array.isArray(pattern.rows) && pattern.rows.length === DRUMS.length &&
        pattern.rows.every((row) => typeof row === "string" && row.length === base.rows[0].length && /^[012]+$/.test(row)) &&
        Number.isInteger(bpm) && bpm >= MIN_BPM && bpm <= MAX_BPM && validVolume(volume)) {
      return { pattern: { ...base, rows: pattern.rows }, bpm, volume, countIn: !!countIn };
    }
  } catch {
    // No preferences yet, or an older format.
  }
  return { pattern: PATTERNS[0], bpm: 100, volume: 0.55, countIn: true };
}

function download(pattern, bpm, bars) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(exportRhythm(pattern, bpm, bars));
  link.download = `ritmo-${pattern.name.toLowerCase()}-${bpm}bpm-${bars}.wav`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);
}

function Grid({ pattern, playing, player, update }) {
  const [step, setStep] = useState(-1);
  useEffect(() => {
    if (!playing) return void setStep(-1);
    const timer = setInterval(() => setStep(player.current?.step() ?? -1), 40);
    return () => clearInterval(timer);
  }, [playing]);
  const parts = division(pattern);
  return html`<div class="sr-grid" style=${{ "--steps": pattern.rows[0].length }}>
    <span></span>${[...pattern.rows[0]].map((_, i) => html`<b class=${step === i ? "active" : ""}>${i % parts ? "·" : 1 + i / parts}</b>`)}
    ${pattern.rows.map((row, drum) => html`<span>${DRUMS[drum]}</span>${[...row].map((hit, i) => html`<button type="button" disabled=${playing} data-hit=${hit}
      aria-label=${`${DRUMS[drum]}, paso ${i + 1}, ${["silencio", "golpe", "acento"][hit]}`} onClick=${() => update({ pattern: editHit(pattern, drum, i) })}>${["", "•", "›"][hit]}</button>`)}`)}
  </div>`;
}

export function useTempoInput(ear, change, capture) {
  const [message, setMessage] = useState("");
  const taps = useRef([]);
  const mic = useSongMic();
  const measuring = mic.state !== "off";
  const shared = ear && ear.state !== "off";
  const tempo = (n) => {
    setMessage("");
    change(Math.round(Math.min(MAX_BPM, Math.max(MIN_BPM, n))));
  };
  const useBeat = (value) => {
    tempo(value);
    setMessage(`Pulso detectado a ${value} BPM. Ajusta la velocidad si ha contado subdivisiones.`);
  };
  useEffect(() => {
    if (!mic.bpm) return;
    capture?.(mic);
    useBeat(mic.bpm);
    mic.stop();
  }, [mic.bpm]);
  useEffect(() => {
    if (mic.state !== "on") return undefined;
    const timeout = setTimeout(() => {
      mic.stop();
      setMessage("No distingo el pulso. Prueba con golpes regulares o márcalo aquí.");
    }, 14000);
    return () => clearTimeout(timeout);
  }, [mic.state]);
  const detect = () => {
    taps.current = [];
    setMessage("");
    if (shared) return ear.bpm && useBeat(ear.bpm);
    if (measuring) mic.stop();
    else mic.start();
  };
  const tap = () => {
    const heard = tapTempo(taps.current, performance.now() / 1000);
    if (heard) tempo(heard);
    setMessage(heard ? `Has marcado ${heard} BPM.` : "Sigue marcando el pulso al menos tres veces.");
  };
  const listening = mic.state === "opening" ? "Abriendo el micrófono…" : "Toca al menos cinco pulsos regulares. El audio se analiza aquí y se descarta.";
  const help = shared && !ear.bpm ? "El atril ya escucha. Toca varios pulsos regulares." : "Marca el pulso con el dedo o toca para que el micro lo mida.";
  return { measuring, shared, tempo, tap, detect, help: measuring ? listening : message || MIC_PROBLEMS[mic.problem] || help };
}

function Controls({ ear, config, update, playing, player, toggle, error, output }) {
  const { pattern, bpm, volume, countIn } = config;
  const [bars, setBars] = useState(8);
  const { measuring, shared, tempo, tap, detect, help } = useTempoInput(ear, (bpm) => update({ bpm }));
  const empty = pattern.rows.every((row) => /^0+$/.test(row));
  return html`<div class="sr-controls">
    <div class="sr-tempo">
      <button type="button" class="btn" aria-label="Mitad de tempo" disabled=${playing || measuring || bpm < 2 * MIN_BPM} onClick=${() => tempo(bpm / 2)}>½</button>
      <button type="button" class="btn" aria-label="Un BPM menos" disabled=${playing || measuring || bpm === MIN_BPM} onClick=${() => tempo(bpm - 1)}>−</button>
      <output>${bpm} <small>BPM</small></output>
      <button type="button" class="btn" aria-label="Un BPM más" disabled=${playing || measuring || bpm === MAX_BPM} onClick=${() => tempo(bpm + 1)}>+</button>
      <button type="button" class="btn" aria-label="Doble de tempo" disabled=${playing || measuring || bpm > MAX_BPM / 2} onClick=${() => tempo(bpm * 2)}>×2</button>
    </div>
    <input type="range" min=${MIN_BPM} max=${MAX_BPM} value=${bpm} aria-label="Tempo en BPM" disabled=${playing || measuring} onInput=${(e) => tempo(+e.target.value)} />
    <div class="sr-pair">
      <button type="button" class="btn" disabled=${playing || measuring} onClick=${tap}><${Icon} name="pulse" />Marcar</button>
      <button type="button" class="btn" disabled=${playing || (shared && !ear.bpm)} onClick=${detect}><${Icon} name="mic" />${shared ? ear.bpm ? `Usar ${ear.bpm} BPM` : "Escuchando…" : measuring ? "Cancelar" : "Detectar"}</button>
    </div>
    <p class="sg-note" role="status">${playing ? "Tempo fijo mientras tocas. Detén la base para cambiarlo." : help}</p>
    <${Pills} label="Compás del ritmo" disabled=${playing} value=${pattern.meter} options=${Object.keys(METERS)}
      onChange=${(meter) => update({ pattern: PATTERNS.find((one) => one.meter === meter) })} />
    <div class="sr-styles" role="group" aria-label="Patrón">
      ${PATTERNS.filter((one) => one.meter === pattern.meter).map((one) => html`<button type="button" disabled=${playing} aria-pressed=${String(pattern.name === one.name)} onClick=${() => update({ pattern: one })}>${one.name}</button>`)}
    </div>
    <${Grid} pattern=${pattern} playing=${playing} player=${player} update=${update} />
    <p class="sg-note">${pattern.meter === "6/8" ? "Dos pulsos de tres corcheas. " : ""}Toca una casilla para alternar silencio, golpe y acento. Toca el estilo para restaurarlo.</p>
    <${Monitor} label="Volumen del ritmo" volume=${volume} change=${(volume) => update({ volume })} />
    <${MutedMonitor} volume=${volume} change=${(volume) => update({ volume })} />
    <label class="sr-check"><input type="checkbox" checked=${countIn} disabled=${playing} onChange=${(e) => update({ countIn: e.target.checked })} /> Un compás de entrada</label>
    <button type="button" class="sg-primary" disabled=${measuring || empty} onClick=${toggle}><${Icon} name=${playing ? "stop" : "play"} />${playing ? "Parar base" : "Tocar en bucle"}</button>
    ${(output.warning || error) && html`<p class="sg-warn" role="alert">${output.warning || error}</p>`}
    <div class="sr-pair">
      <select aria-label="Compases a exportar" value=${bars} onChange=${(e) => setBars(+e.target.value)}>
        ${[1, 8, 32, 64].map((n) => html`<option value=${n}>${n} ${n === 1 ? "compás" : "compases"}</option>`)}
      </select>
      <button type="button" class="btn" disabled=${empty || measuring} onClick=${() => download(pattern, bpm, bars)}><${Icon} name="download" />WAV</button>
    </div>
    <p class="sg-note">El WAV incluye solo la percusión, sin entrada.</p>
    <${Output} output=${output} disabled=${playing} />
  </div>`;
}

/** Key by song id. Closing the panel leaves the beat running and Stop within reach. */
export function Rhythm({ id, ear, compact = false }) {
  const key = `songs.rhythm.${id}`;
  const [config, setConfig] = useState(() => rhythmSettings(key));
  const [open, setOpen] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const player = useRef(null);
  const update = (patch) => {
    const next = { ...config, ...patch };
    setConfig(next);
    writePref(key, JSON.stringify(next));
    if ("volume" in patch) player.current?.volume(patch.volume);
  };
  const stop = () => {
    if (!player.current) return;
    player.current.close();
    player.current = null;
    ear?.backing(false);
    setPlaying(false);
  };
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); stop(); };
  }, []);
  const output = useSongOutput(stop);
  const toggle = () => {
    if (player.current) return stop();
    setError("");
    const failed = () => { stop(); setError("No se pudo iniciar el audio. Comprueba la salida de sonido."); };
    try {
      output.claim();
      player.current = playRhythm({ ...config, sink: output.sink }, failed);
      ear?.backing(true);
      setPlaying(true);
    } catch { failed(); }
  };
  return html`<button type="button" class=${compact ? "sr-open" : "btn small sr-open"} aria-label=${playing ? "Parar base" : "Ritmo"} aria-pressed=${String(playing)} onClick=${() => playing ? stop() : setOpen(true)}>
    <${Icon} name=${playing ? "stop" : "pulse"} /><span>${playing ? (compact ? config.bpm : `${config.bpm} BPM`) : "Ritmo"}</span>
  </button>
  ${open && html`<${Portal}><${Sheet} title="Ritmo" label="Ritmo" expanded onClose=${() => setOpen(false)}>
    <${Controls} ear=${ear} config=${config} update=${update} playing=${playing} player=${player} toggle=${toggle} error=${error} output=${output} />
  <//><//>`}`;
}
