// The songbook on a big screen of the house (/cancionero#tv): the song whoever leads has picked, as large as it
// fits, or only the part being sung, for a room to read from the sofa. Between songs, the cover with the QR.

import { html, useEffect, useRef } from "../vendor/preact-htm.js";
import { Fit } from "./fit.js";
import { useAwake, useBook, useFresh } from "./follow.js";
import { keyOf, wholeSection } from "./model.js";
import { SongSheet } from "./sheet.js";

const PLACES = { book: "/api/songs/screen", news: "/api/songs/screen/live" };

/** Snow over the cover, slow and little: a still picture for hours is not kind to a television either. */
function Snow() {
  const canvas = useRef(null);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const el = canvas.current;
    const pen = el.getContext("2d");
    const size = () => { el.width = innerWidth; el.height = innerHeight; };
    size();
    addEventListener("resize", size);
    const flakes = Array.from({ length: 70 }, () => ({ x: Math.random(), y: Math.random(), r: 1 + Math.random() * 2.6, v: 0.018 + Math.random() * 0.03, w: Math.random() * 6 }));
    let frame = 0;
    let last = performance.now();
    const draw = (now) => {
      const passed = Math.min(now - last, 100) / 1000;
      last = now;
      pen.clearRect(0, 0, el.width, el.height);
      pen.fillStyle = "rgb(255 255 255 / 0.55)";
      for (const flake of flakes) {
        flake.y = (flake.y + flake.v * passed) % 1.02;
        pen.beginPath();
        pen.arc((flake.x + Math.sin(now / 4000 + flake.w) * 0.012) * el.width, flake.y * el.height, (flake.r * el.height) / 1080, 0, 7);
        pen.fill();
      }
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => { cancelAnimationFrame(frame); removeEventListener("resize", size); };
  }, []);
  return html`<canvas class="tv-snow" ref=${canvas} aria-hidden="true"></canvas>`;
}

const following = (count) => (count === 1 ? "Mugikor 1 zuzenean" : `${count} mugikor zuzenean`);

function Waiting({ book, live }) {
  const queue = (live?.queue || []).map((id) => book.songs.find((one) => one.id === id)).filter(Boolean).slice(0, 4);
  const asked = Object.entries(live?.asks || {}).map(([id, count]) => ({ song: book.songs.find((one) => one.id === id), count })).filter((one) => one.song && ![...live.sung, ...live.no].includes(one.song.id)).sort((a, b) => b.count - a.count).slice(0, 4);
  return html`<section class="tv-cover">
    ${!["arbola", "soila"].includes(book.art) && html`<img class="tv-art" src=${`/static/songbook/covers/${book.art}-screen.webp`} alt="" />`}
    <${Snow} />
    <div class="tv-title">
      <h1>${book.title}</h1>
      ${book.subtitle && html`<p>${book.subtitle}</p>`}
      <div class="tv-join"><img src=${book.qr} alt="Kantutegiaren QR kodea" /><div><b>Eskaneatu eta abestu</b><span>Kantuak berez irekitzen dira zure mugikorrean</span>${live?.people > 0 && html`<small>${following(live.people)}</small>`}</div></div>
      ${queue.length > 0 && html`<ol class="tv-asked">${queue.map((song, i) => html`<li key=${song.id}><i>${i ? `${i + 1}.` : "Hurrengoa"}</i>${song.title}</li>`)}</ol>`}
      ${!queue.length && asked.length > 0 && html`<ol class="tv-asked">${asked.map(({ song, count }) => html`<li key=${song.id}><i>♥ ${count}</i>${song.title}</li>`)}</ol>`}
    </div>
  </section>`;
}

function Singing({ book, live, index }) {
  const song = book.songs[index];
  const { chords } = book; // none while somebody leads: they are only for who plays
  const next = book.songs.find((one) => one.id === live.next);
  const part = live.section === null ? null : wholeSection(song, live.section);
  // The part being sung and the one after it; the whole song while no part is marked.
  const after = part && wholeSection(song, live.section + 1);
  const shown = part ? { ...song, sections: [part, ...(after ? [after] : [])] } : song;
  const drawn = { notation: book.notation, steps: live.steps, chords };
  const verse = (section) => song.sections.filter((one) => one.kind === "verse").indexOf(section) + 1;
  const alone = (section) => ({ ...song, key: keyOf(song), sections: [section] }); // a part does not tell the key
  return html`<section class="tv-song" key=${song.id}>
    <header><b>${index + 1}</b><h1>${song.title}</h1><aside>${next && html`<span>Hurrengoa · <b>${next.title}</b></span>`}<small>Eskaneatu mugikorrean ikusteko</small><img src=${book.qr} alt="" /></aside></header>
    <${Fit} what=${`${song.id} ${live.section} ${chords} ${live.steps} ${JSON.stringify(shown.sections).length}`} columns=${part ? 1 : 4} most=${part ? 0.13 : 0.075}>
      ${part
        ? html`<div class="tv-part" key=${live.section}><div>${part.kind === "verse" && !part.name && verse(part) > 0 && html`<h3>${verse(part)}. ahapaldia</h3>`}<${SongSheet} song=${alone(part)} ...${drawn} /></div>
            ${after && html`<div class="tv-after"><${SongSheet} song=${alone(after)} ...${drawn} /></div>`}</div>`
        : html`<${SongSheet} song=${song} ...${drawn} />`}
    </${Fit}>
  </section>`;
}

export function Screen() {
  const [{ book, live, problem }] = useBook({ ...PLACES, who: () => ({}) });
  useAwake();
  useFresh(!!book, [live?.song, !live?.song && live]); // from one song to the next, or while none is sung
  useEffect(() => { document.title = "Kantutegia telebistan"; }, []);
  useEffect(() => { // opened before anybody began, or the connection came and went: it looks again by itself
    if (!problem) return;
    const timer = setTimeout(() => dispatchEvent(new Event("hashchange")), 10_000);
    return () => clearTimeout(timer);
  });
  if (!book) return html`<section class="tv-cover"><${Snow} /><div class="tv-title"><h1>Kantutegia</h1><p>${problem === "closed" ? "Hasi abesten hemendik: Atalaya › Cancionero › Directo" : problem ? "Ez dago konexiorik Atalayarekin. Berez saiatuko da berriro." : "Irekitzen…"}</p></div></section>`;
  const index = live ? book.songs.findIndex((song) => song.id === live.song) : -1;
  return index < 0 ? html`<${Waiting} book=${book} live=${live} />` : html`<${Singing} book=${book} live=${live} index=${index} />`;
}
