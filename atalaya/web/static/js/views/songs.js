// «Cancionero» (Casa › Tools): song sheets photographed and read by the AI, their chords put right in an
// editor (song-editor.js), the chosen songs as a book to print or to share with a QR (songs-book.js), and that
// book sung together, with somebody leading (songs-live.js).
// The server's side is atalaya_server/songs/.

import { html, useCallback, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { chordsOf, countDoubts, firstWords, showChord } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { forget, resume } from "../songs-saver.js";
import { BookTab, ShareTab } from "./songs-book.js";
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

function SongCard({ song, notation, onRetry, onRemove }) {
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
  return html`<a class="card sg-song" href=${`${HOME}/${song.id}`}>
    ${picture}
    <span class="sg-song-text"><b>${song.title}</b>
      <small>${firstWords(song) || song.author || "Sin letra todavía"}</small>
      <span class="sg-tags">
        ${doubts > 0 && html`<span class="sg-tag warn">${doubts === 1 ? "1 duda por revisar" : `${doubts} dudas por revisar`}</span>`}
        ${song.trans && html`<span class="sg-tag">${song.trans}</span>`}
        ${song.capo > 0 && chords.length > 0 && html`<span class="sg-tag warn">Tono por ajustar</span>`}
        ${chords.length ? html`<span class="sg-tag">${chords.slice(0, 5).map((name) => showChord(name, notation)).join(" · ")}</span>` : html`<span class="sg-tag quiet">Sin acordes</span>`}
      </span>
    </span>
    <${Icon} name="chevron" />
  </a>`;
}

const plain = (text) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function Library({ data, act, setData }) {
  const [writing, setWriting] = useState(false);
  const [search, setSearch] = useState("");
  const create = async (song) => {
    const answer = await act("", "POST", song);
    if (!answer) return false;
    setWriting(false);
    location.hash = `${HOME}/${answer.id}`;
    return true;
  };
  const words = plain(search.trim());
  const shown = data.songs.filter((song) => !words || plain(`${song.title} ${song.author} ${firstWords(song)}`).includes(words));
  return html`
    <${Capture} ai=${data.ai} onSent=${setData} onWrite=${() => setWriting(true)} />
    ${data.songs.length > 0 &&
    html`<div class="sg-list-head"><h3>${data.songs.length === 1 ? "1 canción" : `${data.songs.length} canciones`}</h3>
      ${data.songs.length > 8 && html`<label class="sg-search"><${Icon} name="search" /><input type="search" placeholder="Buscar" aria-label="Buscar canción" value=${search} onInput=${(event) => setSearch(event.target.value)} /></label>`}
    </div>
    <div class="sg-list">${shown.map((song) => html`<${SongCard} key=${song.id} song=${song} notation=${data.book.notation}
      onRetry=${() => act(`/${song.id}/read`, "POST", {})}
      onRemove=${() => act(`/${song.id}`, "DELETE")} />`)}</div>
    ${!shown.length && html`<p class="card empty">Ninguna canción se llama así.</p>`}`}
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
  const reading = data?.songs.some((song) => song.pending);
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
  if (song && !song.pending) {
    return html`<${SongEditor}
      key=${song.id}
      kept=${song}
      ai=${data.ai}
      notation=${data.book.notation}
      onNotation=${(notation) => act("/book", "PUT", { notation })}
      onRead=${async () => forget(song.id) || ((await act(`/${song.id}/read`, "POST", {})) && (location.hash = HOME))}
      onRemove=${async () => forget(song.id) || ((await act(`/${song.id}`, "DELETE")) && (location.hash = HOME))}
      home=${HOME}
    />`;
  }
  const tab = TABS.some((item) => item.value === sub) ? sub : "";
  return html`<div class="songs">
    <div class="sg-head">
      <h2>Cancionero</h2>
      <nav class="seg" aria-label="Cancionero">${TABS.map((item) => html`<a key=${item.value} href=${`${HOME}${item.value && `/${item.value}`}`} aria-current=${item.value === tab ? "page" : null}
        onClick=${(event) => { event.preventDefault(); location.replace(event.currentTarget.href); }}><${Icon} name=${item.icon} />${item.label}${item.value === "directo" && data.live && html`<i class="sl-dot" title=${`Dirige ${data.live}`}></i>`}</a>`)}</nav>
    </div>
    ${tab === "libro" ? html`<${BookTab} data=${data} act=${act} home=${HOME} />`
      : tab === "qr" ? html`<${ShareTab} data=${data} act=${act} home=${HOME} />`
      : tab === "directo" ? html`<${LiveTab} data=${data} load=${load} home=${HOME} />`
      : html`<${Library} data=${data} act=${act} setData=${setData} />`}
  </div>`;
}
