// The songbook's other two tabs: which songs go in it, in what order and how it is printed, with its pages in
// sight; and the link with its QR, which lets anybody follow the book on their own device for a day.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { copyText } from "../share.js";
import { Toggle } from "../ui.js";
import { Chooser } from "./songs-cards.js";
import { songsApi } from "./songs.js";

const LAYOUTS = [
  { value: "one", label: "1 por página", hint: "Letra grande", cells: 1 },
  { value: "two", label: "2 por página", hint: "A4 apaisado", cells: 2, wide: true },
  { value: "four", label: "4 por página", hint: "De bolsillo", cells: 4 },
  { value: "booklet", label: "Librillo", hint: "Para doblar y grapar", cells: 2, wide: true, fold: true },
  { value: "flow", label: "Compacto", hint: "Seguidas, menos papel", cells: 2, flow: true },
];

// The drawings are songbook/covers/ (songs/covers.py): each in colour, and in black ink to print at home or colour in.
const COVERS = [
  { value: "alaia", label: "Olentzero alaia" },
  { value: "olentzero", label: "Olentzero" },
  { value: "bikotea", label: "Olentzero eta Mari Domingi" },
  { value: "baserria", label: "Baserria" },
  { value: "kantuz", label: "Kantuz" },
  { value: "koroa", label: "Koroa" },
  { value: "arbola", label: "Arbola" },
  { value: "soila", label: "Solo el título" },
];

const standalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

/** Open a PDF: an app on a phone's home screen gives it to the share sheet, which prints and saves it. */
export function usePdf(path, name, key) {
  const [file, setFile] = useState(null);
  const sharing = standalone() && !!navigator.canShare;
  useEffect(() => {
    setFile(null);
    if (!sharing || !key) return;
    let alive = true;
    fetch(path, { cache: "no-store" })
      .then((response) => (response.ok ? response.blob() : null))
      .then((blob) => alive && blob && setFile(new File([blob], name, { type: "application/pdf" })))
      .catch(() => {});
    return () => { alive = false; };
  }, [path, key]);
  const onClick = (event) => {
    if (!file || !navigator.canShare?.({ files: [file] })) return;
    event.preventDefault();
    navigator.share({ files: [file] }).catch(() => {});
  };
  return { href: path, target: "_blank", rel: "noopener", onClick };
}

