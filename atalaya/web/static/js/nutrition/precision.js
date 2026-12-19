import { html } from "../../vendor/preact-htm.js";
import { captureKey } from "./autosave.js";

const stages = {
  queued: "En cola para Aitor-PC…",
  identifying: "Identificando alimentos…",
  waking: "Despertando Aitor-PC…",
  gpu: "Aitor-PC · Iniciando el análisis…",
  loading: "Aitor-PC · Cargando el motor de visión…",
  sam2: "Aitor-PC · SAM 2.1 · Preparando las máscaras…",
  sam31: "Aitor-PC · SAM 3.1 · Separando ingredientes…",
  giant: "Aitor-PC · DA3 Giant · Calculando el relieve…",
  large: "Aitor-PC · DA3 Large · Evaluando la profundidad…",
  body3d: "Aitor-PC · Cargando SAM 3D Body…",
  packing: "Aitor-PC · Preparando el resultado…",
};

export function stageLabel(stage) {
  const match = /^(mask|mesh)-([1-8])-([1-8])$/.exec(stage);
  if (!match) return Object.hasOwn(stages, stage) ? stages[stage] : null;
  const name = match[1] === "mask" ? "SAM 2.1 · Silueta" : "SAM 3D Body · Vista";
  return "Aitor-PC · " + name + " " + match[2] + " de " + match[3];
}

export async function precise(api, kind, input, notify, signal, key = captureKey()) {
  let state;
  try {
    state = await api("precision", { ...input, kind, key }, signal);
  } catch (e) {
    // A lost submission reply can be retried with the same id without a second inference.
    if (!(e instanceof TypeError) || signal?.aborted) throw e;
    state = await api("precision", { ...input, kind, key }, signal);
  }
  return poll(api, key, notify, signal, state);
}

export async function poll(api, key, notify, signal, initial) {
  let state = initial ?? (await api("progress", { key }, signal));
  const end = Date.now() + 350000;
  let failures = 0;
  const started = Date.now();
  while (stageLabel(state.stage) && Date.now() < end) {
    notify(stageLabel(state.stage) + " · " + Math.floor((Date.now() - started) / 1000) + " s");
    await new Promise((resolve) => setTimeout(resolve, 1100));
    signal?.throwIfAborted();
    try {
      state = await api("progress", { key }, signal);
      failures = 0;
    } catch (e) {
      if (e.status || signal?.aborted || ++failures > 4) throw e;
      notify("Recuperando el análisis…");
    }
  }
  if (state.stage !== "done") throw new Error("Análisis incompleto. Prueba otra vez o usa el modo rápido.");
  return state;
}

export function WorkerChoice({ enabled, change, busy, body = false }) {
  return html`<label class="nu-worker">
    <input type="checkbox" checked=${enabled} disabled=${busy} onChange=${(e) => change(e.target.checked)} />
    <span
      ><b>Afinar con Aitor-PC</b>
      <small
        >${
          body
            ? "Envía vistas cifradas al PC. SAM 3D Body reconstruye el torso sin guardar la malla. No se envían a OpenAI."
            : "Envía vistas cifradas al PC para separar ingredientes con SAM 3.1. Con el diámetro y de 2 a 5 vistas, contrasta el volumen."
        }
        Si está dormido, se despertará.</small
      ></span
    >
  </label>`;
}

export function bits(encoded) {
  if (!encoded || encoded.length !== 10924) return null;
  let raw;
  try {
    raw = atob(encoded);
  } catch {
    return null;
  }
  if (raw.length !== 8192) return null;
  return (x, y) => {
    if (x < 0 || y < 0 || x >= 1 || y >= 1) return 0;
    const n = Math.floor(y * 256) * 256 + Math.floor(x * 256);
    return (raw.charCodeAt(n >> 3) >> (7 - (n & 7))) & 1;
  };
}

export function refineMask(pose, encoded) {
  const at = bits(encoded);
  if (!at) return false;
  const { w, h, pixels } = pose;
  let intersection = 0,
    union = 0;
  const next = new Float32Array(pixels.length);
  for (let i = 0; i < pixels.length; i++) {
    const v = at(((i % w) + 0.5) / w, (Math.floor(i / w) + 0.5) / h);
    const local = pixels[i] >= 0.5;
    if (v || local) union++;
    if (v && local) intersection++;
    next[i] = 0.45 * pixels[i] + 0.55 * v;
  }
  if (!union || intersection / union < 0.72) return false;
  pose.pixels = next;
  return true;
}

export async function mealAnalysis(api, input, enabled, notify, signal, key) {
  if (enabled && input.photos.length) {
    try {
      return await precise(api, "meal", input, notify, signal, key);
    } catch (e) {
      if (e.status !== 503) throw e;
      notify("Aitor-PC no disponible · Análisis habitual…");
    }
  }
  const { extra, ...quick } = input;
  return api("analyse", quick, signal);
}
