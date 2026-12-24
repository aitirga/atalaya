// The page a songbook's QR opens (songs/): the songs of the book to follow on any phone, for a day. It hands in
// the token of its link, which stays after the # where no server log sees it, and is given the songs and nothing
// else. The link stays in the address, so the page can be opened again or passed on while it lasts.

import { html, render, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { SongSheet } from "./sheet.js";

const AGAIN_MS = 60_000; // the songs may be put right while people sing
const SIZES = [15, 17, 19, 22, 26, 31];

const read = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(`cancionero.${key}`)) ?? fallback;
  } catch {
    return fallback;
  }
};
const keep = (key, value) => {
  try {
    localStorage.setItem(`cancionero.${key}`, JSON.stringify(value));
  } catch {
    // a private window keeps nothing
  }
};

const plain = (text) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function useBook() {
  const [state, setState] = useState({ book: null, problem: "" });
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const token = location.hash.slice(1);
      try {
        const response = await fetch("/api/songbook", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token }),
          cache: "no-store",
        });
        if (!alive) return;
        if (response.status === 410) return setState({ book: null, problem: "closed" });
        if (!response.ok) throw new Error();
        const book = await response.json();
        if (alive) setState((now) => (JSON.stringify(now.book) === JSON.stringify(book) ? now : { book, problem: "" }));
      } catch {
        // Songs already here stay: a weak signal must not stop the singing.
        if (alive) setState((now) => (now.book ? now : { book: null, problem: "offline" }));
      }
    };
    load();
    const timer = setInterval(() => document.hidden || load(), AGAIN_MS);
    const back = () => document.hidden || load();
    document.addEventListener("visibilitychange", back);
    addEventListener("hashchange", load);
    addEventListener("online", load);
    return () => {
      alive = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", back);
      removeEventListener("hashchange", load);
      removeEventListener("online", load);
    };
  }, []);
  return state;
}

/** The screen stays on while a song is open, where the browser allows it. */
function useAwake(on) {
  useEffect(() => {
    if (!on || !navigator.wakeLock) return;
    let lock = null;
    let alive = true;
    const ask = () => document.hidden || navigator.wakeLock.request("screen").then((got) => (alive ? (lock = got) : got.release()), () => {});
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => {
      alive = false;
      document.removeEventListener("visibilitychange", ask);
      lock?.release().catch(() => {});
    };
  }, [on]);
}

