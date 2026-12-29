// «En directo»: whoever leads picks the song here, and it opens on every phone with the QR and on the TV. Its
// server's side is songs/live.py; the page the others see, songbook/book.js. With room for it, on an iPad or a
// computer, whoever leads has the whole screen for the song, the controls and what is asked for (songs-panel.js).

import { html, useCallback, useEffect, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Fit } from "../../songbook/fit.js";
import { listen, useAwake } from "../../songbook/follow.js";
import { keyOf, shiftKey, showChord } from "../../songbook/model.js";
import { SongSheet } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { Portal, Sheet } from "../sheet.js";
import { MIC_PROBLEMS, useListening } from "../songs-listen.js";
import { foresee, readiness } from "../songs-queue.js";
import { useRoll } from "../songs-roll.js";
import { toast } from "../store.js";
import { Rhythm } from "./song-rhythm.js";
import { Tone } from "./song-tone.js";
import { Sure } from "./songs-cards.js";
import { News, Panel, Peek } from "./songs-panel.js";
import { songsApi } from "./songs.js";

/** "3 móviles te siguen", or just "siguen" to who only looks. */
const followers = ({ people, mine }) => (people ? `${people} ${people === 1 ? "móvil" : "móviles"} ${mine ? "te " : ""}${people === 1 ? "sigue" : "siguen"}` : `Ningún móvil ${mine ? "te sigue" : "sigue"} ahora`);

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
    if (path === "/live" && !("on" in change)) setNow((old) => old?.live && { ...old, live: foresee(old.live, change) });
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
  if (!data.songs.some((song) => data.book.songs.includes(song.id) && !song.pending && song.sections.length)) return html`<p class="card empty">Elige antes las canciones en <a href=${`${home}/libro`}>Cancioneros</a>.</p>`;
  return html`<div class="card sg-box sg-share">
    <span class="sg-share-icon sl-icon"><${Icon} name="users" /></span>
    <h3>Canta en directo</h3>
    <p>Tú eliges la canción y se abre sola en el móvil de quien escanee el QR, y en la tele. Ellos ven la letra, los acordes solo tú. Pueden pedir canciones, también las que haya que buscar en internet, y tú decides cuáles van a la cola.</p>
    <button type="button" class="sg-primary" disabled=${busy} onClick=${begin}><${Icon} name="play" />Empezar</button>
    ${!data.share && html`<p class="sg-note">Se crea un QR que funciona 24 horas.</p>`}
  </div>`;
}

/** The keys, or a page turner's pedal: on through a song that does not fit, and from its end to the next one. */
function useTurn(song, live, send, scroller) {
  const keys = useRef(null);
  keys.current = (event) => {
    if (!song || event.target.closest?.("input, textarea, select, [role=dialog], .sg-grip") || event.metaKey || event.ctrlKey || event.altKey) return;
    const step = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, " ": 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1 }[event.key];
    if (!step || (event.key === " " && event.target.closest?.("button, a, [role=button]"))) return;
    event.preventDefault();
    const paper = scroller() || document.scrollingElement;
    const left = step > 0 ? paper.scrollHeight - paper.clientHeight - paper.scrollTop : paper.scrollTop;
    if (left > 4) paper.scrollBy({ top: step * paper.clientHeight * 0.7, behavior: "smooth" });
    else if (step > 0 && live.next && !event.repeat) send({ song: live.next });
  };
  useEffect(() => {
    const onKey = (event) => keys.current(event);
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);
}

/** The tone of what is sung and what is known of its chords. */
function Tools({ song, live, notation, home, send, leave, ear }) {
  const [said, look] = readiness(song, live.playing.includes(song.id));
  return html`<div class="se-tools"><${Tone} key=${song.id} song=${song} steps=${live.steps} notation=${notation} onShift=${(by) => send({ steps: (live.steps + by) % 12 })} />
    ${song.trans && html`<span class="se-trans" title="Transporte del piano">${song.trans}</span>`}
    ${said !== "Lista" && html`<span class=${`sg-tag${look ? " warn" : ""}`}>${said.replace("Lista, ", "").replace(/^./, (one) => one.toUpperCase())}</span>`}
    ${ear && html`<${Rhythm} key=${song.id} id=${song.id} ear=${ear} />`}
    <a class="btn small" href=${`${home}/${song.id}/directo`} onClick=${leave}><${Icon} name="pen" />Editar</a></div>`;
}

