// What whoever leads decides on (songs-live.js): the songs asked for, the queue and all the others. Any of them is
// swiped: to the right it goes to the queue, to the left it does not. The buttons do the same.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { find } from "../../songbook/find.js";
import { SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { readiness, swiped, wishes } from "../songs-queue.js";
import { Order } from "./songs-book.js";
import { Search, SongWords } from "./songs-cards.js";

const START = 8; // px before a finger is told to be swiping and not scrolling
const OFF_MS = 190;

/** A row that is swiped. `yes` and `no` are { label, run, stays }: with `stays` it comes back instead of leaving. */
export function Swipe({ yes = null, no = null, className = "", children }) {
  const row = useRef(null);
  const drag = useRef(null);
  const moved = useRef(false);
  const later = useRef(0);
  useEffect(() => () => clearTimeout(later.current), []);
  const place = (x, animate) => {
    const el = row.current;
    if (!el) return;
    el.style.transition = animate ? `transform ${OFF_MS}ms ease-out` : "none";
    el.style.transform = x ? `translateX(${x}px)` : "";
    el.parentElement.dataset.side = x > 0 ? "yes" : x < 0 ? "no" : "";
    el.parentElement.classList.toggle("sure", !!swiped(x, 0, el.offsetWidth));
  };
  const down = (event) => {
    moved.current = false;
    if (event.button > 0 || event.target.closest("input, .sg-grip")) return;
    drag.current = { x: event.clientX, y: event.clientY, on: false, last: event.clientX, at: event.timeStamp, speed: 0 };
  };
  const move = (event) => {
    const now = drag.current;
    if (!now) return;
    let dx = event.clientX - now.x;
    if (!now.on) {
      const dy = Math.abs(event.clientY - now.y);
      if (dy > START && dy > Math.abs(dx)) return void (drag.current = null);
      if (Math.abs(dx) < START) return;
      now.on = moved.current = true;
      row.current.setPointerCapture(event.pointerId);
    }
    const passed = event.timeStamp - now.at;
    if (passed > 0) now.speed = 0.6 * ((event.clientX - now.last) / passed) + 0.4 * now.speed;
    now.last = event.clientX;
    now.at = event.timeStamp;
    if (!(dx > 0 ? yes : no)) dx *= 0.18; // nothing on that side: it resists
    place(dx, false);
  };
  const up = (event) => {
    const now = drag.current;
    drag.current = null;
    if (!now?.on) return;
    const speed = event.timeStamp - now.at > 90 ? 0 : now.speed; // it had stopped
    const way = event.type === "pointercancel" ? "" : swiped(event.clientX - now.x, speed, row.current.offsetWidth);
    const act = way === "yes" ? yes : way === "no" ? no : null;
    if (!act) return place(0, true);
    place(act.stays ? 0 : (way === "yes" ? 1.05 : -1.05) * row.current.offsetWidth, true);
    later.current = setTimeout(() => {
      act.run();
      later.current = setTimeout(() => place(0, true), 500); // still here: it could not be done
    }, act.stays ? 0 : OFF_MS);
  };
  const click = (event) => {
    if (!moved.current) return;
    moved.current = false;
    event.preventDefault();
    event.stopPropagation();
  };
  return html`<div class=${`sq-swipe ${className}`}>
    ${yes && html`<span class="sq-under yes" aria-hidden="true"><${Icon} name="check" />${yes.label}</span>`}
    ${no && html`<span class="sq-under no" aria-hidden="true">${no.label}<${Icon} name="x" /></span>`}
    <div class="sq-row" ref=${row} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up} onClickCapture=${click}>${children}</div>
  </div>`;
}

const Hearts = ({ count }) => count > 0 && html`<span class="sl-hearts" aria-label=${count === 1 ? "La pide 1" : `La piden ${count}`}>♥ ${count}</span>`;

/** A song somebody asks for, to say yes or no to. */
export function Wish({ song, making, hearts, onYes, onNo, onPeek }) {
  const [said, look] = readiness(song, making);
  return html`<${Swipe} className=${`sq-wish${making ? " making" : ""}`} yes=${{ label: "A la cola", run: onYes }} no=${{ label: "Hoy no", run: onNo }}>
    <button type="button" class="sq-open" aria-label=${`Ver ${song.title}`} onClick=${onPeek}>
      <b>${song.title}</b>
      <small><span class=${look ? "look" : ""}>${said}</span>${song.author && !look && !making && html`<span> · ${song.author}</span>`}</small></button>
    <${Hearts} count=${hearts} />
    <button type="button" class="round no" aria-label=${`Hoy no: ${song.title}`} onClick=${onNo}><${Icon} name="x" /></button>
    <button type="button" class="round yes" aria-label=${`A la cola: ${song.title}`} onClick=${onYes}><${Icon} name="check" /></button>
  <//>`;
}

/** A song looked at before deciding, with nobody else seeing it. */
export function Peek({ song, live, notation, home, send, onClose }) {
  const making = live.making.includes(song.id);
  const [said, look] = readiness(song, making);
  const act = (change) => { send(change); onClose(); };
  return html`<${Sheet} expanded title=${song.title} subtitle=${[song.author, said].filter(Boolean).join(" · ")} label=${`Ver ${song.title}`} onClose=${onClose} className="sq-peek">
    <div class="sq-check"><p class="sg-note">${look ? "Conviene repasar los acordes antes de cantarla." : song.source ? `Acordes de ${song.source.name}` : "Solo la ves tú."}</p>
      ${!making && html`<a class="btn" href=${`${home}/${song.id}/directo`}><${Icon} name="pen" />Revisar y editar</a>`}</div>
    <${SongSheet} song=${song} notation=${notation} mine />
    <div class="sq-peek-acts">
      <button type="button" class="btn" onClick=${() => act({ no: song.id })}><${Icon} name="x" />Hoy no</button>
      <button type="button" class="btn" onClick=${() => act({ song: song.id })}><${Icon} name="play" />Cantar ya</button>
      <button type="button" class="btn" onClick=${() => act({ yes: song.id, first: true })}><${Icon} name="up" />La siguiente</button>
      <button type="button" class="sg-primary" onClick=${() => act({ yes: song.id })}><${Icon} name="check" />A la cola</button>
    </div>
  <//>`;
}

/** The songs that have come while leading, one at a time and for a moment: they stay in the list anyway. */
export function News({ songs, live, home, send, onPeek }) {
  const known = useRef(null);
  const [news, setNews] = useState([]);
  useEffect(() => {
    const come = known.current === null ? [] : live.arrived.filter((id) => !known.current.includes(id)); // those from before are in the list
    known.current = live.arrived;
    if (come.length) setNews((old) => [...old, ...come]);
  }, [String(live.arrived)]);
  const waiting = news.filter((id) => live.wanted.includes(id) || live.queue.includes(id));
  const song = songs.find((one) => one.id === waiting[0]);
  const done = () => setNews((old) => old.filter((id) => id !== song.id));
  useEffect(() => {
    if (!song) return;
    const timer = setTimeout(done, 14_000);
    return () => clearTimeout(timer);
  }, [song?.id]);
  if (!song) return null;
  const queued = live.queue.includes(song.id);
  return html`<aside class="sq-news" role="status" key=${song.id}>
    <header><span><${Icon} name="note" />${queued ? "Ya está en la cola" : "Canción nueva"}</span>${waiting.length > 1 && html`<small>y ${waiting.length - 1} más</small>`}
      <button type="button" class="round" aria-label="Cerrar el aviso" onClick=${done}><${Icon} name=${queued ? "check" : "down"} /></button></header>
    ${queued
      ? html`<button type="button" class="sq-open" onClick=${() => { done(); onPeek(song); }}><b>${song.title}</b><small>${readiness(song, false)[0]}</small></button>`
      : html`<${Wish} song=${song} making=${false} hearts=${live.asks[song.id] || 0} onPeek=${() => { done(); onPeek(song); }}
          onYes=${() => { done(); send({ yes: song.id }); }} onNo=${() => { done(); send({ no: song.id }); }} />`}
    ${readiness(song, false)[1] && html`<a class="btn sq-review" href=${`${home}/${song.id}/directo`} onClick=${done}><${Icon} name="pen" />Revisar los acordes antes</a>`}
  </aside>`;
}

/** Asked for, in the queue and all the others. `songs` are the ones of the session and `others` the rest of the house's. */
export function Panel({ songs, others, live, send, pick, seek, onPeek }) {
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const [seeking, setSeeking] = useState("");
  const outside = async () => {
    setSeeking(search.trim());
    if (await seek(search.trim())) setSearch("");
    setSeeking("");
  };
  const wished = wishes(songs, live);
  const queue = live.queue.map((id) => songs.find((song) => song.id === id)).filter(Boolean);
  const row = (song, line = "", number = 0) => {
    const on = song.id === live.song;
    const place = live.queue.indexOf(song.id) + 1;
    const [sung, no] = [!on && live.sung.includes(song.id), live.no.includes(song.id)];
    const tags = [place > 0 && `En la cola, ${place}`, no && "Hoy no", sung && "Cantada", live.added.includes(song.id) && (song.asked ? "Pedida" : "Añadida")].filter(Boolean);
    return html`<li key=${song.id}><${Swipe} className=${`sq-song${on ? " on" : ""}${sung || no ? " past" : ""}`}
        yes=${on || place ? null : { label: "A la cola", stays: true, run: () => send({ yes: song.id }) }} no=${on || no ? null : { label: "Hoy no", stays: true, run: () => send({ no: song.id }) }}>
        <button type="button" class="sq-open" aria-current=${on ? "true" : null} onClick=${() => pick(song.id)}>
          ${number > 0 && html`<em>${number}</em>`}<span><${SongWords} song=${song} line=${line} query=${search} />${tags.length > 0 && html`<i>${tags.join(" · ")}</i>`}</span></button>
        <${Hearts} count=${sung ? 0 : live.asks[song.id] || 0} />
        ${!on && !place && html`<button type="button" class="round" aria-label=${`A la cola: ${song.title}`} title="A la cola" onClick=${() => send({ yes: song.id })}><${Icon} name="plus" /></button>`}
      <//></li>`;
  };
  const shown = find(songs, search, true);
  const rest = search ? find(others, search) : all ? others.map((song) => ({ song })) : [];
  return html`<div class="sq-panel">
    ${(seek || songs.length + others.length > 9) && html`<${Search} value=${search} onChange=${setSearch} onEnter=${() => { const [first] = [...shown, ...rest]; if (first) pick(first.song.id); }} />`}
    ${!search && html`
      <section class="sq-wishes"><h3>Las que piden${wished.length > 0 && html`<span class="sq-count">${wished.length}</span>`}</h3>
        ${wished.length > 0
          ? html`<ul>${wished.map(({ song, making, hearts }) => html`<li key=${song.id}><${Wish} song=${song} making=${making} hearts=${hearts} onPeek=${() => onPeek(song)} onYes=${() => send({ yes: song.id })} onNo=${() => send({ no: song.id })} /></li>`)}</ul>
              <p class="sg-note">Desliza a la derecha para ponerla en la cola, a la izquierda si hoy no.</p>`
          : html`<p class="sg-note">Aquí llegan las que pidan desde el móvil, cuando estén listas.</p>`}</section>
      ${queue.length > 0 && html`<section><h3>En la cola</h3>
        <${Order} songs=${queue} onChange=${(order) => send({ order })} row=${(song, i) => html`<${Swipe} className="sq-next"
            yes=${i ? { label: "La siguiente", stays: true, run: () => send({ yes: song.id, first: true }) } : null} no=${{ label: "Quitar", run: () => send({ out: song.id }) }}>
          <button type="button" class="sq-open" onClick=${() => pick(song.id)}><em>${i + 1}</em><span><b>${song.title}</b>${readiness(song, live.making.includes(song.id))[0] !== "Lista" && html`<small>${readiness(song, live.making.includes(song.id))[0].replace("Lista, a", "A").replace("Lista, s", "S")}</small>`}</span></button>
          <button type="button" class="round" aria-label=${`Quitar ${song.title} de la cola`} onClick=${() => send({ out: song.id })}><${Icon} name="x" /></button>
        <//>`} /></section>`}`}
    ${shown.length > 0 && html`<section>${!search && html`<h3>El cancionero</h3>`}<ul>${shown.map(({ song, line }) => row(song, line, songs.indexOf(song) + 1))}</ul></section>`}
    ${others.length > 0 && !search && html`<button type="button" class="btn sc-choose" aria-expanded=${String(all)} onClick=${() => setAll(!all)}><${Icon} name=${all ? "x" : "plus"} />${all ? "Ocultar las demás" : `Ver todas: ${others.length} más`}</button>`}
    ${rest.length > 0 && html`<section><h3>Fuera del cancionero</h3><ul>${rest.map(({ song, line }) => row(song, line))}</ul></section>`}
    ${search && !shown.length && !rest.length && html`<p class="sg-note">No hay ninguna con esas palabras.</p>`}
    ${seek && (seeking || search.trim().length > 2) && html`<button type="button" class="btn sc-choose" disabled=${!!seeking} onClick=${outside}><${Icon} name="search" />${seeking ? `Buscando «${seeking}»…` : `Buscar «${search.trim()}» en internet`}</button>`}
  </div>`;
}