/** The chosen songs as rows that are dragged by their grip, with the arrows for a keyboard. */
function Order({ songs, onChange, onDrop }) {
  const list = useRef(null);
  const [drag, setDrag] = useState(null); // { from, to, y }
  const start = (event, from) => {
    if (event.button > 0) return;
    event.preventDefault();
    const row = list.current.children[from];
    const height = row.offsetHeight + 6;
    const y0 = event.clientY + scrollY;
    const grip = event.currentTarget;
    grip.setPointerCapture(event.pointerId);
    let state = { from, to: from, y: 0, height };
    setDrag(state);
    let edge = 0;
    let at = event.clientY;
    const place = () => {
      const y = at + scrollY - y0;
      const to = Math.min(songs.length - 1, Math.max(0, from + Math.round(y / height)));
      state = { ...state, y, to };
      setDrag(state);
    };
    const roll = setInterval(() => {
      if (!edge) return;
      scrollBy(0, edge);
      place();
    }, 16);
    const move = (next) => {
      at = next.clientY;
      edge = at < 90 ? -9 : at > innerHeight - 120 ? 9 : 0;
      place();
    };
    const end = () => {
      clearInterval(roll);
      grip.removeEventListener("pointermove", move);
      setDrag(null);
      if (state.to !== from) shift(from, state.to);
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", end, { once: true });
    grip.addEventListener("pointercancel", end, { once: true });
  };
  const shift = (from, to) => {
    const next = songs.map((song) => song.id);
    next.splice(to, 0, ...next.splice(from, 1));
    onChange(next);
  };
  const offset = (i) => {
    if (!drag) return null;
    if (i === drag.from) return `translateY(${drag.y}px)`;
    if (i > drag.from && i <= drag.to) return `translateY(${-drag.height}px)`;
    if (i < drag.from && i >= drag.to) return `translateY(${drag.height}px)`;
    return null;
  };
  return html`<ol class=${`sg-order${drag ? " sorting" : ""}`} ref=${list}>
    ${songs.map((song, i) => html`<li key=${song.id} class=${drag?.from === i ? "held" : ""} style=${{ transform: offset(i) || "" }}>
      <button type="button" class="sg-grip" aria-label=${`Mover ${song.title}. Flechas arriba y abajo.`} onPointerDown=${(event) => start(event, i)}
        onKeyDown=${(event) => {
          const to = i + ({ ArrowUp: -1, ArrowDown: 1 }[event.key] || 0);
          if (to === i || to < 0 || to >= songs.length) return;
          event.preventDefault();
          shift(i, to);
        }}><${Icon} name="grip" /></button>
      <b>${i + 1}</b><span>${song.title}</span>
      <button type="button" class="round" aria-label=${`Quitar ${song.title}`} title="Quitar" onClick=${() => onDrop(song.id)}><${Icon} name="x" /></button>
    </li>`)}
  </ol>`;
}

function Preview({ stamp, ready }) {
  const [made, setMade] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!ready) return setMade(null);
    let alive = true;
    songsApi("/book").then((answer) => { if (alive) { setMade(answer); setError(""); } }, (problem) => alive && setError(problem.message));
    return () => { alive = false; };
  }, [stamp, ready]);
  if (!ready) return html`<p class="card empty">Elige al menos una canción para ver el cancionero.</p>`;
  if (error) return html`<p class="card empty">${error}</p>`;
  if (!made) return html`<p class="card empty">Componiendo las páginas…</p>`;
  return html`<div class="sg-pages" role="group" aria-label="Vista previa">
    ${Array.from({ length: made.pages }, (_, i) => html`<img key=${i} src=${`api/songs/book/${i + 1}.png?v=${made.key}`} alt=${`Página ${i + 1}`} loading=${i > 2 ? "lazy" : null} />`)}
  </div>
  <p class="sg-note">${made.pages === 1 ? "1 hoja impresa" : `${made.pages} caras impresas`}</p>`;
}

/** A line of text that is sent once written, not at each letter. A `needed` one left empty goes back to what it was. */
function Field({ label, value, placeholder, needed = false, onSave }) {
  const [text, setText] = useState(value);
  const timer = useRef(null);
  const last = useRef(value);
  const input = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  // Changed on another device, or put right by the server; never under the fingers of who is writing.
  useEffect(() => {
    if (document.activeElement === input.current) return;
    last.current = value;
    setText(value);
  }, [value]);
  const save = (next) => {
    clearTimeout(timer.current);
    if (next === last.current || (needed && !next.trim())) return;
    last.current = next;
    onSave(next);
  };
  return html`<label>${label}<input ref=${input} value=${text} placeholder=${placeholder} maxlength="80"
    onInput=${(event) => {
      const next = event.target.value;
      setText(next);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => save(next), 900);
    }} onBlur=${() => (needed && !text.trim() ? setText(last.current) : save(text))} /></label>`;
}

