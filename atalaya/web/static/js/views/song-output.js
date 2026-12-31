// An explicit output belongs to this browser. Never pair a device, request microphone
// permission or silently play through another speaker just to discover possible outputs.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { supportsMidi } from "../songs-midi.js";
import { readPref, writePref } from "../store.js";

const KEY = "songs.output";
const devices = globalThis.navigator?.mediaDevices;
const capable = !!(globalThis.AudioContext?.prototype.setSinkId && devices?.enumerateDevices);

// Zero is a valid preference when following the visual pulse. Never unmute on
// the user's behalf, even on a new song or with a different speaker connected.
export function MutedMonitor({ volume, change }) {
  if (volume !== 0) return null;
  return html`<div class="sg-warn sg-row" role="status">
    <span>El volumen de escucha está a cero.</span>
    <button type="button" class="btn small" onClick=${() => change(0.3)}>Subir al 30 %</button>
  </div>`;
}

export function useSongOutput(onLost) {
  const [sink, setSink] = useState(() => capable && readPref(KEY) || "");
  const [options, setOptions] = useState([]);
  const [problem, setProblem] = useState("");
  const [disconnected, disconnect] = useState(false);
  const lost = useRef(onLost);
  const scan = useRef(0);
  lost.current = onLost;
  const select = (id) => {
    const value = id === "default" ? "" : id;
    if (value !== sink) scan.current++;
    disconnect(false);
    setProblem("");
    setSink(value);
    writePref(KEY, value || null);
  };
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
    if (!capable) return;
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
  }, [sink]);
  const pick = async () => {
    try {
      const output = await devices.selectAudioOutput(sink ? { deviceId: sink } : {});
      select(output.deviceId);
    } catch { setProblem("No se eligió otra salida. También puedes hacerlo en el dispositivo."); }
  };
  const warning = disconnected && "La salida elegida se ha desconectado. Vuelve a conectarla o elige otra en Salida de audio.";
  return { sink, options, problem, warning, select, refresh, pick };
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
