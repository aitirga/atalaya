// «Cancionero» (Casa › Tools): song sheets photographed and read by the AI, their chords put right in an
// editor (song-editor.js), the chosen songs as a book to print or to share with a QR (songs-book.js), and that
// book sung together, with somebody leading (songs-live.js).
// The server's side is atalaya_server/songs/.

import { html, useCallback, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { find } from "../../songbook/find.js";
import { chordsOf, countDoubts, keyOf, showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { forget, resume } from "../songs-saver.js";
import { BookTab, ShareTab } from "./songs-book.js";
import { BatchHead, BatchSheet, Search, SongWords, byBatch } from "./songs-cards.js";
import { SongEditor } from "./song-editor.js";
import { LiveTab } from "./songs-live.js";

const HOME = "#/casa/tools/canciones";
const TABS = [
  { value: "", label: "Canciones", icon: "note" },
  { value: "libro", label: "Imprimir", icon: "book" },
  { value: "qr", label: "Compartir", icon: "qr" },
  { value: "directo", label: "En directo", icon: "users" },
];
const PHOTO_SIDE = 3200; // px, as the server keeps them (songs/reader.py)
const PAGES = 4; // photos of one song at most

/** `leaving`: the page is going away, and the browser finishes sending it anyway. */
export async function songsApi(path = "", method = "GET", data, leaving = false) {
  const file = data instanceof Blob;
  const response = await fetch(`api/songs${path}`, {
    method,
    body: file ? data : data && JSON.stringify(data),
    headers: data && !file ? { "Content-Type": "application/json" } : {},
    cache: "no-store",
    keepalive: leaving,
  });
  const answer = response.headers.get("Content-Type")?.includes("json") ? await response.json() : null;
  if (!response.ok) {
    const error = new Error(response.status === 413 ? "La foto pesa demasiado" : answer?.error || (await response.text().catch(() => "")).slice(0, 160) || "No hay conexión con Atalaya");
    error.answer = answer;
    error.gone = response.status === 404;
    throw error;
  }
  return answer;
}

/** Any photo of the phone as a JPEG of a sensible size: HEIC too, which only the phone itself can open. */
async function shrink(file) {
  try {
    const picture = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, PHOTO_SIDE / Math.max(picture.width, picture.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
    picture.close();
    return (await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9))) || file;
  } catch {
    return file; // the server says what is wrong with it
  }
}

const subOf = () => location.hash.replace(/^#\/?/, "").split("/")[3] || "";

function useSub() {
  const [sub, setSub] = useState(subOf);
  useEffect(() => {
    const follow = () => setSub(subOf());
    addEventListener("hashchange", follow);
    return () => removeEventListener("hashchange", follow);
  }, []);
  return sub;
}

// ---- new songs ------------------------------------------------------------------------------------

// The photos on their way. They go on, and those that could not be sent wait here, if somebody leaves the tab.
const upload = { progress: null, left: null, changed: () => {} };
const uploading = (changes) => {
  Object.assign(upload, changes);
  upload.changed();
};

/** Send photos to be read, a song each group. */
async function sendPhotos(groups, onSent) {
  const total = groups.flat().length;
  let sent = 0;
  let done = 0;
  uploading({ left: null });
  try {
    for (const group of groups) {
      const photos = [];
      for (const file of group) {
        sent += 1;
        uploading({ progress: total === 1 ? "Subiendo la foto…" : `Subiendo la foto ${sent} de ${total}…` });
        photos.push((await songsApi("/photos", "POST", await shrink(file))).photo);
      }
      onSent(await songsApi("/read", "POST", { photos }));
      done += 1;
    }
  } catch (error) {
    toast(error.message);
  }
  const left = groups.slice(done);
  uploading({ progress: null, left: left.length ? left : null });
}

function useUpload() {
  const [, draw] = useState(0);
  useEffect(() => {
    upload.changed = () => draw((n) => n + 1);
    return () => { upload.changed = () => {}; };
  }, []);
  return upload;
}

function Capture({ ai, onSent, onWrite }) {
  const camera = useRef(null);
  const files = useRef(null);
  const [drag, setDrag] = useState(false);
  const [several, setSeveral] = useState(null); // photos picked at once: a song each, or the pages of one
  const [one, setOne] = useState("each");
  const { progress, left } = useUpload(); // `left`: the groups that could not be sent, to try again
  const busy = progress !== null;
  const send = (groups) => {
    setSeveral(null);
    sendPhotos(groups, onSent);
  };
  const missing = left?.flat().length;
  const take = (list) => {
    const photos = [...list].filter((file) => file.type.startsWith("image/") || /\.(hei[cf]|jpe?g|png|webp)$/i.test(file.name));
    if (!photos.length) return;
    setOne("each");
    if (photos.length === 1) send([...(left || []), photos]);
    else setSeveral(photos);
  };
  const pick = (event) => {
    take(event.target.files);
    event.target.value = "";
  };
  return html`<div class=${`card sg-capture${drag ? " dragging" : ""}`} aria-busy=${busy ? "true" : null}
    onDragOver=${(event) => { event.preventDefault(); setDrag(true); }}
    onDragLeave=${(event) => event.currentTarget.contains(event.relatedTarget) || setDrag(false)}
    onDrop=${(event) => { event.preventDefault(); setDrag(false); if (ai && !busy) take(event.dataTransfer.files); }}>
    <input hidden ref=${camera} type="file" accept="image/*" capture="environment" onChange=${pick} />
    <input hidden ref=${files} type="file" accept="image/*" multiple onChange=${pick} />
    <div class="sg-capture-head">
      <h3>Digitalizar una canción</h3>
      <p>${ai ? "Haz una foto a la hoja. La IA saca la letra y los acordes escritos a mano." : "Para leer fotos falta la clave de OpenAI en la configuración de Atalaya. Puedes escribir o pegar canciones."}</p>
    </div>
    ${left && !several && html`<div class="sg-several">
      <b>${missing === 1 ? "Falta 1 foto por leer" : `Faltan ${missing} fotos por leer`}</b>
      <div class="sg-row">
        <button type="button" class="sg-primary" onClick=${() => send(left)}><${Icon} name="refresh" />Reintentar</button>
        <button type="button" class="btn small" onClick=${() => uploading({ left: null })}>Descartar</button>
      </div>
    </div>`}
    ${several
      ? html`<div class="sg-several">
          <b>${several.length} fotos</b>
          <${Pills} wrap label="Qué son" value=${one} onChange=${setOne} options=${[
            { value: "each", label: "Una canción en cada foto" },
            { value: "one", label: "Páginas de la misma canción" },
          ]} />
          ${one === "one" && several.length > PAGES && html`<p class="sg-warn">Una canción admite ${PAGES} fotos.</p>`}
          <div class="sg-row">
            <button type="button" class="sg-primary" disabled=${one === "one" && several.length > PAGES} onClick=${() => send([...(left || []), ...(one === "one" ? [several] : several.map((photo) => [photo]))])}><${Icon} name="sparkles" />Leer</button>
            <button type="button" class="btn small" onClick=${() => setSeveral(null)}>Cancelar</button>
          </div>
        </div>`
      : html`<div class="sg-uploads">
          <button type="button" class="sg-shoot" disabled=${!ai || busy} onClick=${() => camera.current.click()}><${Icon} name="camera" />Hacer foto</button>
          <button type="button" disabled=${!ai || busy} onClick=${() => files.current.click()}><${Icon} name="gallery" />Elegir fotos</button>
          <button type="button" disabled=${busy} onClick=${onWrite}><${Icon} name="pen" />Escribir o pegar</button>
        </div>`}
    ${busy && html`<p class="sg-progress" role="status">${progress}</p>`}
  </div>`;
}

const EXAMPLE = "Do              Sol7\nNoche de paz, noche de amor\n\nEstribillo\n[Fa]También entre [Do]corchetes";

function WriteSheet({ onClose, onCreate }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  return html`<${Sheet} expanded title="Escribir o pegar" label="Escribir o pegar una canción" onClose=${onClose} className="sg-write">
    <form onSubmit=${async (event) => {
      event.preventDefault();
      setBusy(true);
      if (!(await onCreate({ title, text }))) setBusy(false);
    }}>
      <label>Título<input value=${title} maxlength="120" required onInput=${(event) => setTitle(event.target.value)} /></label>
      <label>Letra, con los acordes encima o entre corchetes
        <textarea rows="14" spellcheck="false" placeholder=${EXAMPLE} value=${text} onInput=${(event) => setText(event.target.value)}></textarea>
      </label>
      <button class="sg-primary" disabled=${busy || !title.trim()}><${Icon} name="check" />Crear canción</button>
    </form>
  <//>`;
}

// ---- the songs ------------------------------------------------------------------------------------

function SongCard({ song, line, query, notation, inside, repeated, playing, tips, onBook, onRetry, onRemove }) {
  const doubts = song.pending ? 0 : countDoubts(song) + song.doubts.length;
  const chords = song.pending ? [] : chordsOf(song);
  const picture = song.photos[0]
    ? html`<img src=${`api/songs/photos/${song.photos[0]}?small`} alt="" loading="lazy" />`
    : html`<span class="sg-thumb"><${Icon} name="note" /></span>`;
  if (song.pending || (song.failed && !song.sections.length)) {
    return html`<div class=${`card sg-song ${song.pending ? "reading" : "failed"}`} role="status">
      ${picture}
      <span class="sg-song-text"><b>${song.pending ? "Leyendo la foto…" : "No se pudo leer"}</b>
        <small>${song.pending ? "Letra y acordes, en menos de un minuto" : song.failed}</small></span>
      ${!song.pending && html`<span class="sg-row">
        <button type="button" class="round" aria-label="Volver a leer" title="Volver a leer" onClick=${onRetry}><${Icon} name="refresh" /></button>
        <button type="button" class="round" aria-label="Eliminar" title="Eliminar" onClick=${onRemove}><${Icon} name="trash" /></button>
      </span>`}
    </div>`;
  }
  return html`<article class="card sc-card">
    ${song.photos[0] && html`<img src=${`api/songs/photos/${song.photos[0]}?small`} alt="" loading="lazy" />`}
    <a class="sc-open" href=${`${HOME}/${song.id}`}><${SongWords} song=${song} line=${line} query=${query} /></a>
    <span class="sg-tags">
      ${repeated && html`<span class="sg-tag warn">Repetida</span>`}
      ${doubts > 0 && html`<span class="sg-tag warn">${doubts === 1 ? "1 duda" : `${doubts} dudas`}</span>`}
      ${song.capo > 0 && chords.length > 0 && html`<span class="sg-tag warn">Tono por ajustar</span>`}
      ${chords.length ? html`<span class="sg-tag">${showChord(keyOf(song) || chords[0], notation)}</span>` : html`<span class="sg-tag quiet">${playing ? "Buscando acordes…" : "Sin acordes"}</span>`}
      ${song.guess && html`<span class="sg-tag warn">Acordes aproximados</span>`}
      ${tips > 0 && html`<span class="sg-tag warn">${tips === 1 ? "1 propuesta" : `${tips} propuestas`}</span>`}
      ${song.trans && html`<span class="sg-tag">${song.trans}</span>`}
      ${song.asked && html`<span class="sg-tag">Pedida</span>`}
    </span>
    <button type="button" class="sc-in" aria-pressed=${String(inside)} aria-label=${inside ? `Quitar ${song.title} del cancionero` : `Poner ${song.title} en el cancionero`} title=${inside ? "En el cancionero" : "Poner en el cancionero"} onClick=${onBook}><${Icon} name=${inside ? "check" : "plus"} /></button>
  </article>`;
}

const FILTERS = [
  { value: "all", label: "Todas", is: () => true },
  { value: "in", label: "En el cancionero", is: (song, book) => book.songs.includes(song.id) },
  { value: "out", label: "Fuera", is: (song, book) => !book.songs.includes(song.id) },
  { value: "twice", label: "Repetidas", is: (song, book, repeated) => !!repeated[song.id] },
  { value: "doubts", label: "Por revisar", is: (song) => countDoubts(song) + song.doubts.length > 0 },
  { value: "asked", label: "Pedidas", is: (song) => !!song.asked },
  { value: "guess", label: "Acordes aproximados", is: (song) => !!song.guess },
  { value: "tips", label: "Con propuestas", is: (song, book, repeated, tips) => !!tips[song.id] },
  { value: "bare", label: "Sin acordes", is: (song) => !chordsOf(song).length },
];

function Library({ data, act, setData }) {
  const [writing, setWriting] = useState(false);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const [byName, setByName] = useState(false);
  const [folded, setFolded] = useState([]); // batches with their songs put away
  const [editing, setEditing] = useState(null);
  const create = async (song) => {
    const answer = await act("", "POST", song);
    if (!answer) return false;
    setWriting(false);
    location.hash = `${HOME}/${answer.id}`;
    return true;
  };
  const { book } = data;
  const read = data.songs.filter((song) => !song.pending && (song.sections.length || !song.failed));
  const waiting = data.songs.filter((song) => !read.includes(song)); // being read, or that could not be
  const filters = FILTERS.map(({ is, ...item }) => ({ ...item, hint: String(read.filter((song) => is(song, book, data.repeated, data.tips || {})).length) })).filter((item) => item.value === "all" || item.value === filter || (item.hint !== "0" && item.hint !== String(read.length)));
  const { is } = FILTERS.find((item) => item.value === filter);
  const listed = read.filter((song) => is(song, book, data.repeated, data.tips || {}));
  if (byName) listed.sort((a, b) => a.title.localeCompare(b.title, "es"));
  const shown = find(listed, search);
  const groups = search || byName ? null : byBatch(listed, data.batches);
  const edited = data.batches.find((batch) => batch.id === editing);
  const card = (song, line) => html`<${SongCard} key=${song.id} song=${song} line=${line} query=${search} notation=${book.notation} inside=${book.songs.includes(song.id)} repeated=${!!data.repeated[song.id]} playing=${data.playing.includes(song.id)} tips=${data.tips?.[song.id]}
    onBook=${() => act("/book", "PUT", book.songs.includes(song.id) ? { drop: song.id } : { add: [song.id] })}
    onRetry=${() => act(`/${song.id}/read`, "POST", {})}
    onRemove=${() => act(`/${song.id}`, "DELETE")} />`;
  return html`
    <${Capture} ai=${data.ai} onSent=${setData} onWrite=${() => setWriting(true)} />
    ${waiting.length > 0 && html`<div class="sg-list">${waiting.map((song) => card(song))}</div>`}
    ${read.length > 0 && html`<div class="sc-find">
        <div class="sc-row">
          ${read.length > 5 && html`<${Search} value=${search} onChange=${setSearch} onEnter=${() => shown.length && (location.hash = `${HOME}/${shown[0].song.id}`)} />`}
          ${read.length > 2 && html`<button type="button" class="btn small" title="Cambiar el orden" onClick=${() => setByName(!byName)}>${byName ? "A–Z" : "Recientes"}</button>`}
        </div>
        <${Pills} label="Qué canciones" value=${filter} onChange=${setFilter} options=${filters} />
      </div>
      ${groups ? groups.map(({ batch, songs }) => {
        const missing = songs.filter((song) => !book.songs.includes(song.id) && !data.repeated[song.id]).map((song) => song.id);
        const open = !folded.includes(batch.id);
        return html`<section class="sc-from" key=${batch.id}>
          <${BatchHead} batch=${batch} count=${songs.length} all=${!missing.length} open=${open} onOpen=${() => setFolded(open ? [...folded, batch.id] : folded.filter((id) => id !== batch.id))} onEdit=${() => setEditing(batch.id)}
            onAll=${() => act("/book", "PUT", missing.length ? { add: missing } : { songs: book.songs.filter((id) => !songs.some((song) => song.id === id)) })} />
          ${open && html`<div class="sc-cards">${songs.map((song) => card(song))}</div>`}</section>`;
      }) : html`<div class="sc-cards">${shown.map(({ song, line }) => card(song, line))}</div>`}
      ${!shown.length && html`<p class="card empty">${search ? "No hay ninguna con esas palabras." : "Aquí no hay ninguna."}</p>`}`}
    ${edited && html`<${BatchSheet} batch=${edited} batches=${data.batches} songs=${data.songs} act=${act} onClose=${() => setEditing(null)} />`}
    ${writing && html`<${WriteSheet} onClose=${() => setWriting(false)} onCreate=${create} />`}
  `;
}

// ---- the tool -------------------------------------------------------------------------------------

export function Songbook() {
  const [data, show] = useState(null);
  const [error, setError] = useState("");
  const sub = useSub();
  /** The songs as they come, with what this device has not been able to save yet. */
  const setData = useCallback((answer) => show({ ...answer, songs: resume(answer.songs, songsApi, onSaved) }), []);
  const onSaved = useCallback((saved) => show((now) => now && { ...now, songs: now.songs.map((item) => (item.id === saved.id ? { ...item, ...saved } : item)) }), []);
  const load = useCallback(() => songsApi().then((answer) => { setData(answer); setError(""); }, (problem) => setError(problem.message)), []);
  useEffect(() => { load(); }, []);
  const act = useCallback(async (path, method, body) => {
    try {
      const answer = await songsApi(path, method, body);
      if (answer.songs) setData(answer);
      return answer;
    } catch (problem) {
      toast(problem.message);
      return null;
    }
  }, []);
  const reading = data?.playing.length > 0 || data?.songs.some((song) => song.pending); // or their chords are on their way
  useEffect(() => {
    if (!reading) return;
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, [reading]);
  // Somebody else at home may be adding songs at the same time.
  useEffect(() => {
    const timer = setInterval(() => document.hidden || load(), 15_000);
    return () => clearInterval(timer);
  }, []);
  // Coming back to the tool, or to a tab: another device may have changed the songs.
  useEffect(() => {
    const back = () => document.hidden || load();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) first.current = false;
    else load();
  }, [sub]);

  if (!data) return error ? html`<button type="button" class="card empty" onClick=${load}>${error} · Reintentar</button>` : html`<div class="card empty">Abriendo el cancionero…</div>`;
  const song = /^[0-9a-f]{12}$/.test(sub) ? data.songs.find((item) => item.id === sub) : null;
  const singing = location.hash.endsWith("/directo"); // put right in the middle of singing, which goes on behind
  const back = singing ? `${HOME}/directo` : HOME;
  const editor = song && !song.pending && html`<${SongEditor}
      key=${song.id}
      kept=${song}
      ai=${data.ai}
      playing=${data.playing.includes(song.id)}
      onPlay=${() => act(`/${song.id}/play`, "POST", {})}
      notation=${data.book.notation}
      onNotation=${(notation) => act("/book", "PUT", { notation })}
      onRead=${async () => forget(song.id) || ((await act(`/${song.id}/read`, "POST", {})) && (location.hash = back))}
      onRemove=${async () => forget(song.id) || ((await act(`/${song.id}`, "DELETE")) && (location.hash = back))}
      home=${back}
    />`;
  if (editor && !singing) return editor;
  const tab = singing ? "directo" : TABS.some((item) => item.value === sub) ? sub : "";
  return html`<div class="songs">
    <div class="sg-head">
      <h2>Cancionero</h2>
      <nav class="seg" aria-label="Cancionero">${TABS.map((item) => html`<a key=${item.value} href=${`${HOME}${item.value && `/${item.value}`}`} aria-current=${item.value === tab ? "page" : null}
        onClick=${(event) => { event.preventDefault(); location.replace(event.currentTarget.href); }}><${Icon} name=${item.icon} />${item.label}${item.value === "directo" && data.live && html`<i class="sl-dot" title=${`Dirige ${data.live}`}></i>`}</a>`)}</nav>
    </div>
    ${tab === "libro" ? html`<${BookTab} data=${data} act=${act} home=${HOME} />`
      : tab === "qr" ? html`<${ShareTab} data=${data} act=${act} home=${HOME} />`
      : tab === "directo" ? html`<${LiveTab} data=${data} load=${load} home=${HOME} edited=${editor ? song : null} editor=${editor} />`
      : html`<${Library} data=${data} act=${act} setData=${setData} />`}
  </div>`;
}