export function BookTab({ data, act, home }) {
  const { book } = data;
  const version = !book.chords ? "words" : book.mine ? "mine" : "chords";
  const usable = data.songs.filter((song) => !song.pending && song.sections.length);
  const chosen = book.songs.map((id) => usable.find((song) => song.id === id)).filter(Boolean);
  const rest = usable.filter((song) => !book.songs.includes(song.id));
  const [choosing, setChoosing] = useState(false);
  // One after another: an answer that comes late must not undo what was tapped after it.
  const turn = useRef(Promise.resolve());
  const set = (changes) => (turn.current = turn.current.then(() => act("/book", "PUT", changes)));
  const stamp = JSON.stringify([book, chosen.map((song) => [song.id, song.rev])]);
  const pdf = usePdf("api/songs/book.pdf", `${book.title}.pdf`, chosen.length ? stamp : "");
  if (!usable.length) return html`<p class="card empty">Todavía no hay canciones. <a href=${home}>Digitaliza la primera</a>.</p>`;
  return html`<div class="sg-book">
    <div class="sg-column">
      <div class="card sg-box sg-fields">
        <${Field} label="Título" needed value=${book.title} onSave=${(title) => set({ title })} />
        <${Field} label="Subtítulo" value=${book.subtitle} placeholder="Sin subtítulo" onSave=${(subtitle) => set({ subtitle })} />
      </div>
      <div class="card sg-box">
        <div class="sg-list-head"><h3>Portada</h3><${Toggle} on=${book.cover} label="Portada" onChange=${(cover) => set({ cover })} /></div>
        ${book.cover && html`<${Pills} label="Tinta de la portada" value=${String(book.cover_color)} onChange=${(value) => set({ cover_color: value === "true" })} options=${[
            { value: "true", label: "En color" },
            { value: "false", label: "En blanco y negro" },
          ]} />
          <div class="sg-covers" role="radiogroup" aria-label="Dibujo de la portada">
            ${COVERS.map((item) => html`<button type="button" role="radio" key=${item.value} aria-checked=${String(item.value === book.cover_art)} onClick=${() => item.value !== book.cover_art && set({ cover_art: item.value })}>
              <img src=${`static/songbook/covers/${item.value}${book.cover_color ? "" : "-ink"}-small.webp`} alt="" width="240" height="340" loading="lazy" /><b>${item.label}</b>
            </button>`)}
          </div>`}
      </div>
      <div class="card sg-box">
        <div class="sg-list-head"><h3>${chosen.length === 1 ? "1 canción elegida" : `${chosen.length} canciones elegidas`}</h3>
          <span class="sg-row">
            ${chosen.length > 2 && html`<button type="button" class="btn small" onClick=${() => set({ order: [...chosen].sort((a, b) => a.title.localeCompare(b.title, "es")).map((song) => song.id) })}>Ordenar A–Z</button>`}
          </span>
        </div>
        ${chosen.length > 0 && html`<${Order} songs=${chosen} onChange=${(order) => set({ order })} onDrop=${(drop) => set({ drop })} />`}
        <button type="button" class="btn sc-choose" onClick=${() => setChoosing(true)}><${Icon} name="list" />${rest.length ? `Elegir canciones · ${rest.length} fuera` : "Elegir canciones"}</button>
        ${choosing && html`<${Chooser} songs=${usable} chosen=${chosen.map((song) => song.id)} repeated=${data.repeated} batches=${data.batches} onClose=${() => setChoosing(false)}
          onAdd=${(add) => set({ add })} onDrop=${(ids) => (ids.length === 1 ? set({ drop: ids[0] }) : set({ songs: book.songs.filter((id) => !ids.includes(id)) }))} />`}
      </div>
      <div class="card sg-box">
        <h3>Cómo se imprime</h3>
        <${Pills} label="Versión" className="sg-version" value=${version} onChange=${(value) => set({ chords: value !== "words", mine: value === "mine" })} options=${[
          { value: "words", label: "Solo letra", icon: "list" },
          { value: "chords", label: "Con acordes", icon: "note" },
          { value: "mine", label: "Mi versión", icon: "user" },
        ]} />
        ${version === "mine" && html`<p class="sg-note">Con acordes, tus otras opciones entre paréntesis y el Trans del piano.</p>`}
        <div class="sg-layouts" role="radiogroup" aria-label="Formato">
          ${LAYOUTS.map((item) => html`<button type="button" role="radio" key=${item.value} aria-checked=${String(item.value === book.layout)} onClick=${() => item.value !== book.layout && set({ layout: item.value })}>
            <span class=${`sg-paper${item.wide ? " wide" : ""}${item.fold ? " fold" : ""}${item.flow ? " flow" : ""} n${item.cells}`} aria-hidden="true">${Array.from({ length: item.cells }, (_, i) => html`<i key=${i}></i>`)}</span>
            <b>${item.label}</b><small>${item.hint}</small>
          </button>`)}
        </div>
        ${book.layout === "two" && html`<p class="sg-note">Todas las páginas salen en horizontal. Para imprimir a doble cara, gira por el lado corto.</p>`}
        ${book.layout === "booklet" && html`<p class="sg-note">Imprime a doble cara, girando por el lado corto. Dobla las hojas por la mitad y grápalas.</p>`}
        <div class="sg-options">
          <div><span>Páginas</span><${Pills} label="Páginas" value=${book.style} onChange=${(style) => set({ style, cover_color: style === "navidad" })} options=${[{ value: "navidad", label: "En color" }, { value: "sencillo", label: "En negro" }]} /></div>
          ${book.chords && html`<div><span>Acordes</span><${Pills} label="Nombre de los acordes" value=${book.notation} onChange=${(notation) => set({ notation })} options=${[{ value: "english", label: "C D E" }, { value: "latin", label: "Do Re Mi" }]} /></div>`}
          <div class="sg-switch"><span>Índice</span><${Toggle} on=${book.index} label="Índice" onChange=${(index) => set({ index })} /></div>
        </div>
      </div>
    </div>
    <div class="sg-column sg-side">
      <${Preview} stamp=${stamp} ready=${chosen.length > 0} />
      ${chosen.length > 0 && html`<a class="sg-primary sg-wide" ...${pdf}><${Icon} name="download" />${{ words: "PDF solo letra", chords: "PDF con acordes", mine: "PDF de mi versión" }[version]}</a>`}
    </div>
  </div>`;
}

