// The picture of a song: drawn by the agent from what the song tells (the server's side is songs/art.py), or one of
// their own. It goes on the song's card, on the phones of who sings along and on the TV.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { SongCover } from "../../songbook/cover.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { shrink } from "./songs.js";

/** `about` is what the server says of the pictures: { draws, drawing, undrawn }. */
export function SongPicture({ song, about, act }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const file = useRef(null);
  const drawing = about.drawing.includes(song.id);
  const problem = about.undrawn[song.id];
  const before = useRef(song.art);
  useEffect(() => {
    if (song.art && song.art !== before.current && !open) toast(`Dibujada: ${song.title}`);
    before.current = song.art;
  }, [song.art]);
  const send = async (body) => {
    setBusy(true);
    await act(`/${song.id}/art`, "POST", body);
    setBusy(false);
  };
  return html`<button type="button" class="btn small" aria-label="Dibujo de la canción" onClick=${() => setOpen(true)}><${Icon} name="gallery" /><span>${drawing ? "Dibujando…" : "Dibujo"}</span></button>
    ${open && html`<${Sheet} title="Dibujo" subtitle="Sale en su tarjeta, en los móviles y en la tele" label="Dibujo de la canción" onClose=${() => setOpen(false)} className="sp-sheet">
      <div class="sp-picture" data-busy=${drawing ? "" : null}><${SongCover} id=${song.id} art=${song.art} large /></div>
      <p class="sg-note" role="status">${drawing ? "Dibujando lo que cuenta la letra. Tarda menos de un minuto y puedes cerrar esto."
        : problem || (about.draws ? "Lo dibuja tu cuenta de ChatGPT a partir de la letra, y gasta un poco de su límite semanal." : "Para dibujarla hace falta una cuenta de ChatGPT conectada y con sitio, en Ajustes › Asistente e IA.")}</p>
      <div class="sg-row sg-center">
        <button type="button" class="btn primary" disabled=${busy || drawing || !about.draws} onClick=${() => send({ draw: true })}><${Icon} name="sparkles" />${song.art ? "Dibujar otra" : "Dibujarla"}</button>
        <button type="button" class="btn" disabled=${busy || drawing} onClick=${() => file.current.click()}><${Icon} name="camera" />Poner una mía</button>
        ${song.art && html`<button type="button" class="btn quiet" disabled=${busy || drawing} onClick=${() => send({ draw: false })}><${Icon} name="trash" />Quitarla</button>`}
      </div>
      <input ref=${file} type="file" accept="image/*" hidden onChange=${async (event) => { const [one] = event.target.files; event.target.value = ""; if (one) await send(await shrink(one)); }} />
    <//>`}`;
}