/** While it listens, the part being played stands out, and touching another says that it is that one. */
const Paper = ({ song, live, notation, ear }) => html`<${SongSheet} song=${song} notation=${notation} steps=${live.steps} mine now=${ear.section} currentLine=${ear.line} onSection=${ear.can && ear.state === "on" ? ear.stand : null} />`;

/** The song going down by itself, and how fast. */
function Roll({ roll }) {
  if (!roll.can) return null;
  return html`<button type="button" class="sl-roll" aria-pressed=${String(roll.on)} aria-label=${roll.on ? "Parar la letra" : "Que la letra baje sola"} onClick=${roll.toggle}><${Icon} name=${roll.on ? "pause" : "down"} /><span>${roll.on ? "Parar" : "Baja sola"}</span></button>
    ${roll.on && html`<div class="sl-pace" role="group" aria-label="Velocidad"><button type="button" aria-label="Más despacio" disabled=${!roll.slower} onClick=${roll.slower || null}>−</button><output>${String(roll.pace).replace(".", ",")}×</output><button type="button" aria-label="Más deprisa" disabled=${!roll.faster} onClick=${roll.faster || null}>+</button></div>`}`;
}

/** The song kept where it is being played, by ear. */
function Listen({ ear }) {
  if (!ear.can) return null;
  const on = ear.state !== "off";
  const said = ear.state === "opening" ? "Abriendo el micrófono…" : ear.lost ? "No sé por dónde vas. Toca la parte que suena." : ear.bpm ? `Pulso · ${ear.bpm} BPM` : ear.section === null ? "Escuchando. Empieza cuando quieras." : "";
  return html`<button type="button" class="sl-roll" aria-pressed=${String(on)} aria-label=${on ? "Dejar de escuchar" : "Que la letra me siga al tocar"} onClick=${ear.toggle}><${Icon} name=${on ? "pause" : "mic"} /><span>${on ? "Parar" : "Me sigue"}</span></button>
    ${on && said && html`<p class="sl-pace sl-heard" role="status">${said}</p>`}`;
}

/** The two ways for the song to move by itself, one at a time: at its pace, or by ear. */
function useMoving({ send, ...where }) {
  const roll = useRoll(where);
  const ear = useListening({ ...where, say: (section) => send({ section }) });
  useEffect(() => { if (ear.problem) toast(MIC_PROBLEMS[ear.problem]); }, [ear.problem]);
  return [roll, { ...ear, toggle: () => { if (roll.on) roll.toggle(); ear.toggle(); } }];
}

/** On a phone: the song in the page, with the controls at its foot. */
function Singing({ song, number, live, notation, home, send, back, leave, returned }) {
  useTurn(song, live, send, () => null);
  const paper = useRef(null);
  const [roll, ear] = useMoving({ song, send, frame: () => document.scrollingElement, sheet: () => paper.current, inset: [20, 100] });
  useEffect(() => {
    const top = returned(song.id);
    if (top === null) paper.current?.closest(".sl-now").scrollIntoView({ block: "start" });
    else scrollTo({ top });
  }, [song.id]);
  const waiting = live.wanted.length;
  return html`<div class="card se-paper sl-now">
    <div class="sl-title"><span><small>Sonando</small><h3>${number}. ${song.title}</h3></span><button type="button" class="btn small sl-other" onClick=${back}><${Icon} name="list" />Lista${waiting > 0 && html`<span class="sq-count">${waiting}</span>`}</button></div>
    <${Tools} song=${song} live=${live} notation=${notation} home=${home} send=${send} leave=${() => leave(scrollY)} />
    <div class="sl-sheet" ref=${paper}><${Paper} song=${song} live=${live} notation=${notation} ear=${ear} /></div>
  </div>
  <div class="sl-bar" role="group" aria-label="Mandos">
    <button type="button" aria-label="Canción anterior" disabled=${!live.trail.length} onClick=${() => send({ back: true })}><${Icon} name="prev" /></button>
    <${Rhythm} key=${song.id} id=${song.id} ear=${ear} compact />
    <${Listen} ear=${ear} />
    ${ear.state === "off" && html`<${Roll} roll=${roll} />`}
    <button type="button" class="sl-next" aria-label=${live.next ? "Canción siguiente" : "No quedan más"} disabled=${!live.next} onClick=${() => send({ song: live.next })}><span>${live.next ? "Canción siguiente" : "No quedan más"}</span><${Icon} name="next" /></button>
  </div>`;
}

