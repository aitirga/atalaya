// «En directo»: whoever leads picks the song here, and it opens on every phone with the QR and on the TV. Its
// server's side is songs/live.py; the page the others see, songbook/book.js.

import { html, useCallback, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { find } from "../../songbook/find.js";
import { listen, useAwake } from "../../songbook/follow.js";
import { SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { Sheet } from "../sheet.js";
import { toast } from "../store.js";
import { Tone } from "./song-tone.js";
import { Search, SongWords } from "./songs-cards.js";
import { songsApi } from "./songs.js";

/** "3 móviles te siguen", or just "siguen" to who only looks. */
const followers = ({ people, mine }) => (people ? `${people} ${people === 1 ? "móvil" : "móviles"} ${mine ? "te " : ""}${people === 1 ? "sigue" : "siguen"}` : "Aún no hay móviles");

/** What is sung now, and the way to change it: one change after another, so that the last tap is what stays. */
function useLead(load) {
  const [now, setNow] = useState(null); // { live, tv, mark }
  const seen = useRef("");
  const mark = useRef("");
  const playing = useRef("");
  const line = useRef(Promise.resolve());
  const waiting = useRef(0);
  const take = useCallback((answer) => {
    if (!answer.ok) return;
    seen.current = answer.seen;
    if (waiting.current) return; // a tap is on its way: what comes back with it is newer
    const thinking = String(answer.live?.playing || "");
    if ((mark.current && mark.current !== answer.mark) || thinking !== playing.current) load(); // or chords have come
    playing.current = thinking;
    mark.current = answer.mark;
    setNow(answer);
  }, []);
  useEffect(() => listen("api/songs/live/watch", () => ({ seen: seen.current }), take), []);
  const send = useCallback((change, path = "/live") => {
    waiting.current += 1;
    // Shown at once: a song is started with the first chord, not with the server's answer.
    if (path === "/live" && !("on" in change)) setNow((old) => old?.live && { ...old, live: { ...old.live, ...("song" in change && { section: null, steps: 0 }), ...change } });
    line.current = line.current.then(async () => {
      let answer = null;
      try {
        answer = await songsApi(path, "POST", change);
      } catch (problem) {
        toast(problem.message);
        answer = await songsApi("/live/watch", "POST", { seen: "" }).catch(() => null);
      }
      waiting.current -= 1;
      if (answer) take(answer);
      return answer;
    });
    return line.current;
  }, []);
  return [now, send];
}

function Begin({ data, send, home }) {
  const [busy, setBusy] = useState(false);
  const begin = async () => {
    setBusy(true);
    await send({ on: true });
    setBusy(false);
  };
  if (!data.songs.some((song) => data.book.songs.includes(song.id) && !song.pending && song.sections.length)) return html`<p class="card empty">Elige antes las canciones en <a href=${`${home}/libro`}>Imprimir</a>.</p>`;
  return html`<div class="card sg-box sg-share">
    <span class="sg-share-icon sl-icon"><${Icon} name="users" /></span>
    <h3>Canta en directo</h3>
    <p>Tú eliges la canción y se abre sola en el móvil de quien escanee el QR, y en la tele. Ellos ven la letra, los acordes solo tú. Pueden pedir canciones, añadir otras que tengas y buscar en internet las que falten.</p>
    <button type="button" class="sg-primary" disabled=${busy} onClick=${begin}><${Icon} name="play" />Empezar</button>
    ${!data.share && html`<p class="sg-note">Se crea un QR que funciona 24 horas.</p>`}
  </div>`;
}

function Songs({ songs, others, live, pick, drop, seek }) {
  const [seeking, setSeeking] = useState("");
  const outside = async () => {
    setSeeking(search);
    if (await seek(search.trim())) setSearch("");
    setSeeking("");
  };
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const asked = songs.filter((song) => live.asks[song.id] && song.id !== live.song && !live.sung.includes(song.id)).sort((a, b) => live.asks[b.id] - live.asks[a.id]).slice(0, 6);
  const card = (song, line, key = song.id) => {
    const at = songs.indexOf(song);
    const on = song.id === live.song;
    const sung = !on && live.sung.includes(song.id);
    const added = live.added.includes(song.id);
    return html`<li key=${key}><button type="button" class=${`sc-tile sl-song${on ? " on" : ""}${sung ? " sung" : ""}`} aria-current=${on ? "true" : null} onClick=${() => pick(song.id)}>
        <em>${at >= 0 && html`${at + 1}`}${sung && html`<${Icon} name="check" />`}${added && html`<span>${song.asked ? "Pedida" : "Añadida"}</span>`}${live.asks[song.id] > 0 && !sung && html`<span class="sl-hearts">♥ ${live.asks[song.id]}</span>`}</em>
        <${SongWords} song=${song} line=${line} query=${search} /></button>
      ${added && !on && html`<button type="button" class="sl-drop" aria-label=${`Quitar ${song.title}`} title="Quitar del directo" onClick=${() => drop(song.id)}><${Icon} name="x" /></button>`}</li>`;
  };
  const shown = find(songs, search, true);
  const rest = search ? find(others, search) : all ? others.map((song) => ({ song })) : [];
  return html`<div class="card sg-box sl-list">
    ${(seek || songs.length + others.length > 9) && html`<${Search} value=${search} onChange=${setSearch} onEnter=${() => { const [first] = [...shown, ...rest]; if (first) pick(first.song.id); }} />`}
    ${asked.length > 0 && !search && html`<h3>Las que piden</h3><ul>${asked.map((song) => card(song, "", `a${song.id}`))}</ul>`}
    ${shown.length > 0 && html`${!search && html`<h3>${asked.length > 0 ? "Las elegidas" : "Elige la canción"}</h3>`}<ul>${shown.map(({ song, line }) => card(song, line))}</ul>`}
    ${others.length > 0 && !search && html`<button type="button" class="btn sc-choose" aria-expanded=${String(all)} onClick=${() => setAll(!all)}><${Icon} name=${all ? "x" : "plus"} />${all ? "Ocultar las demás" : `Ver todas: ${others.length} más`}</button>`}
    ${rest.length > 0 && html`<h3>Fuera de las elegidas</h3><ul>${rest.map(({ song, line }) => card(song, line))}</ul>`}
    ${search && !shown.length && !rest.length && html`<p class="sg-note">No hay ninguna con esas palabras.</p>`}
    ${seek && (seeking || search.trim().length > 2) && html`<button type="button" class="btn sc-choose" disabled=${!!seeking} onClick=${outside}><${Icon} name="search" />${seeking ? `Buscando «${seeking}»…` : `Buscar «${search.trim()}» en internet`}</button>`}
  </div>`;
}

function Singing({ song, songs, live, notation, chords, send, back }) {
  const index = songs.indexOf(song);
  const parts = song.sections.map((section, i) => ({ section, i })).filter(({ section }) => section.kind === "chorus" || section.lines.some((line) => line.text || (chords && line.chords.length)));
  const at = parts.findIndex(({ i }) => i === live.section);
  const paper = useRef(null);
  useEffect(() => {
    if (live.section === null) return;
    paper.current?.querySelector(`[data-section="${live.section}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [live.section]);
  useEffect(() => paper.current?.closest(".sl-now").scrollIntoView({ block: "start" }), [song.id]);
  const go = (step) => songs[index + step] && send({ song: songs[index + step].id });
  const part = (step) => {
    const next = at < 0 ? (step > 0 ? 0 : -1) : at + step;
    if (next >= parts.length) return go(1);
    send({ section: next < 0 ? null : parts[next].i });
  };
  const keys = useRef(null);
  keys.current = (event) => {
    if (event.target.closest?.("input, textarea") || event.metaKey || event.ctrlKey || event.altKey) return;
    // A page turner's pedal sends these.
    const act = { ArrowRight: () => part(1), ArrowDown: () => part(1), PageDown: () => part(1), " ": () => part(1), ArrowLeft: () => part(-1), ArrowUp: () => part(-1), PageUp: () => part(-1) }[event.key];
    if (!act || (event.key === " " && event.target.closest?.("button, a, [role=button]"))) return;
    event.preventDefault();
    act();
  };
  useEffect(() => {
    const onKey = (event) => keys.current(event);
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);
  const last = at === parts.length - 1 && at >= 0;
  return html`<div class="card se-paper sl-now">
    <div class="sl-title"><span><small>Sonando</small><h3>${index + 1}. ${song.title}</h3></span><button type="button" class="btn small sl-other" onClick=${back}><${Icon} name="list" />Elegir otra</button></div>
    ${chords && html`<div class="se-tools"><${Tone} key=${song.id} song=${song} steps=${live.steps} notation=${notation} onShift=${(by) => send({ steps: (live.steps + by) % 12 })} />
      ${live.playing.includes(song.id) ? html`<span class="sg-tag">Buscando acordes…</span>` : song.guess && html`<span class="sg-tag warn">Acordes aproximados</span>`}
      ${song.trans && html`<span class="se-trans" title="Transporte del piano">${song.trans}</span>`}</div>`}
    <p class="sg-note">Toca una parte para marcarla en todas las pantallas.</p>
    <div class="sl-sheet" ref=${paper}><${SongSheet} song=${song} notation=${notation} steps=${live.steps} chords=${chords} mine now=${live.section} onSection=${(i) => send({ section: i === live.section ? null : i })} /></div>
  </div>
  <div class="sl-bar" role="group" aria-label="Mandos">
    <button type="button" aria-label="Canción anterior" disabled=${index === 0} onClick=${() => go(-1)}><${Icon} name="prev" /></button>
    <button type="button" class="sl-next" onClick=${() => part(1)} disabled=${last && !songs[index + 1]}>${last ? (songs[index + 1] ? "Canción siguiente" : "Fin") : at < 0 ? "Marcar la primera parte" : "Parte siguiente"}</button>
    <button type="button" aria-label="Canción siguiente" disabled=${!songs[index + 1]} onClick=${() => go(1)}><${Icon} name="next" /></button>
  </div>`;
}

export function LiveTab({ data, load, home }) {
  const [now, send] = useLead(load);
  const [choosing, setChoosing] = useState(false);
  const [code, setCode] = useState(false);
  const live = now?.live;
  useAwake(!!live?.mine);
  useEffect(() => { if (live && !data.share) load(); }, [!!live]);
  if (!now) return html`<div class="card empty">Mirando si se está cantando…</div>`;
  if (!live) return html`<${Begin} data=${data} send=${send} home=${home} />`;
  const ready = data.songs.filter((song) => !song.pending && song.sections.length);
  // As the phones have them: the book's, and after them those added to sing now.
  const songs = [...new Set([...data.book.songs, ...live.added])].map((id) => ready.find((song) => song.id === id)).filter(Boolean);
  const others = ready.filter((song) => !songs.includes(song) && !data.repeated[song.id]).sort((a, b) => a.title.localeCompare(b.title, "es"));
  const song = ready.find((one) => one.id === live.song);
  const pick = (id) => { setChoosing(false); if (id !== live.song) send({ song: id }); };
  const seek = data.ai && (async (words) => {
    try {
      const { found } = await songsApi("/live/seek", "POST", { words });
      await load();
      toast(`Añadida: ${found.title}`);
      return true;
    } catch (problem) {
      toast(problem.message);
      return false;
    }
  });
  const tv = now.tv; // null without a PC on the TV
  const stop = async () => {
    if (tv === "on") await send({ on: false }, "/live/tv");
    await send({ on: false });
    toast("Se acabó el directo. El QR sigue abierto.");
  };
  return html`<div class="sg-live">
    <div class="card sl-top">
      <i class="sl-dot"></i>
      <div><b>${live.mine ? "Diriges tú" : `Dirige ${live.by}`}</b><small>${followers(live)}</small></div>
      <div class="sl-acts">
        <button type="button" class="btn small" onClick=${() => setCode(true)}><${Icon} name="qr" />QR</button>
        ${tv !== null && live.mine && html`<button type="button" class=${`btn small${tv === "on" ? " on" : ""}`} aria-pressed=${String(tv === "on")} disabled=${tv === "opening"} onClick=${() => send({ on: tv !== "on" }, "/live/tv")}><${Icon} name="tv" />${tv === "opening" ? "Abriendo…" : "Tele"}</button>`}
        <a class="btn small" href="cancionero#tv" target="_blank" rel="noopener" aria-label="Abrir la pantalla grande aquí"><${Icon} name="expand" /></a>
        ${live.mine
          ? html`<button type="button" class="btn small quiet" onClick=${stop}><${Icon} name="stop" />Terminar</button>`
          : html`<button type="button" class="btn small" onClick=${() => send({ on: true })}>Dirigir yo</button>`}
      </div>
      ${tv && tv !== "on" && tv !== "opening" && html`<p class="sg-warn">${tv}</p>`}
    </div>
    ${!live.mine
      ? html`<div class="card sg-box"><h3>${song ? song.title : `${live.by} elige la próxima`}</h3>${song && html`<${SongSheet} song=${song} notation=${data.book.notation} now=${live.section} chords=${false} />`}</div>`
      : html`<div class=${`sl-main${song && !choosing ? " singing" : ""}`}>
          ${song && html`<div class="sl-stage"><${Singing} song=${song} songs=${songs} live=${live} notation=${data.book.notation} chords send=${send} back=${() => { setChoosing(true); scrollTo({ top: 0 }); }} /></div>`}
          <div class="sl-side"><${Songs} songs=${songs} others=${others} live=${live} pick=${pick} drop=${(id) => send({ drop: id })} seek=${seek} />
            ${live.sung.length > 0 && html`<button type="button" class="btn small quiet" onClick=${() => send({ fresh: true })}><${Icon} name="refresh" />Quitar las marcas de cantadas</button>`}
            ${song && html`<button type="button" class="btn small quiet" onClick=${() => send({ song: null })}><${Icon} name="pause" />Pausa: mostrar la portada</button>`}</div>
        </div>`}
    ${code && data.share && html`<${Sheet} title="Escanea para seguir las canciones" onClose=${() => setCode(false)}><div class="sl-code"><img class="sg-qr" src=${data.share.qr} alt="QR del cancionero" /></div></${Sheet}>`}
  </div>`;
}
