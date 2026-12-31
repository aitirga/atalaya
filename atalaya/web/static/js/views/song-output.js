// An explicit output belongs to this browser. Never pair a device, request microphone
// permission or silently play through another speaker just to discover possible outputs.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { supportsMidi } from "../songs-midi.js";
import { MAX_VOLUME } from "../songs-volume.js";
import { readPref, writePref } from "../store.js";

const KEY = "songs.output";
const devices = globalThis.navigator?.mediaDevices;
const capable = !!(globalThis.AudioContext?.prototype.setSinkId && devices?.enumerateDevices);
// The standalone beat and the full band can now share a page. Keep them on
// the same output, and retire the other clock before starting a new one.
const players = new EventTarget();

export function Monitor({ volume, change, label = "Volumen de escucha" }) {
  const last = useRef(0.3);
  if (volume > 0) last.current = volume;
  const value = Math.round(volume * 100), max = MAX_VOLUME * 100;
  const adjust = (delta) => change(Math.min(max, Math.max(0, value + delta)) / 100);
  return html`<div class="sa-monitor" role="group" aria-label="Nivel de salida" data-boost=${value > 100 ? "" : null}>
    <button type="button" aria-label=${value ? "Silenciar escucha" : "Recuperar volumen"} onClick=${() => change(value ? 0 : last.current)}>
      <${Icon} name=${value ? "volume" : "mute"} />
    </button>
    <button type="button" aria-label="Bajar volumen" disabled=${!value} onClick=${() => adjust(value > 100 ? -25 : -5)}>−</button>
    <input type="range" min="0" max=${max} aria-label=${label} aria-valuetext=${`${value} %`} value=${value}
      style=${{ "--fill": value / max }} onInput=${(e) => change(+e.target.value / 100)} />
    <button type="button" aria-label="Subir volumen" disabled=${value === max} onClick=${() => adjust(value >= 100 ? 25 : 5)}>+</button>
    <button type="button" class="sa-percent" aria-label="Volver al 100 % de volumen" title="Volver al 100 %" onClick=${() => change(1)}>
      ${value} %<${Icon} name="refresh" />
    </button>
  </div>`;
}

// Zero is a valid preference when following the visual pulse. Never unmute on
// the user's behalf, even on a new song or with a different speaker connected.
export function MutedMonitor({ volume, change }) {
  if (volume !== 0) return null;
  return html`<div class="sg-warn sg-row" role="status">
    <span>El volumen de escucha está a cero.</span>
    <button type="button" class="btn small" onClick=${() => change(0.3)}>Subir al 30 %</button>
  </div>`;
}

export function useSongOutput(onLost, enabled = true) {
  const [sink, setSink] = useState(() => capable && readPref(KEY) || "");
  const [options, setOptions] = useState([]);
  const [problem, setProblem] = useState("");
  const [disconnected, disconnect] = useState(false);
  const lost = useRef(onLost);
  const scan = useRef(0);
  lost.current = onLost;
  const select = (id, broadcast = true) => {
    const value = id === "default" ? "" : id;
    if (value !== sink) scan.current++;
    disconnect(false);
    setProblem("");
    setSink(value);
    if (broadcast) {
      writePref(KEY, value || null);
      players.dispatchEvent(new CustomEvent("output", { detail: value }));
    }
  };
  useEffect(() => {
    if (!enabled) return;
    const play = (event) => { if (event.detail !== lost) lost.current(); };
    const sync = (event) => { if (event.detail !== sink) select(event.detail, false); };
    players.addEventListener("play", play);
    players.addEventListener("output", sync);
    return () => {
      players.removeEventListener("play", play);
      players.removeEventListener("output", sync);
    };
  }, [sink, enabled]);
  const claim = () => players.dispatchEvent(new CustomEvent("play", { detail: lost }));
  const refresh = async (changed = false) => {
    const request = ++scan.current;
    try {
      const available = await devices.enumerateDevices();
      const current = available.filter((item) =>
        item.kind === "audiooutput" && item.deviceId && item.deviceId !== "default" && item.label);
      if (request !== scan.current) return;
      setOptions(current);
      setProblem("");
      if (!sink || available.some((item) => item.kind === "audiooutput" && item.deviceId === sink)) disconnect(false);
      else if (changed) {
        disconnect(true);
        lost.current();
      }
    } catch { if (request === scan.current) setProblem("No se pudieron consultar las salidas de audio."); }
  };
  useEffect(() => {
    if (!enabled || !capable) return;
    const update = () => refresh(true);
    const resume = () => { if (!document.hidden && sink) update(); };
    refresh();
    devices.addEventListener("devicechange", update);
    document.addEventListener("visibilitychange", resume);
    addEventListener("pageshow", resume);
    return () => {
      scan.current++;
      devices.removeEventListener("devicechange", update);
      document.removeEventListener("visibilitychange", resume);
      removeEventListener("pageshow", resume);
    };
  }, [sink, enabled]);
  const pick = async () => {
    try {
      const output = await devices.selectAudioOutput(sink ? { deviceId: sink } : {});
      select(output.deviceId);
    } catch { setProblem("No se eligió otra salida. También puedes hacerlo en el dispositivo."); }
  };
  const warning = disconnected && "La salida elegida se ha desconectado. Vuelve a conectarla o elige otra en Salida de audio.";
  return { sink, options, problem, warning, select, refresh, pick, claim };
}

export function Output({ output, disabled }) {
  const { sink, options, problem, select, refresh, pick } = output;
  const selected = options.find((item) => item.deviceId === sink);
  return html`<details class="sa-output" onToggle=${(event) => { if (capable && event.currentTarget.open) refresh(); }}>
    <summary><${Icon} name="speaker" />${selected?.label || (sink ? "Revisar salida" : "Salida de audio · Conectar Roland")}</summary>
    ${capable && html`<div class="sg-row">
      <select aria-label="Salida de audio" value=${sink} disabled=${disabled} onChange=${(e) => select(e.target.value)}>
        <option value="">Salida del sistema</option>
        ${sink && !selected && html`<option value=${sink}>Salida no disponible</option>`}
        ${options.map((item) => html`<option key=${item.deviceId} value=${item.deviceId}>${item.label}</option>`)}
      </select>
      <button type="button" class="btn small" disabled=${disabled} onClick=${devices.selectAudioOutput ? pick : () => refresh()}>${devices.selectAudioOutput ? "Elegir salida" : "Actualizar"}</button>
    </div>`}
    <p class="sg-note">Empareja el piano por Bluetooth de audio y elige GO:PIANO Audio en el dispositivo${capable ? " o aquí si aparece. Recordaremos la salida que elijas aquí" : ""}. MIDI solo lleva los datos de las teclas.</p>
    ${!supportsMidi() && html`<p class="sg-note">Para leer las teclas en Ensayo, abre Atalaya en una conexión segura con un navegador compatible con Web MIDI. También puedes marcar el pulso o usar el micrófono.</p>`}
    ${problem && html`<p role="alert" class="sg-warn">${problem}</p>`}
  </details>`;
}