const Arrow = ({ d }) => html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d=${d} /></svg>`;
const LEFT = "M15 5l-7 7 7 7";
const RIGHT = "M9 5l7 7-7 7";

function Song({ book, index, open, chords, setChords, size, setSize }) {
  const song = book.songs[index];
  const touch = useRef(null);
  useAwake(true);
  useEffect(() => scrollTo(0, 0), [index]);
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "ArrowLeft" && index > 0) open(index - 1);
      if (event.key === "ArrowRight" && index < book.songs.length - 1) open(index + 1);
      if (event.key === "Escape") open(null);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [index]);
  const start = (event) => { touch.current = event.touches.length === 1 && !(window.visualViewport?.scale > 1.05) ? event.touches[0] : null; }; // enlarged, a finger only looks around
  const end = (event) => {
    if (!touch.current) return;
    const dx = event.changedTouches[0].clientX - touch.current.clientX;
    const dy = event.changedTouches[0].clientY - touch.current.clientY;
    touch.current = null;
    if (Math.abs(dx) < 80 || Math.abs(dy) > Math.abs(dx) * 0.5) return;
    const next = index + (dx < 0 ? 1 : -1);
    if (book.songs[next]) open(next);
  };
  const notes = [song.author, book.chords && chords && song.capo ? `Cejilla en el traste ${song.capo}` : ""].filter(Boolean).join(" · ");
  return html`<article onTouchStart=${start} onTouchEnd=${end}>
    <header class="bk-bar">
      <button type="button" class="bk-back" onClick=${() => open(null)}><${Arrow} d=${LEFT} />Canciones</button>
      <span class="bk-tools">
        ${book.chords && html`<button type="button" aria-pressed=${String(chords)} onClick=${() => setChords(!chords)}>Acordes</button>`}
        <button type="button" aria-label="Letra más pequeña" disabled=${size === 0} onClick=${() => setSize(size - 1)}><small>A</small></button>
        <button type="button" aria-label="Letra más grande" disabled=${size === SIZES.length - 1} onClick=${() => setSize(size + 1)}><big>A</big></button>
      </span>
    </header>
    <h1><b>${index + 1}</b>${song.title}</h1>
    ${notes && html`<p class="bk-author">${notes}</p>`}
    <div style=${`--size:${SIZES[size]}px`} class="bk-song"><${SongSheet} song=${song} notation=${book.notation} chords=${book.chords && chords} /></div>
    <nav class="bk-next">
      ${book.songs[index - 1] ? html`<button type="button" onClick=${() => open(index - 1)}><${Arrow} d=${LEFT} /><span>${book.songs[index - 1].title}</span></button>` : html`<span></span>`}
      ${book.songs[index + 1] ? html`<button type="button" onClick=${() => open(index + 1)}><span>${book.songs[index + 1].title}</span><${Arrow} d=${RIGHT} /></button>` : html`<span></span>`}
    </nav>
  </article>`;
}

function Cover({ book, open }) {
  const [search, setSearch] = useState("");
  const words = plain(search.trim());
  const until = new Date(book.end * 1000).toLocaleString("es", { weekday: "long", hour: "2-digit", minute: "2-digit" });
  const scene = SCENES.includes(book.art);
  return html`<header class=${`bk-cover${scene ? " drawn" : ""}`}>
      ${(scene || book.art === "koroa") && html`<img class="bk-art" src=${`/static/songbook/covers/${book.art}-screen.webp`} alt="" width="900" height="1275" />`}
      ${book.art === "arbola" && html`<svg class="bk-tree" viewBox="0 0 100 112" aria-hidden="true">
        <path d="M46 96h8v14h-8z" fill="#785232" />
        <path d="M50 46 86 98H14z M50 25 78 71H22z M50 8l19 37H31z" fill="#1f6b4a" />
        <path d="M50 1l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L50 14.8l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z" fill="#c9972b" />
        <g fill="#c9972b"><circle cx="45" cy="34" r="2.3" /><circle cx="63" cy="63" r="2.3" /><circle cx="31" cy="87" r="2.3" /><circle cx="70" cy="88" r="2.3" /></g>
        <g fill="#d9574a"><circle cx="56" cy="41" r="2.3" /><circle cx="38" cy="60" r="2.3" /><circle cx="50" cy="78" r="2.3" /></g>
      </svg>`}
      <h1>${book.title}</h1>
      ${book.subtitle && html`<p>${book.subtitle}</p>`}
    </header>
    ${book.songs.length > 9 && html`<input type="search" class="bk-search" placeholder="Buscar canción" aria-label="Buscar canción" value=${search} onInput=${(event) => setSearch(event.target.value)} />`}
    <ol class="bk-list">
      ${book.songs.map((song, i) => (!words || plain(`${i + 1} ${song.title}`).includes(words)) && html`<li key=${song.id}><button type="button" onClick=${() => open(i)}><b>${i + 1}</b><span>${song.title}${song.author && html`<small>${song.author}</small>`}</span></button></li>`)}
    </ol>
    <p class="bk-until">Disponible hasta el ${until}</p>`;
}

// The covers whose drawing has figures at its foot, under the sky kept for a title; the wreath is shown whole.
const SCENES = ["olentzero", "bikotea", "baserria", "kantuz"];

const PROBLEMS = {
  closed: ["Este cancionero ya no está abierto", "El enlace dura un día. Pide un QR nuevo a quien te lo pasó."],
  offline: ["No hay conexión", "Comprueba la red y vuelve a intentarlo."],
};

function Book() {
  const { book, problem } = useBook();
  const [ident, setIdent] = useState(() => history.state?.song ?? null); // the song open: its place may change meanwhile
  const [chords, setChords] = useState(() => read("chords", true));
  const [size, setSize] = useState(() => Math.min(SIZES.length - 1, Math.max(0, read("size", 2))));
  useEffect(() => { document.title = book?.title || "Cancionero"; }, [book?.title]);
  useEffect(() => {
    const back = (event) => setIdent(event.state?.song ?? null);
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);
  // A song is a step forward from the list, and going to the next one is not another.
  const open = (next) => {
    if (next === null) return history.state?.fromList ? history.back() : (history.replaceState(null, ""), setIdent(null));
    const { id } = book.songs[next];
    if (ident === null) history.pushState({ song: id, fromList: true }, "");
    else history.replaceState({ ...history.state, song: id }, "");
    setIdent(id);
  };
  if (!book) {
    if (!problem) return html`<p class="bk-wait">Abriendo el cancionero…</p>`;
    const [title, text] = PROBLEMS[problem];
    return html`<div class="bk-wait"><h1>${title}</h1><p>${text}</p>${problem === "offline" && html`<button type="button" onClick=${() => location.reload()}>Reintentar</button>`}</div>`;
  }
  const index = book.songs.findIndex((song) => song.id === ident);
  if (index < 0) return html`<${Cover} book=${book} open=${open} />`;
  return html`<${Song} book=${book} index=${index} open=${open} chords=${chords} size=${size}
    setChords=${(on) => { keep("chords", on); setChords(on); }} setSize=${(next) => { keep("size", next); setSize(next); }} />`;
}

render(html`<${Book} />`, document.getElementById("book"));
