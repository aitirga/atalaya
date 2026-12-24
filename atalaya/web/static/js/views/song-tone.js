// The key a song is in, and the way to another: half a tone at a time, or straight to the one that is wanted. The
// editor moves the song itself with it, and whoever leads only what is being sung.

import { html, useState } from "../../vendor/preact-htm.js";
import { keyOf, shiftKey, showChord, wayTo } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";

/** `onShift(steps)` moves it; with `onKey(key)` one can say which key it really is in, when its chords mislead. */
export function Tone({ song, steps = 0, notation, onShift, onKey = null }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState(null); // "" | "m" while saying which key it is in
  const now = shiftKey(keyOf(song), steps);
  if (!now) return null;
  const minor = mode ?? (now.endsWith("m") ? "m" : "");
  const close = () => { setOpen(false); setMode(null); };
  const pick = (key) => {
    if (mode === null) onShift(wayTo(now, key));
    else onKey(key);
    close();
  };
  return html`<span class="se-tone">
      <button type="button" class="round" aria-label="Medio tono menos" onClick=${() => onShift(-1)}><${Icon} name="minus" /></button>
      <button type="button" class="se-key" aria-expanded=${String(open)} aria-label=${`Tono ${showChord(now, notation)}. Cambiar`} onClick=${() => (open ? close() : setOpen(true))}><small>Tono</small><b>${showChord(now, notation)}</b><${Icon} name=${open ? "up" : "down"} /></button>
      <button type="button" class="round" aria-label="Medio tono más" onClick=${() => onShift(1)}><${Icon} name="plus" /></button>
    </span>
    ${open && html`<div class="se-keyboard" role="group" aria-label=${mode === null ? "Transportar a" : "En qué tono está"}>
      <div class="se-keyboard-head"><b>${mode === null ? "Transportar a" : "¿En qué tono está?"}</b>
        ${mode !== null && html`<${Pills} label="Modo" value=${mode} onChange=${setMode} options=${[{ value: "", label: "Mayor" }, { value: "m", label: "Menor" }]} />`}</div>
      <div class="se-tones">${Array.from({ length: 12 }, (_, i) => shiftKey(`C${minor}`, i)).map((key) => html`<button type="button" key=${key} aria-pressed=${String(key === now)} onClick=${() => pick(key)}>${showChord(key, notation)}</button>`)}</div>
      ${mode === null && onKey && html`<button type="button" class="se-link" onClick=${() => setMode(now.endsWith("m") ? "m" : "")}>No está en ${showChord(now, notation)}</button>`}
      ${song.trans && mode === null && html`<p class="sg-note">La hoja dice «${song.trans}». Esto mueve solo los acordes escritos: el botón del piano lo pones tú.</p>`}
    </div>`}`;
}
