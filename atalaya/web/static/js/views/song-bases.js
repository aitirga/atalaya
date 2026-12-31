import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { MAX_BASES, baseName, readBases } from "../songs-bases.js";
import { readPref, writePref } from "../store.js";

const key = "songs.bases";
const stored = () => readBases(readPref(key));

export function useBases() {
  const [bases, list] = useState(stored);
  useEffect(() => {
    const sync = () => list(stored());
    const changed = (event) => { if (!event.key || event.key === "atalaya." + key) sync(); };
    addEventListener("storage", changed);
    addEventListener("songs:bases", sync);
    return () => { removeEventListener("storage", changed); removeEventListener("songs:bases", sync); };
  }, []);
  return bases;
}

export function Bases({ current, selected, pick }) {
  const bases = useBases();
  const [name, rename] = useState("");
  const [confirm, ask] = useState(null);
  const [error, problem] = useState("");
  const write = (value) => {
    const data = value.length ? JSON.stringify(value) : null;
    writePref(key, data);
    if (readPref(key) !== data) {
      problem("No se pudo guardar en este navegador. Comprueba el espacio disponible.");
      return false;
    }
    problem("");
    dispatchEvent(new Event("songs:bases"));
    ask(null);
    return true;
  };
  const save = (event) => {
    event.preventDefault();
    const fresh = stored();
    const clean = baseName(name);
    if (!clean) return problem("Escribe un nombre para la base.");
    if (fresh.some((item) => item.name.toLowerCase() === clean.toLowerCase())) return problem("Ya tienes una base con este nombre.");
    if (fresh.length >= MAX_BASES) return problem(`Puedes guardar hasta ${MAX_BASES} bases. Quita una para guardar otra.`);
    const saved = { ...current, name: clean };
    if (write([saved, ...fresh])) { rename(""); pick(saved); }
  };
  const remove = (item) => {
    const rest = stored().filter((one) => JSON.stringify(one) !== JSON.stringify(item));
    if (write(rest) && selected.name === item.name) pick(current);
  };
  return html`<section class="sa-bases" aria-label="Mis bases">
    <strong>Guardar la parte del ensayo</strong>
    <form onSubmit=${save}>
      <input type="text" aria-label="Nombre de la base" placeholder="Nombre de la base" maxlength="32" autocomplete="off"
        value=${name} onInput=${(e) => { rename(e.target.value); problem(""); }} />
      <button type="submit" class="btn small" disabled=${!name.trim()}>Guardar base</button>
    </form>
    <p class="sg-note">Guarda el patrón, las pistas y los niveles de esta parte, sin letra ni acordes. Disponible en este navegador, también sin conexión.</p>
    ${error && html`<p class="sg-warn" role="alert">${error}</p>`}
    ${bases.length > 0 && html`<strong>Usar una base</strong>`}
    ${bases.map((item) => html`<div key=${item.name}>
      <button type="button" class="sa-base-pick" aria-label=${item.name} aria-pressed=${String(selected !== current && item.name === selected.name)}
        onClick=${() => { ask(null); pick(item); }}>
        <b>${item.name}</b><small>${item.meter} · ${item.bpm} BPM</small>
      </button>
      <button type="button" class=${confirm === item ? "btn small" : "round"} aria-label=${`${confirm === item ? "Confirmar quitar" : "Quitar base"} ${item.name}`}
        onClick=${() => confirm === item ? remove(item) : ask(item)} onBlur=${() => ask(null)}>
        <${Icon} name="trash" />${confirm === item && "Quitar"}</button>
    </div>`)}
  </section>`;
}