const ROOM = "(min-width: 700px)"; // an iPad, also the small one held upright
const BESIDE = "(min-width: 1000px)"; // the list fits beside the song
const SIZES = [16, 18, 20, 22, 25, 28, 32, 37];

function useMedia(query) {
  const [on, setOn] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const look = () => setOn(media.matches);
    look();
    media.addEventListener("change", look);
    return () => media.removeEventListener("change", look);
  }, [query]);
  return on;
}

/** The size of the words on this device: null is as large as the whole song fits. */
function useSize() {
  const key = "atalaya.songs.size";
  const [size, setSize] = useState(() => {
    try {
      const kept = Number(localStorage.getItem(key));
      return SIZES.includes(kept) ? kept : null;
    } catch {
      return null;
    }
  });
  return [size, (next) => {
    setSize(next);
    try {
      localStorage.setItem(key, next ?? "");
    } catch {
      // a private window keeps nothing
    }
  }];
}

/** The song in all the room there is: whole, as large as it fits, or at the size chosen and moving down. */
function Stand({ song, live, notation, size, box, returned, ear }) {
  // In columns only when no more is to be seen: going down one to come up again for the next is not for who is playing.
  useLayoutEffect(() => {
    const paper = box.current?.firstElementChild;
    if (size === null || !paper) return undefined;
    const look = () => {
      paper.classList.add("whole");
      paper.classList.toggle("whole", paper.scrollHeight <= paper.clientHeight + 1);
    };
    look();
    const watch = new ResizeObserver(look);
    watch.observe(paper);
    return () => watch.disconnect();
  }, [size, song.id, song.rev, live.steps, notation]);
  useEffect(() => {
    const paper = box.current?.firstElementChild;
    const top = returned(song.id);
    if (top !== null) return paper?.scrollTo({ top });
    if (paper?.matches(".fit:not(.over)")) return; // it is all in sight
    paper?.scrollTo({ top: 0 });
  }, [song.id]);
  const paper = html`<${Paper} song=${song} live=${live} notation=${notation} ear=${ear} />`;
  return html`<div class="sv-stand" ref=${box}>${size === null
    ? html`<${Fit} key="fit" className="sv-paper fit" columns=${3} most=${0.045} least=${15} what=${`${song.id} ${song.rev} ${live.steps} ${notation}`}>${paper}<//>`
    : html`<div key="free" class="sv-paper free" style=${{ "--size": `${size}px` }}>${paper}</div>`}</div>`;
}

/** An iPad on the piano: nothing but the song, what it is led with, and the list. */
function Stage({ song, number, songs, others, live, tv, notation, home, send, pick, seek, share, onCode, onPeek, stop, open, setOpen, leave, returned }) {
  const box = useRef(null);
  const scroller = () => box.current?.firstElementChild;
  useTurn(song, live, send, scroller);
  const [roll, ear] = useMoving({ song, send, frame: scroller, sheet: () => box.current?.querySelector(".sb-sheet"), inset: [10, 14] });
  const beside = useMedia(BESIDE);
  const [size, setSize] = useSize();
  const [more, setMore] = useState(false);
  const list = !song || (open ?? beside);
  const over = song && list && !beside; // it covers the song
  useEffect(() => {
    document.documentElement.classList.add("singing");
    return () => document.documentElement.classList.remove("singing");
  }, []);
  useEffect(() => { if (!beside) setOpen(false); }, [song?.id, beside]);
  const next = songs.find((one) => one.id === live.next);
  const larger = SIZES.find((one) => one > (size ?? 21));
  const smaller = SIZES.findLast((one) => one < (size ?? 21));
  const waiting = live.wanted.length;
  return html`<div class=${`sv-stage${list ? " list" : ""}${song ? "" : " idle"}`}>
    <header class="sv-top">
      <a class="round" href=${home} aria-label="Salir sin terminar el directo" title="Salir. El directo sigue."><${Icon} name="back" /></a>
      <div class="sv-who"><i class="sl-dot"></i><span>${followers(live)}</span></div>
      ${song && html`<div class="sv-size" role="group" aria-label="Tamaño de la letra">
        <button type="button" aria-label="Letra más pequeña" disabled=${size !== null && !smaller} onClick=${() => setSize(smaller)}><small>A</small></button>
        <button type="button" aria-pressed=${String(size === null)} title="La canción entera, tan grande como quepa" onClick=${() => setSize(null)}>Entera</button>
        <button type="button" aria-label="Letra más grande" disabled=${size !== null && !larger} onClick=${() => setSize(larger)}><big>A</big></button>
      </div>`}
      <button type="button" class="btn" onClick=${onCode} disabled=${!share}><${Icon} name="qr" />QR</button>
      ${tv !== null && html`<button type="button" class=${`btn${tv === "on" ? " on" : ""}`} aria-pressed=${String(tv === "on")} disabled=${tv === "opening"} onClick=${() => send({ on: tv !== "on" }, "/live/tv")}><${Icon} name="tv" />${tv === "opening" ? "Abriendo…" : "Tele"}</button>`}
      <button type="button" class="round" aria-label="Más mandos" onClick=${() => setMore(true)}><${Icon} name="settings" /></button>
      ${song && html`<button type="button" class=${`btn sv-list${list ? " on" : ""}`} aria-expanded=${String(list)} onClick=${() => setOpen(!list)}><${Icon} name="list" />Lista${waiting > 0 && html`<span class="sq-count">${waiting}</span>`}</button>`}
    </header>
    ${tv && tv !== "on" && tv !== "opening" && html`<p class="sg-warn">${tv}</p>`}
    <main class="sv-song">
      ${song
        ? html`<div class="sv-title"><h2><b>${number}</b>${song.title}</h2><${Tools} ear=${ear} song=${song} live=${live} notation=${notation} home=${home} send=${send} leave=${() => leave(box.current?.firstElementChild?.scrollTop || 0)} /></div>
            <${Stand} song=${song} live=${live} notation=${notation} size=${size} box=${box} returned=${returned} ear=${ear} />`
        : html`<div class="sv-idle">
            ${share && html`<img class="sg-qr" src=${share.qr} alt="QR del cancionero" />`}
            <h2>${live.sung.length || live.trail.length ? "¿Cuál es la siguiente?" : "¿Con cuál empezamos?"}</h2>
            ${next && html`<button type="button" class="sg-primary" onClick=${() => pick(next.id)}><${Icon} name="play" />${next.title}</button>`}
          </div>`}
    </main>
    ${song && html`<div class="sv-bar" role="group" aria-label="Mandos">
      <button type="button" aria-label="Canción anterior" disabled=${!live.trail.length} onClick=${() => send({ back: true })}><${Icon} name="prev" /></button>
      <${Listen} ear=${ear} />
      ${ear.state === "off" && html`<${Roll} roll=${roll} />`}
      <button type="button" class="sv-after" disabled=${!next} onClick=${() => send({ song: next.id })}><span><small>${next ? "Siguiente" : "No quedan más"}</small>${next && html`<b>${next.title}</b>`}</span><${Icon} name="next" /></button>
    </div>`}
    ${over && html`<div class="sv-shade" onClick=${() => setOpen(false)}></div>`}
    ${list && html`<div class="sv-side"><${Panel} songs=${songs} others=${others} live=${live} send=${send} pick=${pick} seek=${seek} onPeek=${onPeek} /></div>`}
    ${more && html`<${Sheet} title="El directo" label="Más mandos del directo" onClose=${() => setMore(false)}><div class="sv-more">
      ${song && html`<button type="button" class="btn" onClick=${() => { setMore(false); send({ song: null }); }}><${Icon} name="pause" />Pausa: mostrar la portada</button>`}
      <button type="button" class="btn" disabled=${!live.sung.length && !live.no.length} onClick=${() => { setMore(false); send({ fresh: true }); }}><${Icon} name="refresh" />Quitar las marcas de «Cantada» y «Hoy no»</button>
      <a class="btn" href="cancionero#tv" target="_blank" rel="noopener"><${Icon} name="expand" />Abrir la pantalla grande aquí</a>
      <${Sure} class="btn" icon="stop" ask="¿Terminarlo para todos?" run=${stop}>Terminar el directo<//>
    </div><//>`}
  </div>`;
}

/** Over the editor, opened while singing: what a change does, and what is left to say of a song not decided yet. */
function Editing({ song, live, notation, home, send }) {
  const now = live.song === song.id;
  const waits = !now && !live.queue.includes(song.id);
  const steps = now ? live.steps % 12 : 0;
  const decide = (change) => { send(change); location.hash = `${home}/directo`; };
  const written = keyOf(song);
  return html`<div class="card sl-editing-bar">
    <i class="sl-dot"></i>
    <div><b>${now ? "Es la que suena" : waits ? "Revísala antes de decidir" : `En la cola, ${live.queue.indexOf(song.id) + 1}`}</b>
      <small>${now ? "Lo que cambies llega solo a los móviles y a la tele." : "Los acordes solo los ves tú."}${steps && written ? ` Suena en ${showChord(shiftKey(written, steps), notation)}; aquí está escrita en ${showChord(written, notation)}.` : ""}</small></div>
    ${waits && html`<button type="button" class="btn" onClick=${() => decide({ no: song.id })}><${Icon} name="x" />Hoy no</button>
      <button type="button" class="sg-primary" onClick=${() => decide({ yes: song.id })}><${Icon} name="check" />A la cola</button>`}
    ${!waits && html`<a class="sg-primary" href=${`${home}/directo`}><${Icon} name="back" />Volver al directo</a>`}
  </div>`;
}

/** `editor` is the one of a song put right without leaving (`edited`): it takes the place of the rest, which waits. */
export function LiveTab({ data, load, home, edited, editor }) {
  const [now, send] = useLead(load);
  const [choosing, setChoosing] = useState(false);
  const [code, setCode] = useState(false);
  const [peek, setPeek] = useState(null);
  const [open, setOpen] = useState(null); // the list beside the song, once somebody has shown it or put it away
  const left = useRef(null); // where the song was when it was opened in the editor: { song, top }
  const room = useMedia(ROOM);
  const live = now?.live;
  useAwake(!!live?.mine);
  useEffect(() => { if (editor) { setPeek(null); scrollTo({ top: 0 }); } }, [edited?.id]);
  useEffect(() => { if (live && !data.share) load(); }, [!!live]);
  if (!now && editor) return html`<div class="sl-editing">${editor}</div>`;
  if (!now) return html`<div class="card empty">Mirando si se está cantando…</div>`;
  if (!live && editor) return html`<div class="sl-editing">${editor}</div>`;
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
  const looked = peek && ready.find((one) => one.id === peek);
  const shown = { song, number: songs.indexOf(song) + 1, songs, others, live, notation: data.book.notation, home, send, pick, seek,
    leave: (top) => { left.current = { song: live.song, top }; },
    returned: (id) => {
      const top = left.current?.song === id ? left.current.top : null;
      left.current = null;
      return top;
    } };
  const extras = html`
    ${live.mine && html`<${News} home=${home} songs=${ready} live=${live} send=${send} onPeek=${(one) => setPeek(one.id)} />`}
    ${looked && live.mine && html`<${Peek} song=${looked} live=${live} notation=${data.book.notation} home=${home} send=${send} onClose=${() => setPeek(null)} />`}
    ${code && data.share && html`<${Sheet} title="Escanea para seguir las canciones" onClose=${() => setCode(false)}><div class="sl-code"><img class="sg-qr" src=${data.share.qr} alt="QR del cancionero" /></div><//>`}`;
  if (editor) return html`<div class="sl-editing">${live.mine && html`<${Editing} song=${edited} live=${live} notation=${data.book.notation} home=${home} send=${send} />`}${editor}<${Portal}>${extras}<//></div>`;
  if (live.mine && room) return html`<${Portal}><${Stage} ...${shown} tv=${tv} share=${data.share} onCode=${() => setCode(true)} onPeek=${(one) => setPeek(one.id)} stop=${stop} open=${open} setOpen=${setOpen} />${extras}<//>`;
  return html`<div class="sg-live">
    <div class="card sl-top">
      <i class="sl-dot"></i>
      <div><b>${live.mine ? "Diriges tú" : `Dirige ${live.by}`}</b><small>${followers(live)}</small></div>
      <div class="sl-acts">
        <button type="button" class="btn small" onClick=${() => setCode(true)}><${Icon} name="qr" />QR</button>
        ${tv !== null && live.mine && html`<button type="button" class=${`btn small${tv === "on" ? " on" : ""}`} aria-pressed=${String(tv === "on")} disabled=${tv === "opening"} onClick=${() => send({ on: tv !== "on" }, "/live/tv")}><${Icon} name="tv" />${tv === "opening" ? "Abriendo…" : "Tele"}</button>`}
        <a class="btn small" href="cancionero#tv" target="_blank" rel="noopener" aria-label="Abrir la pantalla grande aquí"><${Icon} name="expand" /></a>
        ${live.mine
          ? html`<${Sure} class="btn small quiet" icon="stop" ask="¿Seguro?" run=${stop}>Terminar<//>`
          : html`<${Sure} class="btn small" icon="users" ask=${`Ahora dirige ${live.by}. ¿Seguir tú?`} run=${() => send({ on: true })}>Dirigir yo<//>`}
      </div>
      ${tv && tv !== "on" && tv !== "opening" && html`<p class="sg-warn">${tv}</p>`}
    </div>
    ${!live.mine
      ? html`<div class="card sg-box"><h3>${song ? song.title : `${live.by} elige la próxima`}</h3>${song && html`<${SongSheet} song=${song} notation=${data.book.notation} now=${live.section} chords=${false} />`}</div>`
      : html`<div class=${`sl-main${song && !choosing ? " singing" : ""}`}>
          ${song && html`<div class="sl-stage"><${Singing} ...${shown} back=${() => { setChoosing(true); scrollTo({ top: 0 }); }} /></div>`}
          <div class="sl-side">${song && html`<button type="button" class="btn" onClick=${() => setChoosing(false)}><${Icon} name="note" />Volver a «${song.title}»</button>`}
            <div class="card sg-box"><${Panel} ...${shown} onPeek=${(one) => setPeek(one.id)} /></div>
            ${live.sung.length + live.no.length > 0 && html`<button type="button" class="btn small quiet" onClick=${() => send({ fresh: true })}><${Icon} name="refresh" />Quitar las marcas de «Cantada» y «Hoy no»</button>`}
            ${song && html`<button type="button" class="btn small quiet" onClick=${() => send({ song: null })}><${Icon} name="pause" />Pausa: mostrar la portada</button>`}</div>
        </div>`}
    <${Portal}>${extras}<//>
  </div>`;
}
