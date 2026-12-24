// A song as a card, and the ways to look for one: the same in the list, in what goes in the book and in the live
// tab. The search is songbook/find.js, shared with the page of the QR.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Found, find } from "../../songbook/find.js";
import { firstWords } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";

export function Search({ value, onChange, label = "Título, autor o letra", onEnter }) {
  return html`<label class="sc-search"><${Icon} name="search" /><input type="search" enterkeyhint="search" placeholder=${label} aria-label="Buscar canción" value=${value}
    onInput=${(event) => onChange(event.target.value)} onKeyDown=${(event) => { if (event.key === "Enter") onEnter?.(); }} />
    ${value && html`<button type="button" aria-label="Borrar la búsqueda" onClick=${() => onChange("")}><${Icon} name="x" /></button>`}</label>`;
}

/** Title and a line of the song: the one it was found by, or how it begins. */
export const SongWords = ({ song, line, query = "" }) => html`<b><${Found} text=${song.title} query=${query} /></b>
  <small><${Found} text=${line || firstWords(song) || song.author || "Sin letra todavía"} query=${query} /></small>`;

/** The songs that go in the book: a tap puts one in or takes it out. */
export function Chooser({ songs, chosen, repeated, onAdd, onDrop, onClose }) {
  const [search, setSearch] = useState("");
  // Shown at once: a tap does not wait for the server.
  const [now, setNow] = useState(chosen);
  const known = useRef(chosen);
  useEffect(() => {
    if (String(known.current) !== String(chosen)) setNow(chosen);
    known.current = chosen;
  }, [String(chosen)]);
  const sorted = useRef([...songs].sort((a, b) => a.title.localeCompare(b.title, "es"))).current;
  const shown = find(sorted, search);
  const seen = shown.map((one) => one.song.id);
  const out = seen.filter((id) => !now.includes(id) && (seen.length === 1 || !repeated[id])); // of one that is here twice, the fuller one
  const add = (ids) => { setNow([...now, ...ids]); onAdd(ids); };
  const drop = (ids) => { setNow(now.filter((id) => !ids.includes(id))); onDrop(ids); };
  return html`<${Sheet} expanded title="Elegir canciones" subtitle=${`${now.length} de ${songs.length} en el cancionero`} label="Elegir las canciones del cancionero" onClose=${onClose} className="sc-chooser">
    <div class="sc-top"><${Search} value=${search} onChange=${setSearch} onEnter=${() => shown.length === 1 && (out.length ? add(seen) : drop(seen))} />
      ${seen.length > 1 && html`<button type="button" class="btn small" onClick=${() => (out.length ? add(out) : drop(seen))}>${out.length ? "Poner todas" : "Quitar todas"}</button>`}</div>
    <div class="sc-grid">${shown.map(({ song, line }) => {
      const on = now.includes(song.id);
      return html`<button type="button" key=${song.id} class="sc-tile" aria-pressed=${String(on)} onClick=${() => (on ? drop([song.id]) : add([song.id]))}>
        <${SongWords} song=${song} line=${line} query=${search} />${repeated[song.id] && html`<em>Repetida</em>`}<i>${on && html`<${Icon} name="check" />`}</i></button>`;
    })}</div>
    ${!shown.length && html`<p class="sg-note">No hay ninguna con esas palabras.</p>`}
  <//>`;
}