const when = (seconds) => {
  const date = new Date(seconds * 1000);
  const day = date.toDateString() === new Date().toDateString() ? "hoy" : "mañana"; // it lasts 24 hours
  return `${day} a las ${date.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}`;
};

export function ShareTab({ data, act, home }) {
  const { share, book } = data;
  const [chords, setChords] = useState(share ? share.chords : true);
  const led = !!data.live;
  const [busy, setBusy] = useState(false);
  const count = data.songs.filter((song) => book.songs.includes(song.id) && !song.pending && song.sections.length).length;
  const poster = usePdf("api/songs/share.pdf", "Cancionero-QR.pdf", share?.url || "");
  const send = async (body) => {
    setBusy(true);
    await act("/share", "POST", body);
    setBusy(false);
  };
  const songs = count === 1 ? "la canción elegida" : `las ${count} canciones elegidas`;
  if (!count) return html`<p class="card empty">Elige antes las canciones en <a href=${`${home}/libro`}>Imprimir</a>.</p>`;
  return html`<div class="card sg-box sg-share">
    ${share
      ? html`<img class="sg-qr" src=${share.qr} alt="QR del cancionero" />
        <h3>Abierto hasta ${when(share.end)}</h3>
        <p>Quien lo escanee ve ${songs}${share.chords && !led ? ", con acordes" : ", solo la letra"}${led ? " mientras se canta en directo" : ""}. Los cambios que hagas también le llegan.</p>
        ${!data.public && html`<p class="sg-warn">Solo funciona en el Wi‑Fi de casa: Atalaya no tiene dirección pública (public_host).</p>`}
        <div class="sg-row sg-center">
          <button type="button" class="sg-primary" onClick=${async () => {
            if (!navigator.share) return copyText(share.url);
            await navigator.share({ title: book.title, url: share.url }).catch((error) => error?.name === "AbortError" || copyText(share.url));
          }}><${Icon} name=${navigator.share ? "share" : "copy"} />${navigator.share ? "Enviar enlace" : "Copiar enlace"}</button>
          <a class="btn" ...${poster}><${Icon} name="download" />Cartel con el QR</a>
        </div>
        <div class="sg-row sg-center">
          <button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send({ open: true, chords: share.chords })}><${Icon} name="refresh" />QR nuevo, 24 h más</button>
          <button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send({ open: false })}><${Icon} name="x" />Cerrar acceso</button>
        </div>`
      : html`<span class="sg-share-icon"><${Icon} name="qr" /></span>
        <h3>El cancionero en cada móvil</h3>
        <p>Crea un QR y cualquiera podrá abrir ${songs} en su dispositivo durante 24 horas, sin instalar nada. Solo ve el cancionero, nada más de la casa.</p>
        ${!data.public && html`<p class="sg-warn">Funcionará solo en el Wi‑Fi de casa: Atalaya no tiene dirección pública (public_host).</p>`}
        <${Pills} label="Qué se comparte" value=${String(chords)} onChange=${(value) => setChords(value === "true")} options=${[
          { value: "true", label: "Letra y acordes" },
          { value: "false", label: "Solo letra" },
        ]} />
        <button type="button" class="sg-primary" disabled=${busy} onClick=${() => send({ open: true, chords })}><${Icon} name="qr" />Crear QR para 24 horas</button>`}
  </div>`;
}
