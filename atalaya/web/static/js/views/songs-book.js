// The songbook's other two tabs: which songs go in it, in what order and how it is printed, with its pages in
// sight; and the link with its QR, which lets anybody follow the book on their own device for a day.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { copyText } from "../share.js";
import { toast } from "../store.js";
import { Toggle } from "../ui.js";
import { useStripMenu } from "./quick-actions.js";
import { Chooser, Sure } from "./songs-cards.js";
import { songsApi } from "./songs.js";

const LAYOUTS = [
  { value: "one", label: "1 por página", hint: "Letra grande", cells: 1 },
  { value: "two", label: "2 por página", hint: "A4 apaisado", cells: 2, wide: true },
  { value: "four", label: "4 por página", hint: "De bolsillo", cells: 4 },
  { value: "booklet", label: "Librillo", hint: "Para doblar y grapar", cells: 2, wide: true, fold: true },
  { value: "flow", label: "Compacto", hint: "Seguidas, menos papel", cells: 2, flow: true },
];

const SORTS = [
  { value: "title", label: "A–Z" },
  { value: "author", label: "Autor" },
  { value: "sheets", label: "Como las hojas" },
  { value: "random", label: "Al azar" },
  { value: "hand", label: "A mano" },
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

/** What moves when a list is longer than its place: the panel it is in, or the page. */
const scrollerOf = (element) => {
  for (let one = element.parentElement; one && one !== document.body; one = one.parentElement) {
    if (one.scrollHeight > one.clientHeight && /auto|scroll/.test(getComputedStyle(one).overflowY)) return one;
  }
  return document.scrollingElement;
};

/** Take a song out of the book, with a way back to the place it had. */
export async function dropSong(song, book, act) {
  if (await act("/book", "PUT", { drop: song.id })) toast(`Fuera del cancionero: ${song.title}`, { label: "Deshacer", run: () => act("/book", "PUT", { songs: book.songs }) });
}

/** A song in the book: held, it can be taken out or opened. */
function BookRow({ song, number, onDrop }) {
  const [hold, menu] = useStripMenu([
    { id: "drop", label: "Quitar del cancionero", icon: "x", place: "Sigue en Canciones", run: onDrop },
    { id: "open", label: "Abrir", icon: "pen", place: "Letra y acordes", run: () => (location.hash = `#/casa/tools/canciones/${song.id}`) },
  ]);
  return html`<div class="sg-held" ...${hold}><b>${number}</b><span>${song.title}</span></div>
    <button type="button" class="round" aria-label=${`Quitar ${song.title}`} title="Quitar" onClick=${onDrop}><${Icon} name="x" /></button>${menu}`;
}

/** Songs as rows that are dragged by their grip, with the arrows for a keyboard. `row(song, i)` draws what follows it. */
export function Order({ songs, onChange, onDrop, row = null }) {
  const list = useRef(null);
  const [drag, setDrag] = useState(null); // { from, to, y }
  const start = (event, from) => {
    if (event.button > 0) return;
    event.preventDefault();
    const row = list.current.children[from];
    const height = row.offsetHeight + 6;
    const y0 = event.clientY;
    const grip = event.currentTarget;
    const frame = scrollerOf(list.current);
    const [head, foot] = frame === document.scrollingElement ? [90, innerHeight - 120] : [frame.getBoundingClientRect().top + 50, frame.getBoundingClientRect().bottom - 50];
    const top0 = frame.scrollTop;
    grip.setPointerCapture(event.pointerId);
    let state = { from, to: from, y: 0, height };
    setDrag(state);
    let edge = 0;
    let at = event.clientY;
    const place = () => {
      const y = at - y0 + frame.scrollTop - top0;
      const to = Math.min(songs.length - 1, Math.max(0, from + Math.round(y / height)));
      state = { ...state, y, to };
      setDrag(state);
    };
    const roll = setInterval(() => {
      if (!edge) return;
      frame.scrollTop += edge;
      place();
    }, 16);
    const move = (next) => {
      at = next.clientY;
      edge = at < head ? -9 : at > foot ? 9 : 0;
      place();
    };
    const end = (last) => {
      clearInterval(roll);
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", end);
      grip.removeEventListener("pointercancel", end);
      setDrag(null);
      if (last.type === "pointerup" && state.to !== from) shift(from, state.to);
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", end);
    grip.addEventListener("pointercancel", end);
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
      ${row ? row(song, i) : html`<${BookRow} song=${song} number=${i + 1} onDrop=${() => onDrop(song.id)} />`}
    </li>`)}
  </ol>`;
}

/** The house's printer: how many copies, on which sheets, and how it goes (songs/printer.py). */
function Print({ pages, book, stamp }) {
  const [paper, setPaper] = useState(null); // { there, name, busy, job }
  const [problem, setProblem] = useState("");
  const [copies, setCopies] = useState(1);
  const [both, setBoth] = useState(true);
  const [color, setColor] = useState("false");
  const [which, setWhich] = useState("all");
  const [range, setRange] = useState([1, 1]);
  const [sure, setSure] = useState(false);
  const look = () => songsApi("/printer").then((answer) => { setPaper(answer); setProblem(""); }, (error) => setProblem(error.message));
  useEffect(() => { look(); }, []);
  useEffect(() => {
    if (!paper?.busy) return;
    const timer = setInterval(look, 2000);
    return () => clearInterval(timer);
  }, [paper?.busy]);
  const duplex = both || book.layout === "booklet";
  const sheets = Math.max(1, Math.ceil(pages / (duplex ? 2 : 1)));
  const clamp = (value) => Math.min(sheets, Math.max(1, Math.round(value) || 1));
  const [first, last] = which === "all" ? [1, sheets] : which === "one" ? [1, 1] : [clamp(range[0]), Math.max(clamp(range[0]), clamp(range[1]))];
  const total = (last - first + 1) * copies;
  const many = total === 1 ? "1 hoja" : `${total} hojas`;
  useEffect(() => setSure(false), [copies, both, color, which, range, stamp, pages]);
  const send = async () => {
    if (!sure) return setSure(true);
    setSure(false);
    try {
      setPaper(await songsApi("/printer", "POST", { copies, duplex, color: color === "true", first, last }));
      setProblem("");
    } catch (error) {
      setProblem(error.message);
    }
  };
  const stop = () => songsApi("/printer", "DELETE").then(setPaper, (error) => setProblem(error.message));
  if (!paper) return problem ? null : html`<div class="card sg-box"><h3>Imprimir en casa</h3><p class="sg-note">Buscando la impresora…</p></div>`;
  const { job } = paper;
  const copy = job?.copies > 1 ? ` · copia ${job.copy} de ${job.copies}` : "";
  return html`<div class="card sg-box sg-print">
    <div class="sg-list-head"><h3>Imprimir en casa</h3><small>${paper.there ? paper.name : "No se encuentra"}</small></div>
    ${!paper.there
      ? html`<p class="sg-note">Enciende la impresora y comprueba que está en el Wi‑Fi de casa.</p><button type="button" class="btn" onClick=${look}><${Icon} name="refresh" />Buscar otra vez</button>`
      : paper.busy
        ? html`<div role="status"><b>${job.state === "making" ? "Preparando las páginas…" : job.state === "waiting" ? `Esperando a que acabe la copia ${job.copy - 1} de ${job.copies}` : `Enviando a la impresora${copy}`}</b>
            ${["making", "waiting"].includes(job.state) ? html`<progress key="some"></progress>` : html`<progress key="part" max="1" value=${job.part}></progress>`}</div>
          <p class="sg-note">Para parar lo que ya está saliendo, pulsa Stop en la impresora.</p>
          ${(job.copies > 1 || job.state === "making") && html`<button type="button" class="btn" onClick=${stop}><${Icon} name="x" />${job.state === "making" ? "Cancelar" : "No enviar más copias"}</button>`}`
        : html`${job?.state === "sent" && html`<p class="sg-note" role="status">Enviado a la impresora: ${job.sheets * job.copies === 1 ? "1 hoja" : `${job.sheets * job.copies} hojas`}.</p>`}
          ${job?.state === "stopped" && html`<p class="sg-note" role="status">Cancelado.</p>`}
          ${job?.state === "failed" && html`<p class="sg-warn" role="alert">${job.error}</p>`}
          <div class="sg-options">
            <div><span>Copias</span><span class="sg-count"><button type="button" class="round" aria-label="Una copia menos" disabled=${copies < 2} onClick=${() => setCopies(copies - 1)}>−</button><output>${copies}</output><button type="button" class="round" aria-label="Una copia más" disabled=${copies > 19} onClick=${() => setCopies(copies + 1)}>+</button></span></div>
            <div><span>Hojas</span><${Pills} label="Qué hojas" value=${which} onChange=${setWhich} options=${[{ value: "all", label: "Todas" }, { value: "one", label: "Una" }, { value: "some", label: "Algunas" }]} /></div>
            ${which === "some" && html`<div><span>De la</span><span class="sg-count">${[0, 1].map((i) => html`${i === 1 && "a la"}<input type="number" inputmode="numeric" min="1" max=${sheets} value=${range[i]} aria-label=${i ? "Última hoja" : "Primera hoja"} onInput=${(event) => setRange(range.map((one, j) => (j === i ? Number(event.target.value) : one)))} />`)}</span></div>`}
            <div><span>Tinta</span><${Pills} label="Tinta" value=${color} onChange=${setColor} options=${[{ value: "false", label: "Solo negro" }, { value: "true", label: "Color" }]} /></div>
            <div class="sg-switch"><span>A doble cara</span><${Toggle} on=${duplex} disabled=${book.layout === "booklet"} label="A doble cara" onChange=${setBoth} /></div>
          </div>
          <button type="button" class="sg-primary" disabled=${!pages} onClick=${send}><${Icon} name="print" />${sure ? `¿Seguro? Saldrán ${many}` : `Imprimir ${many}`}</button>`}
    ${problem && html`<p class="sg-warn" role="alert">${problem}</p>`}
  </div>`;
}

function Preview({ stamp, ready, onMade }) {
  const [made, setMade] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!ready) return setMade(null);
    let alive = true;
    songsApi("/book").then((answer) => { if (alive) { setMade(answer); onMade(answer.pages); setError(""); } }, (problem) => alive && setError(problem.message));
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
  const [pages, setPages] = useState(0);
  const set = (changes) => act("/book", "PUT", changes);
  // The pages are the server's: they change when it has the book, not when the tap is shown.
  const stamp = JSON.stringify([data.kept, chosen.map((song) => [song.id, song.rev])]);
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
        </div>
        ${chosen.length > 2 && html`<${Pills} label="Orden de las canciones" value=${book.sort} onChange=${(sort) => set({ sort })} options=${SORTS} />
          <div class="sg-row"><p class="sg-note">${{ hand: "Arrástralas para ordenarlas.", title: "Por título. Las nuevas entran en su sitio.", author: "Por autor, y las que no tienen al final.", sheets: "Como venían en las hojas, tanda a tanda.", random: "Mezcladas. Las nuevas van al final." }[book.sort]}</p>
          ${book.sort === "random" && html`<button type="button" class="btn small" onClick=${() => set({ sort: "random" })}><${Icon} name="refresh" />Mezclar otra vez</button>`}</div>`}
        ${chosen.length > 0 && html`<${Order} songs=${chosen} onChange=${(order) => set({ order })} onDrop=${(id) => dropSong(chosen.find((song) => song.id === id), book, act)} />`}
        <button type="button" class="btn sc-choose" onClick=${() => setChoosing(true)}><${Icon} name="list" />${rest.length ? `Elegir canciones · ${rest.length} fuera` : "Elegir canciones"}</button>
        ${choosing && html`<${Chooser} songs=${usable} chosen=${chosen.map((song) => song.id)} repeated=${data.repeated} batches=${data.batches} onClose=${() => setChoosing(false)}
          onAdd=${(add) => set({ add })} onDrop=${(drop) => set({ drop })} />`}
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
        ${book.layout === "two" && html`<p class="sg-note">Todas las páginas salen en horizontal. Para imprimir a doble cara, gira por el lado corto. Si vas a cortarlas por la mitad, mejor a una cara.</p>`}
        ${book.layout === "four" && html`<p class="sg-note">Si vas a cortar las hojas, imprímelas a una cara: así las canciones quedan en orden.</p>`}
        ${book.layout === "booklet" && html`<p class="sg-note">Imprime a doble cara, girando por el lado corto. Dobla las hojas por la mitad y grápalas.</p>`}
        <div class="sg-options">
          <div><span>Páginas</span><${Pills} label="Páginas" value=${book.style} onChange=${(style) => set({ style, cover_color: style === "navidad" })} options=${[{ value: "navidad", label: "En color" }, { value: "sencillo", label: "En negro" }]} /></div>
          ${book.chords && html`<div><span>Acordes</span><${Pills} label="Nombre de los acordes" value=${book.notation} onChange=${(notation) => set({ notation })} options=${[{ value: "english", label: "C D E" }, { value: "latin", label: "Do Re Mi" }]} /></div>`}
          ${book.chords && html`<div class="sg-switch"><span>Repeticiones enteras</span><${Toggle} on=${book.again} label="Repeticiones enteras" onChange=${(again) => set({ again })} /></div>`}
          <div class="sg-switch"><span>Índice</span><${Toggle} on=${book.index} label="Índice" onChange=${(index) => set({ index })} /></div>
          ${book.index && book.sort !== "title" && html`<div class="sg-switch"><span>Índice de la A a la Z</span><${Toggle} on=${book.index_az} label="Índice de la A a la Z" onChange=${(index_az) => set({ index_az })} /></div>`}
        </div>
      </div>
    </div>
    <div class="sg-column sg-side">
      ${chosen.length > 0 && html`<${Print} pages=${pages} book=${book} stamp=${stamp} />`}
      <${Preview} stamp=${stamp} ready=${chosen.length > 0} onMade=${setPages} />
      ${chosen.length > 0 && html`<a class="sg-primary sg-wide" ...${pdf}><${Icon} name="download" />${{ words: "PDF solo letra", chords: "PDF con acordes", mine: "PDF de mi versión" }[version]}</a>`}
    </div>
  </div>`;
}

const when = (seconds) => {
  const date = new Date(seconds * 1000);
  const day = date.toDateString() === new Date().toDateString() ? "hoy" : "mañana"; // it lasts 24 hours
  return `${day} a las ${date.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}`;
};

const WITH = [
  { value: "true", label: "Letra y acordes" },
  { value: "false", label: "Solo letra" },
];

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
  if (!count) return html`<p class="card empty">Elige antes las canciones en <a href=${`${home}/libro`}>Cancioneros</a>.</p>`;
  return html`<div class="card sg-box sg-share">
    ${share
      ? html`<img class="sg-qr" src=${share.qr} alt="QR del cancionero" />
        <h3>Abierto hasta ${when(share.end)}</h3>
        <p>Quien lo escanee ve ${songs}${led ? ", solo la letra mientras se canta en directo" : ""}. Los cambios que hagas también le llegan.</p>
        ${!led && html`<${Pills} label="Qué se comparte" value=${String(share.chords)} disabled=${busy} onChange=${(value) => send({ open: true, same: true, chords: value === "true" })} options=${WITH} />`}
        ${!data.public && html`<p class="sg-warn">Solo funciona en el Wi‑Fi de casa: Atalaya no tiene dirección pública (public_host).</p>`}
        <div class="sg-row sg-center">
          <button type="button" class="sg-primary" onClick=${async () => {
            if (!navigator.share) return copyText(share.url);
            await navigator.share({ title: book.title, url: share.url }).catch((error) => error?.name === "AbortError" || copyText(share.url));
          }}><${Icon} name=${navigator.share ? "share" : "copy"} />${navigator.share ? "Enviar enlace" : "Copiar enlace"}</button>
          <a class="btn" ...${poster}><${Icon} name="download" />Cartel con el QR</a>
        </div>
        <div class="sg-row sg-center">
          <button type="button" class="btn small" disabled=${busy} title="El mismo QR sigue valiendo" onClick=${() => send({ open: true, same: true, chords: share.chords })}><${Icon} name="clock" />24 horas desde ahora</button>
          <${Sure} class="btn small quiet" disabled=${busy} icon="refresh" ask="El QR de ahora dejará de valer. ¿Cambiarlo?" run=${() => send({ open: true, chords: share.chords })}>Otro QR<//>
          <${Sure} class="btn small quiet" disabled=${busy} icon="x" ask=${led ? "Se acaba también el directo. ¿Cerrar?" : "Nadie podrá abrirlo. ¿Cerrar?"} run=${() => send({ open: false })}>Cerrar acceso<//>
        </div>`
      : html`<span class="sg-share-icon"><${Icon} name="qr" /></span>
        <h3>El cancionero en cada móvil</h3>
        <p>Crea un QR y cualquiera podrá abrir ${songs} en su dispositivo durante 24 horas, sin instalar nada. Solo ve el cancionero, nada más de la casa.</p>
        ${!data.public && html`<p class="sg-warn">Funcionará solo en el Wi‑Fi de casa: Atalaya no tiene dirección pública (public_host).</p>`}
        <${Pills} label="Qué se comparte" value=${String(chords)} onChange=${(value) => setChords(value === "true")} options=${WITH} />
        <button type="button" class="sg-primary" disabled=${busy} onClick=${() => send({ open: true, chords })}><${Icon} name="qr" />Crear QR para 24 horas</button>`}
  </div>`;
}
