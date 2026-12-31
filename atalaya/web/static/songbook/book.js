// The page a songbook's QR opens (songs/): the songs of the book to follow on any phone, for a day. It hands in
// the token of its link, which stays after the # where no server log sees it, and is given the songs and nothing
// else. The link stays in the address, so the page can be opened again or passed on while it lasts. While
// somebody leads, the page goes where they go until its reader turns to another song. With #tv it is the big
// screen of the house (tv.js). All it says is in Basque, as the book.

import { html, render, useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";
import { SongCover } from "./cover.js";
import { Found, find } from "./find.js";
import { call, useAwake, useBook, useFresh } from "./follow.js";
import { firstWords, keyOf, shiftKey, showChord } from "./model.js";
import { SongSheet } from "./sheet.js";
import { wishOf, wishSaid } from "./wish.js";

const SIZES = [15, 17, 19, 22, 26, 31];
const SPEEDS = [14, 24, 38]; // px a second at the middle size
const PLACES = { book: "/api/songbook", news: "/api/songbook/live" };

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
/** What is remembered on this device. */
const useKept = (key, fallback) => {
  const [value, setValue] = useState(() => read(key, fallback));
  /** `next` may be a function of what there is then: an answer that took long must not undo what was tapped meanwhile. */
  return [value, (next) => setValue((now) => {
    const made = typeof next === "function" ? next(now) : next;
    keep(key, made);
    return made;
  })];
};

// This phone among the others, so that its heart counts once: a number of its own, made up here.
const DEVICE = (() => {
  const kept = read("device", "");
  if (/^[0-9a-f]{16}$/.test(kept)) return kept;
  const made = [...crypto.getRandomValues(new Uint8Array(8))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  keep("device", made);
  return made;
})();

const DAYS = ["igandea", "astelehena", "asteartea", "asteazkena", "osteguna", "ostirala", "larunbata"];
const token = () => location.hash.slice(1);

const Arrow = ({ d }) => html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d=${d} /></svg>`;
const LEFT = "M15 5l-7 7 7 7";
const RIGHT = "M9 5l7 7-7 7";
const DOWN = "M12 5v13M6 13l6 6 6-6";
const UP = "M6 15l6-6 6 6";
const UPWARD = "M12 19V6M6 11l6-6 6 6";
const CHEVRON = "M6 9l6 6 6-6";
const PLUS = "M12 5v14M5 12h14";
const CROSS = "M6 6l12 12M18 6L6 18";
const LENS = "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l4.5 4.5";
const PAUSE = "M8 5v14M16 5v14";
const HEART = "M12 20.3S4 15.6 4 9.9A4.4 4.4 0 0 1 12 7.4a4.4 4.4 0 0 1 8 2.5c0 5.7-8 10.4-8 10.4z";

/** The page goes down on its own while it is sung, at a speed that goes with the size of the words. */
function useRoll(on, pace, stop) {
  useEffect(() => {
    if (!on) return;
    let frame = 0;
    let last = performance.now();
    let owed = 0;
    const step = (now) => {
      owed += (Math.min(now - last, 200) / 1000) * pace; // after a pause of the browser's, no jump
      last = now;
      if (owed >= 1) {
        scrollBy({ top: Math.floor(owed), behavior: "instant" });
        owed %= 1;
      }
      if (scrollY + innerHeight >= document.documentElement.scrollHeight - 2) return stop();
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [on, pace]);
}

const STILL_MS = 6000; // after a finger moves the page, before it moves by itself again

/**
 * The part being sung is kept in sight, near the top and with what comes next under it. A page somebody has just moved
 * is left where they put it until the next part. Says where the part is when it is out of sight: -1 above, 1 below, 0
 * in sight; and how to go to it.
 */
function useKeepUp(section, on, size) {
  const [away, setAway] = useState(0);
  const moved = useRef(0);
  const place = () => {
    const part = document.querySelector(`.bk-song [data-section="${section}"]`)?.getBoundingClientRect();
    if (!part) return null;
    const top = (document.querySelector(".bk-bar")?.getBoundingClientRect().bottom || 0) + 10;
    const bottom = innerHeight - 92; // the dock
    return { part, top, bottom };
  };
  const look = () => {
    const at = on && section !== null ? place() : null;
    setAway(!at ? 0 : at.part.bottom < at.top + 24 ? -1 : at.part.top > at.bottom - 24 ? 1 : 0);
  };
  const go = () => {
    const at = place();
    if (!at) return;
    const whole = at.part.top >= at.top && at.part.bottom <= at.bottom;
    if (whole && at.part.top < at.top + (at.bottom - at.top) * 0.45) return; // it is well where it is
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    scrollTo({ top: Math.max(0, scrollY + at.part.top - at.top - Math.min(56, innerHeight * 0.07)), behavior: calm ? "instant" : "smooth" });
  };
  const follow = useRef(null);
  follow.current = { look, go };
  useEffect(() => {
    if (!on) return;
    const hold = () => { moved.current = performance.now(); };
    let frame = 0;
    const seen = () => { frame ||= requestAnimationFrame(() => { frame = 0; follow.current.look(); }); };
    addEventListener("touchmove", hold, { passive: true });
    addEventListener("wheel", hold, { passive: true });
    addEventListener("scroll", seen, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      removeEventListener("touchmove", hold);
      removeEventListener("wheel", hold);
      removeEventListener("scroll", seen);
    };
  }, [on]);
  useLayoutEffect(() => {
    if (on && section !== null && (!moved.current || performance.now() - moved.current > STILL_MS)) go();
    look();
  }, [section, on, size]);
  return [away, () => { moved.current = 0; go(); }];
}

function Panel({ book, live, prefs, tone, steps, setSteps, close }) {
  const { chords, setChords, size, setSize, notation, setNotation, speed, setSpeed, moves, setMoves } = prefs;
  const Choice = ({ label, value, onPick, options }) => html`<div class="bk-choice" role="group" aria-label=${label}><span>${label}</span><div>
    ${options.map(([one, name]) => html`<button type="button" key=${String(one)} aria-pressed=${String(one === value)} onClick=${() => onPick(one)}>${name}</button>`)}</div></div>`;
  return html`<div class="bk-shade" onClick=${close}></div>
    <section class="bk-panel" role="dialog" aria-label="Nola ikusten den">
      <div class="bk-choice"><span>Letra</span><div>
        <button type="button" aria-label="Letra txikiagoa" disabled=${size === 0} onClick=${() => setSize(size - 1)}><small>A</small></button>
        <button type="button" aria-label="Letra handiagoa" disabled=${size === SIZES.length - 1} onClick=${() => setSize(size + 1)}><big>A</big></button>
      </div></div>
      ${live && html`<${Choice} label="Berez jarraitu" value=${moves} onPick=${setMoves} options=${[[true, "Bai"], [false, "Ez"]]} />`}
      <${Choice} label="Abiadura" value=${speed} onPick=${setSpeed} options=${[[0, "Motela"], [1, "Ertaina"], [2, "Azkarra"]]} />
      ${book.chords && html`<${Choice} label="Akordeak" value=${chords} onPick=${setChords} options=${[[true, "Bai"], [false, "Ez"]]} />`}
      ${book.chords && chords && html`<${Choice} label="Izenak" value=${notation} onPick=${setNotation} options=${[["english", "C D E"], ["latin", "Do Re Mi"]]} />
        <div class="bk-choice"><span>Tonua</span><div>
          <button type="button" aria-label="Tonu erdi bat gutxiago" onClick=${() => setSteps(steps - 1)}>−</button>
          <output>${tone || "Jatorrizkoa"}${steps ? ` (${steps > 0 ? "+" : "−"}${Math.abs(steps)})` : ""}</output>
          <button type="button" aria-label="Tonu erdi bat gehiago" onClick=${() => setSteps(steps + 1)}>+</button>
        </div></div>`}
    </section>`;
}

function Song({ book, live, following, index, open, ask, prefs }) {
  const song = book.songs[index];
  const touch = useRef(null);
  const [panel, setPanel] = useState(false);
  const [own, setOwn] = useState(0); // half tones of this reader's, over the ones of who leads
  const [rolling, setRolling] = useState(false);
  const [long, setLong] = useState(false);
  const { chords, size, notation, speed } = prefs;
  const sung = live?.song === song.id;
  const section = sung ? live.section : null;
  const steps = (sung ? live.steps : 0) + own;
  const tuned = book.chords && chords;
  const led = sung && following;
  const [away, back] = useKeepUp(section, led && prefs.moves && !rolling, size);
  const next = led ? book.songs.find((one) => one.id === live.next && one.id !== song.id) : null;
  useAwake();
  useRoll(rolling, SPEEDS[speed] * (SIZES[size] / 19), () => setRolling(false));
  useEffect(() => { scrollTo(0, 0); setOwn(0); setRolling(false); }, [song.id]);
  useEffect(() => {
    const look = () => setLong(document.documentElement.scrollHeight > innerHeight + 60);
    look();
    const watch = new ResizeObserver(look);
    watch.observe(document.body);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "ArrowLeft" && index > 0) open(index - 1);
      if (event.key === "ArrowRight" && index < book.songs.length - 1) open(index + 1);
      if (event.key === "Escape") panel ? setPanel(false) : open(null);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [index, panel, open]);
  const start = (event) => { touch.current = event.touches.length === 1 && !event.target.closest(".bk-panel") && !(window.visualViewport?.scale > 1.05) ? event.touches[0] : null; }; // enlarged, a finger only looks around
  const end = (event) => {
    if (!touch.current) return;
    const dx = event.changedTouches[0].clientX - touch.current.clientX;
    const dy = event.changedTouches[0].clientY - touch.current.clientY;
    touch.current = null;
    if (Math.abs(dx) < 80 || Math.abs(dy) > Math.abs(dx) * 0.5) return;
    const next = index + (dx < 0 ? 1 : -1);
    if (book.songs[next]) open(next);
  };
  const tone = steps % 12 ? `${steps > 0 ? "+" : "−"}${Math.abs(steps)} semitonu` : "";
  const notes = [song.author, tuned && tone].filter(Boolean).join(" · ");
  return html`<article onTouchStart=${start} onTouchEnd=${end}>
    <header class="bk-bar">
      <button type="button" class="bk-back" onClick=${() => open(null)}><${Arrow} d=${LEFT} />Kantuak</button>
      <span class="bk-tools">
        ${live && html`<button type="button" class="bk-ask" onClick=${ask}><${Arrow} d=${PLUS} />Eskatu</button>`}
        ${book.chords && html`<button type="button" aria-pressed=${String(chords)} onClick=${() => prefs.setChords(!chords)}>Akordeak</button>`}
        <button type="button" aria-label="Letra, tonua eta gehiago" aria-expanded=${String(panel)} onClick=${() => setPanel(!panel)}><small>A</small><big>A</big></button>
      </span>
    </header>
    ${panel && html`<${Panel} book=${book} live=${live} prefs=${prefs} tone=${showChord(shiftKey(keyOf(song), steps) || "", notation)} steps=${own} setSteps=${setOwn} close=${() => setPanel(false)} />`}
    <div class="bk-head"><div><h1><b>${index + 1}</b>${song.title}</h1>
      ${notes && html`<p class="bk-author">${notes}</p>`}</div>
      ${song.art && html`<${SongCover} id=${song.id} art=${song.art} />`}</div>
    <div style=${`--size:${SIZES[size]}px`} class="bk-song"><${SongSheet} song=${song} notation=${notation} steps=${steps} chords=${tuned} whole=${tuned || sung} now=${section} /></div>
    ${!led && html`<nav class="bk-next">
      ${book.songs[index - 1] ? html`<button type="button" onClick=${() => open(index - 1)}><${Arrow} d=${LEFT} /><span>${book.songs[index - 1].title}</span></button>` : html`<span></span>`}
      ${book.songs[index + 1] ? html`<button type="button" onClick=${() => open(index + 1)}><span>${book.songs[index + 1].title}</span><${Arrow} d=${RIGHT} /></button>` : html`<span></span>`}
    </nav>`}
    ${led && html`<div class=${`bk-lead on${away ? " away" : ""}`} role="status">
      ${away ? html`<button type="button" onClick=${back}><${Arrow} d=${away < 0 ? UPWARD : DOWN} />Hemen goaz</button>`
        : html`<i></i><span>${next ? html`Hurrengoa: <b>${next.title}</b>` : `Zuzenean: ${live.by}`}</span>`}</div>`}
    ${(long || rolling) && !(led && section !== null && prefs.moves) && html`<button type="button" class=${`bk-roll${rolling ? " on" : ""}`} aria-pressed=${String(rolling)} aria-label=${rolling ? "Gelditu" : "Korritu berez"} onClick=${() => setRolling(!rolling)}><${Arrow} d=${rolling ? PAUSE : DOWN} /></button>`}
  </article>`;
}

/** What this phone has asked for, and what became of each: who asks for a song wants to know it was heard. */
function Wishes({ book, live, hearts, love }) {
  const known = [...book.songs, ...(book.more || [])];
  const mine = hearts.map((id) => known.find((song) => song.id === id)).filter(Boolean).map((song) => ({ song, wish: wishOf(live, song.id) }));
  if (!mine.length) return null;
  return html`<section class="bk-wishes"><h2>Zure eskaerak</h2><ul>${mine.map(({ song, wish }) => html`<li key=${song.id} class=${wish.is}>
    <span>${song.title}</span><small role="status">${wishSaid(wish)}</small>
    ${wish.is !== "now" && html`<button type="button" aria-label=${`${song.title}: eskaera kendu`} onClick=${() => love(song.id, false)}><${Arrow} d=${CROSS} /></button>`}</li>`)}</ul></section>`;
}

/** What is sung next, while whoever leads gets ready: the song with its picture, and the ones after it. */
function Coming({ songs: [first, ...rest], numbers, live, open }) {
  if (!first) return null;
  const at = numbers.indexOf(first);
  return html`<section class="bk-coming">
    <button type="button" disabled=${at < 0} onClick=${() => open(at)}><${SongCover} id=${first.id} art=${first.art} /><span><small>${live.queue.includes(first.id) ? "Hurrengoa" : "Hurrengoa, agian"}</small><b>${first.title}</b>${first.author && html`<em>${first.author}</em>`}</span></button>
    ${live.queue.length > 1 && rest.length > 0 && html`<p>Gero: ${rest.map((song) => song.title).join(" · ")}</p>`}</section>`;
}

function Cover({ book, live, open, hearts, love, add, seek, asking, writing }) {
  const field = useRef(null);
  useEffect(() => { // they came to ask for one
    if (!asking) return;
    field.current?.scrollIntoView({ block: "start" });
    field.current?.focus({ preventScroll: true });
  }, [asking]);
  const [search, setSearch] = useState("");
  const [all, setAll] = useState(false);
  const [adding, setAdding] = useState(null);
  const [note, setNote] = useState("");
  const [seeking, setSeeking] = useState("");
  useEffect(() => {
    if (!note) return;
    const timer = setTimeout(() => setNote(""), 4000);
    return () => clearTimeout(timer);
  }, [note]);
  const words = search.trim();
  writing.current = !!words || !!seeking;
  useEffect(() => () => { writing.current = false; }, []);
  // What is found goes right under what they write: the keyboard leaves room for little else.
  useLayoutEffect(() => { document.activeElement === field.current && field.current?.scrollIntoView({ block: "start" }); }, [!words]);
  const more = book.more || [];
  const shown = find(book.songs, words, true);
  const others = words ? find(more, words) : all ? more.map((song) => ({ song })) : [];
  const canSeek = book.seek && live && words.length > 2;
  const bring = async (song) => {
    setAdding(song.id);
    setNote((await add(song.id)) || `Eskatuta: ${song.title}`);
    setAdding(null);
  };
  const outside = async () => {
    if (seeking) return;
    field.current?.blur(); // the keyboard would cover how it goes
    setSeeking(words);
    const [title, problem] = await seek(words);
    setSeeking("");
    setNote(problem || `Eskatuta: ${title}`);
    if (title) setSearch("");
  };
  const end = new Date(book.end * 1000);
  const until = `${DAYS[end.getDay()]}, ${end.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })}`;
  const scene = SCENES.includes(book.art);
  const known = [...book.songs, ...more];
  const coming = live ? [...new Set([live.next, ...live.queue])].map((id) => known.find((song) => song.id === id)).filter((song) => song && song.id !== live.song).slice(0, 4) : [];
  return html`${live ? html`<header class="bk-mast">
      ${scene && html`<img src=${`/static/songbook/covers/${book.art}-small.webp`} alt="" />`}
      <div><h1>${book.title}</h1>${book.subtitle && html`<p>${book.subtitle}</p>`}</div></header>
    ${!words && html`<${Coming} songs=${coming} numbers=${book.songs} live=${live} open=${open} />`}` : html`<header class=${`bk-cover${scene ? " drawn" : ""}`}>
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
    </header>`}
    ${live && !words && html`<${Wishes} book=${book} live=${live} hearts=${hearts} love=${love} />
      <h2 class="bk-what">Zer abestu nahi duzu?</h2>
      <p class="bk-hint">Markatu bihotz batekin edo bilatu beste edozein kantu. Gidariak ikusiko du.</p>`}
    ${(book.seek || book.songs.length + more.length > 9) && html`<label class="bk-search"><${Arrow} d=${LENS} /><input ref=${field} type="search" enterkeyhint="search" placeholder=${live && book.seek ? "Izenburua, abeslaria edo letra" : "Izenburua edo letra"} aria-label="Bilatu kantua" value=${search} onInput=${(event) => setSearch(event.target.value)}
      onKeyDown=${(event) => { if (event.key !== "Enter" || event.isComposing) return; if (canSeek && !shown.length && !others.length) outside(); else event.target.blur(); }} /></label>`}
    <ol class="bk-cards">
      ${shown.map(({ song, line }) => {
        const i = book.songs.indexOf(song);
        const mine = hearts.includes(song.id);
        const count = Math.max(live?.asks[song.id] || 0, mine ? 1 : 0);
        const now = live?.song === song.id;
        const sung = !now && live?.sung.includes(song.id);
        return html`<li key=${song.id} class=${`${now ? "now" : ""}${sung ? " sung" : ""}`}><button type="button" class="bk-pick" onClick=${() => open(i)}>
            <${SongCover} id=${song.id} art=${song.art} /><b>${i + 1}</b><span><${Found} text=${song.title} query=${search} /></span>
            <small>${now ? "Orain abesten" : sung ? "Abestuta" : html`<${Found} text=${line || song.author || firstWords(song)} query=${search} />`}</small></button>
          ${live && !now && html`<button type="button" class="bk-heart" aria-pressed=${String(mine)} aria-label=${`${song.title} abestu nahi dut`} onClick=${() => love(song.id, !mine)}><span><${Arrow} d=${HEART} />${count > 0 && html`<small>${count}</small>`}</span></button>`}</li>`;
      })}
    </ol>
    ${words && !shown.length && !others.length && !seeking && html`<p class="bk-hint">Ez dago kantutegian.${canSeek ? " Bilatu interneten:" : ""}</p>`}
    ${(seeking || canSeek) && html`<button type="button" class="bk-more bk-seek" disabled=${!!seeking} onClick=${outside}><${Arrow} d=${LENS} /><span>${seeking ? `«${seeking}» bilatzen…` : `Bilatu «${words}» interneten`}</span></button>`}
    ${seeking && html`<p class="bk-hint" role="status">Aurkitu bezain laster eskatuko da.</p>`}
    ${more.length > 0 && !words && html`<button type="button" class="bk-more" aria-expanded=${String(all)} onClick=${() => setAll(!all)}>${all ? "Ezkutatu besteak" : `Ikusi denak: beste ${more.length}`}<${Arrow} d=${all ? UP : CHEVRON} /></button>`}
    ${others.length > 0 && html`<section class="bk-others"><h2>Etxeko beste kantuak</h2>
      <ol class="bk-cards">${others.map(({ song, line }) => html`<li key=${song.id}><button type="button" class="bk-pick" disabled=${adding === song.id} onClick=${() => bring(song)}>
        <${SongCover} id=${song.id} art=${song.art} /><span><${Found} text=${song.title} query=${search} /></span><small><${Found} text=${line || song.author || song.first} query=${search} /></small>
        <i>${adding === song.id ? "Eskatzen…" : html`<${Arrow} d=${PLUS} />Eskatu`}</i></button></li>`)}</ol></section>`}
    ${note && html`<p class="bk-note" role="status">${note}</p>`}
    <p class="bk-until">Eskuragarri: ${until} arte</p>`;
}

// The covers whose drawing has figures at its foot, under the sky kept for a title; the wreath is shown whole.
const SCENES = ["alaia", "olentzero", "bikotea", "baserria", "kantuz"];

const PROBLEMS = {
  closed: ["Kantutegi hau itxita dago", "Estekak egun bat irauten du. Eskatu QR berri bat eman dizunari."],
  offline: ["Ez dago konexiorik", "Egiaztatu sarea eta saiatu berriro."],
};

/** Where whoever leads is, and the way back to them after looking at another song. */
function Leader({ book, live, following, follow }) {
  const at = book.songs.findIndex((song) => song.id === live.song);
  if (following) return at < 0 && html`<div class="bk-lead on" role="status"><i></i><span>${live.by} hurrengoa aukeratzen ari da</span></div>`; // in a song, it says it itself
  return html`<button type="button" class="bk-lead" onClick=${follow}><i></i><span>${at < 0 ? `${live.by} hurrengoa aukeratzen ari da` : html`${live.by} hemen doa: <b>${book.songs[at].title}</b>`}</span><strong>Jarraitu</strong></button>`;
}

function Book() {
  const following = useRef(true);
  const [{ book, live, problem }, setLive, take] = useBook({ ...PLACES, who: () => ({ token: token(), device: DEVICE, follows: following.current }) });
  const [, redraw] = useState(0);
  const [ident, setIdent] = useState(() => history.state?.song ?? null); // the song open: its place may change meanwhile
  const [hearts, setHearts] = useKept("hearts", []);
  const [chords, setChords] = useKept("chords", true);
  const [size, setSize] = useKept("size", 2);
  const [names, setNotation] = useKept("notation", null); // until they choose, as the book is printed
  const [speed, setSpeed] = useKept("speed", 1);
  const [moves, setMoves] = useKept("moves", true); // the page keeps up with what is sung
  const [asking, setAsking] = useState(0);
  const [session, setSession] = useKept("session", null);
  const prefs = { chords, setChords, size: Math.min(SIZES.length - 1, Math.max(0, size)), setSize, notation: names || book?.notation || "english", setNotation, speed: SPEEDS[speed] ? speed : 1, setSpeed, moves, setMoves };
  const setFollowing = (on) => { following.current = on; redraw((n) => n + 1); };
  useEffect(() => { document.title = book?.title || "Kantutegia"; }, [book?.title]);
  // A song is a step forward from the list, and going to the next one is not another.
  const show = (id) => {
    if (id === ident) return;
    if (id === null) {
      if (history.state?.fromList) return history.back();
      history.replaceState(null, "");
    } else if (ident === null) history.pushState({ song: id, fromList: true }, "");
    else history.replaceState({ ...history.state, song: id }, "");
    setIdent(id);
  };
  const led = useRef(null); // the song this page was last taken to, so that its own way back is told from the reader's
  useEffect(() => {
    const back = (event) => {
      const id = event.state?.song ?? null;
      setIdent(id);
      if (id !== led.current) setFollowing(false);
    };
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);
  // Between songs, or back from another app: not in the middle of one, nor of what they are writing.
  useFresh(!!book && (following.current || ident === null) && !document.activeElement?.matches("input") && !document.querySelector(".bk-search input")?.value, [live?.song, ident, !live]);
  const target = live ? live.song : undefined;
  const writing = useRef(false); // words in the search: a song that begins does not take them away
  const asked = useRef(false); // they have asked for what they left the song for, and go on with everybody at the next one
  useEffect(() => {
    if (!book || target === undefined) return;
    if (following.current && writing.current && target !== null) return setFollowing(false);
    if (!following.current && asked.current && ident === null && !writing.current) following.current = true;
    if (!following.current) return;
    led.current = target;
    show(target);
  }, [target, !!book, following.current]);
  // What was asked for on another night is over.
  useEffect(() => {
    if (!live || live.session === session) return;
    setSession(live.session);
    if (hearts.length) setHearts([]);
  }, [live?.session]);
  // A heart already sung has done its job.
  useEffect(() => {
    const left = hearts.filter((id) => !live?.sung.includes(id));
    if (live && left.length !== hearts.length) setHearts(left);
  }, [live?.sung.length]);
  if (!book) {
    if (!problem) return html`<p class="bk-wait">Kantutegia irekitzen…</p>`;
    const [title, text] = PROBLEMS[problem];
    return html`<div class="bk-wait"><h1>${title}</h1><p>${text}</p>${problem === "offline" && html`<button type="button" onClick=${() => location.reload()}>Saiatu berriro</button>`}</div>`;
  }
  const open = (next) => {
    const id = next === null ? null : book.songs[next].id;
    if (live) setFollowing(id === live.song);
    asked.current = false;
    led.current = id;
    if (id !== null) setAsking(0);
    show(id);
  };
  const ask = () => { open(null); setAsking((n) => n + 1); };
  const heart = (song, on) => (asked.current ||= on, setHearts((now) => (on ? [...now.filter((id) => id !== song), song] : now.filter((id) => id !== song))));
  const love = (song, on) => {
    heart(song, on);
    // Not heard: the heart goes back, so that nobody waits for a song that was never asked for.
    call("/api/songbook/ask", { token: token(), device: DEVICE, song, on }).then((answer) => answer.live && setLive(answer.live), () => heart(song, !on));
  };
  /** A song of the house that was not in the list; what went wrong, if it did. */
  const add = (song) => call("/api/songbook/add", { token: token(), device: DEVICE, song }).then((answer) => {
    if (answer.closed) return PROBLEMS.closed[0];
    heart(song, true);
    take(answer);
    return "";
  }, (error) => (error.status === 409 ? error.message : "") || "Ezin izan da gehitu. Saiatu berriro.");
  /** One that is not even here, by what they remember of it: its title, or what went wrong. */
  const seek = (words) => call("/api/songbook/seek", { token: token(), device: DEVICE, words }).then(({ found, ...answer }) => {
    if (answer.closed) return ["", PROBLEMS.closed[0]];
    heart(found.id, true);
    take(answer);
    return [found.title, ""];
  }, (error) => ["", (error.status && error.status < 504 && error.status !== 500 && error.message) || "Ezin izan da bilatu. Saiatu berriro."]);
  const index = book.songs.findIndex((song) => song.id === ident);
  return html`${index < 0
      ? html`<${Cover} book=${book} live=${live} open=${open} hearts=${hearts} love=${love} add=${add} seek=${seek} asking=${asking} writing=${writing} />`
      : html`<${Song} book=${book} live=${live} following=${following.current} index=${index} open=${open} ask=${ask} prefs=${prefs} />`}
    ${live && html`<${Leader} book=${book} live=${live} following=${following.current} follow=${() => setFollowing(true)} />`}`;
}

const place = document.getElementById("book");
if (location.hash === "#tv") import("./tv.js").then(({ Screen }) => { document.documentElement.classList.add("tv"); render(html`<${Screen} />`, place); });
else render(html`<${Book} />`, place);
