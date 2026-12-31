// An explicit output belongs to this browser. Never pair a device, request microphone
// permission or silently play through another speaker just to discover possible outputs.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { supportsMidi } from "../songs-midi.js";
import { readPref, writePref } from "../store.js";

const KEY = "songs.output";
const devices = globalThis.navigator?.mediaDevices;
const capable = !!(globalThis.AudioContext?.prototype.setSinkId && devices?.enumerateDevices);

export function useSongOutput(onLost) {
  const [sink, setSink] = useState(() => capable && readPref(KEY) || "");
  const [options, setOptions] = useState([]);
  const [problem, setProblem] = useState("");
  const lost = useRef(onLost);
  lost.current = onLost;
  const select = (id) => {
    const value = id === "default" ? "" : id;
    setProblem("");
    setSink(value);
    writePref(KEY, value || null);
  };
  const refresh = async (changed = false) => {
    try {
      const current = (await devices.enumerateDevices()).filter((item) =>
        item.kind === "audiooutput" && item.deviceId && item.deviceId !== "default" && item.label);
      setOptions(current);
      if (changed && sink && !current.some((item) => item.deviceId === sink)) {
        lost.current();
        setProblem("La salida elegida se ha desconectado. Vuelve a conectarla o elige otra.");
      } else setProblem("");
    } catch { setProblem("No se pudieron consultar las salidas de audio."); }
  };
  useEffect(() => {
    if (!capable) return;
    const update = () => refresh(true);
    refresh();
    devices.addEventListener("devicechange", update);
    return () => devices.removeEventListener("devicechange", update);
  }, [sink]);
  const pick = async () => {
    try {
      const output = await devices.selectAudioOutput(sink ? { deviceId: sink } : {});
      select(output.deviceId);
    } catch { setProblem("No se eligió otra salida. También puedes hacerlo en el dispositivo."); }
  };
  return { sink, options, problem, select, refresh, pick };
}

export function Output({ output, disabled }) {
  const { sink, options, problem, select, refresh, pick } = output;
  const selected = options.find((item) => item.deviceId === sink);
  return html`<details class="sa-output">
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
