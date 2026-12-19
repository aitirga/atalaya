import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { captureKey } from "./autosave.js";
import { requestNutrition } from "./common.js";

// Keep outstanding shots in memory across retakes, a failed analysis or closing the scanner.
// The server acknowledges the same key if only the response was lost.
export function useAlbum(person) {
  const queue = useRef(new Map());
  const [pending, update] = useState([]);
  const refresh = () => update([...queue.current.values()].map(({ side, failed }) => ({ side, failed })));

  async function send(shot) {
    shot.failed = false;
    refresh();
    for (let attempt = 0; attempt < 3; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 20000);
      try {
        const { key, side, image } = shot;
        const result = await requestNutrition(person, "keepPhysique", { key, side, image }, controller.signal);
        if (!result.kept) throw new Error();
        queue.current.delete(key);
        refresh();
        return;
      } catch (error) {
        if (error.status && error.status < 500) break;
        if (attempt < 2) await new Promise((resolve) => setTimeout(resolve, 750 * (attempt + 1)));
      } finally {
        clearTimeout(timer);
      }
    }
    shot.failed = true;
    refresh();
  }
  function keep(image, side) {
    const key = captureKey();
    const shot = { key, image, side };
    queue.current.set(key, shot);
    send(shot);
    return key;
  }
  function retry() {
    for (const shot of queue.current.values()) if (shot.failed) send(shot);
  }
  useEffect(() => {
    if (!pending.length) return;
    addEventListener("online", retry);
    return () => {
      removeEventListener("online", retry);
    };
  }, [pending.length]);
  return { keep, pending, retry };
}

export function PhotoStatus({ album, paired }) {
  const failed = album.pending.filter((shot) => shot.failed);
  if (failed.length) return html`<div class="nu-error" role="alert">
    Sin guardar · ${failed.map((shot) => shot.side).join(", ")}. Mantén abierto Nutrition.
    <button class="nu-link" onClick=${album.retry}>Reintentar guardado</button></div>`;
  return html`<small role="status">${album.pending.length
    ? "Guardando en privado · " + album.pending.map((shot) => shot.side).join(", ") + ". No salgas de Nutrition."
    : (paired ? "Frente y perfil guardados" : "Frente guardado") + " en privado. Las verás en el historial de medidas."}</small>`;
}

/**
 * The private photos of a measurement: the ones it was read from, or for an older one, that day's.
 * Loaded only when shown; tap one to see it full screen.
 */
export function MeasurePhotos({ row }) {
  const [photos, setPhotos] = useState(null),
    [open, show] = useState(null),
    dialog = useRef();
  // A modal dialog sits in the top layer, above the sheet whatever transform it has.
  useEffect(() => {
    const d = dialog.current;
    if (open && d && !d.open) d.showModal();
    if (!open && d?.open) d.close();
  }, [open]);
  useEffect(() => {
    let live = true;
    fetch("api/nutrition/photos?day=" + encodeURIComponent(row.day), { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : { photos: [] }))
      .then(({ photos: list }) => {
        const own = row.photos?.length ? list.filter((p) => row.photos.includes(p.key)) : list;
        if (live) setPhotos(own.length || !row.photos?.length ? own : list);
      })
      .catch(() => live && setPhotos([]));
    return () => {
      live = false;
    };
  }, [row.day, (row.photos || []).join()]);
  if (!photos?.length) return photos ? null : html`<small>Cargando fotos…</small>`;
  const src = (p) => "api/nutrition/photos/" + encodeURIComponent(p.name);
  return html`<div class="nu-mphotos">
    ${photos.map(
      (p) => html`<button type="button" onClick=${() => show(p)} aria-label=${"Ver la foto de " + p.side + " de las " + p.time}>
      <img src=${src(p)} alt="" loading="lazy" decoding="async"/><small>${p.side === "perfil" ? "Perfil" : "Frente"} · ${p.time}</small></button>`,
    )}
    <dialog ref=${dialog} class="nu-photo-full" aria-label="Foto" onClick=${() => show(null)} onClose=${() => show(null)}>
      ${open && html`<img src=${src(open)} alt=${"Foto de " + open.side}/><small>${open.side === "perfil" ? "Perfil" : "Frente"} · ${open.time} · Toca para cerrar</small>`}</dialog>
  </div>`;
}
