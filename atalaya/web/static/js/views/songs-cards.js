// A song as a card, and the ways to look for one: the same in the list, in what goes in the book and in the live
// tab. The search is songbook/find.js, shared with the page of the QR.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Found, find } from "../../songbook/find.js";
import { firstWords } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";

export function Search({ value, onChange, label = "Título, autor o letra", onEnter, focus = false }) {
  const field = useRef(null);
  useEffect(() => { if (focus) field.current.focus({ preventScroll: true }); }, []);
  return html`<label class="sc-search"><${Icon} name="search" /><input ref=${field} type="search" enterkeyhint="search" placeholder=${label} aria-label="Buscar canción" value=${value}
    onInput=${(event) => onChange(event.target.value)} onKeyDown=${(event) => { if (event.key === "Enter") onEnter?.(); }} />
    ${value && html`<button type="button" aria-label="Borrar la búsqueda" onClick=${() => onChange("")}><${Icon} name="x" /></button>`}</label>`;
}

/** Title and a line of the song: the one it was found by, or how it begins. */
export const SongWords = ({ song, line, query = "" }) => html`<b><${Found} text=${song.title} query=${query} /></b>
  <small><${Found} text=${line || firstWords(song) || song.author || "Sin letra todavía"} query=${query} /></small>`;

/** A button for what is hard to undo: the first tap only asks (`ask`), and it forgets it in a moment. */
export function Sure({ ask, icon, run, children, ...rest }) {
  const [sure, setSure] = useState(false);
  useEffect(() => {
    if (!sure) return undefined;
    const timer = setTimeout(() => setSure(false), 4000);
    return () => clearTimeout(timer);
  }, [sure]);
  return html`<button type="button" ...${rest} data-sure=${sure ? "" : null} onClick=${() => { setSure(!sure); if (sure) run(); }}><${Icon} name=${icon} />${sure ? ask : children}</button>`;
}

const many = (count) => (count === 1 ? "1 canción" : `${count} canciones`);
const cameOn = (seconds) => {
  const date = new Date(seconds * 1000);
  const today = date.toDateString() === new Date().toDateString();
  return `${today ? "hoy" : date.toLocaleDateString("es", { day: "numeric", month: "short" })}, ${date.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}`;
};

/** The songs apart by the songbook they came from (songs/batches.py), the newest first; null while there is one alone. */
export const byBatch = (songs, batches) => (batches.length < 2 ? null : [...batches].reverse()
  .map((batch) => ({ batch, songs: songs.filter((song) => batch.songs.includes(song.id)) })).filter((group) => group.songs.length));

/** The name of a batch, with what is done to all its songs. `onEdit`, where its songs can be put right. */
export function BatchHead({ batch, count, all, onAll, open, onOpen, onEdit }) {
  const words = html`<b>${batch.name}</b><small>${many(count)} · ${cameOn(batch.from)}</small>`;
  return html`<header class="sc-batch">
    ${onOpen ? html`<button type="button" class="sc-fold" aria-expanded=${String(open)} onClick=${onOpen}><${Icon} name="chevron" /><span>${words}</span></button>` : html`<span>${words}</span>`}
    ${onEdit && !batch.fixed && html`<button type="button" class="round" aria-label=${`Cambiar ${batch.name}`} title="Nombre y canciones de esta tanda" onClick=${onEdit}><${Icon} name="pen" /></button>`}
    <button type="button" class="btn small" onClick=${onAll}>${all ? "Quitar todas" : "Poner todas"}</button>
  </header>`;
}

/** A batch put right: its name, joined with the one before, split, or a song moved to another. */
export function BatchSheet({ batch, batches, songs, act, onClose }) {
  const [chosen, setChosen] = useState(null);
  const at = batches.indexOf(batch);
  const before = batches[at - 1];
  const send = (song, change) => act("/batches", "PUT", { song, ...change });
  const own = batch.songs.map((id) => songs.find((song) => song.id === id)).filter(Boolean);
  return html`<${Sheet} expanded title=${batch.name} subtitle=${`${many(own.length)} · ${cameOn(batch.from)}`} label="Cambiar la tanda" onClose=${onClose} className="sg-write sc-edit">
    <label>Nombre<input value=${batch.named ? batch.name : ""} placeholder=${batch.name} maxlength="60" onChange=${(event) => send(batch.songs[0], { name: event.target.value })} /></label>
    ${batch.why.length > 0 && html`<p class="sg-note">Se separó de la anterior porque: ${batch.why.join(", ")}.</p>`}
    ${before && html`<button type="button" class="btn sc-choose" onClick=${async () => { if (await send(batch.songs[0], { join: true })) onClose(); }}>Unir con «${before.name}»</button>`}
    <p class="sg-note">Toca una canción para pasarla a otra tanda o para empezar una nueva en ella.</p>
    <ul>${own.map((song, i) => html`<li key=${song.id}>
      <button type="button" aria-expanded=${String(chosen === song.id)} onClick=${() => setChosen(chosen === song.id ? null : song.id)}>${song.title}</button>
      ${chosen === song.id && html`<div class="sg-row">
        ${i > 0 && html`<button type="button" class="btn small" onClick=${() => { setChosen(null); send(song.id, { split: true }); }}>Empezar otra tanda aquí</button>`}
        ${batches.filter((other) => other !== batch && !other.fixed).map((other) => html`<button type="button" class="btn small" key=${other.id} onClick=${() => { setChosen(null); send(song.id, { to: other.songs[0] }); }}>Pasar a «${other.name}»</button>`)}
      </div>`}</li>`)}</ul>
  <//>`;
}

/** The songs that go in the book: a tap puts one in or takes it out. */
export function Chooser({ songs, chosen, repeated, batches, onAdd, onDrop, onClose }) {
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
  const groups = search ? null : byBatch(sorted, batches);
  const tile = (song, line) => {
    const on = now.includes(song.id);
    return html`<button type="button" key=${song.id} class="sc-tile" aria-pressed=${String(on)} onClick=${() => (on ? drop([song.id]) : add([song.id]))}>
        <${SongWords} song=${song} line=${line} query=${search} />${repeated[song.id] && html`<em>Repetida</em>`}<i>${on && html`<${Icon} name="check" />`}</i></button>`;
  };
  return html`<${Sheet} expanded title="Elegir canciones" subtitle=${`${now.length} de ${songs.length} en el cancionero`} label="Elegir las canciones del cancionero" onClose=${onClose} className="sc-chooser">
    <div class="sc-top"><${Search} value=${search} onChange=${setSearch} onEnter=${() => shown.length === 1 && (out.length ? add(seen) : drop(seen))} />
      ${seen.length > 1 && html`<button type="button" class="btn small" onClick=${() => (out.length ? add(out) : drop(seen))}>${out.length ? "Poner todas" : "Quitar todas"}</button>`}</div>
    ${groups ? groups.map((group) => {
      const missing = group.songs.filter((song) => !now.includes(song.id) && !repeated[song.id]).map((song) => song.id);
      return html`<section key=${group.batch.id}><${BatchHead} batch=${group.batch} count=${group.songs.length} all=${!missing.length} onAll=${() => (missing.length ? add(missing) : drop(group.songs.map((song) => song.id)))} />
        <div class="sc-grid">${group.songs.map((song) => tile(song))}</div></section>`;
    }) : html`<div class="sc-grid">${shown.map(({ song, line }) => tile(song, line))}</div>`}
    ${!shown.length && html`<p class="sg-note">No hay ninguna con esas palabras.</p>`}
  <//>`;
}
