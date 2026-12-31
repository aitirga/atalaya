// The songbook on a big screen of the house (/cancionero#tv): the song whoever leads has picked, as large as it
// fits, with the part being sung standing out, for a room to read from the sofa. Between songs, the cover with the QR.

import { html, useEffect, useRef } from "../vendor/preact-htm.js";
import { SongCover } from "./cover.js";
import { Fit } from "./fit.js";
import { useAwake, useBook, useFresh } from "./follow.js";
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
  const next = queue[0] || book.songs.find((one) => one.id === live?.next);
  return html`<section class="tv-cover">
    ${next?.art ? html`<div class="tv-next" key=${next.art}><${SongCover} id=${next.id} art=${next.art} large /></div>`
      : !["arbola", "soila"].includes(book.art) && html`<img class="tv-art" src=${`/static/songbook/covers/${book.art}-screen.webp`} alt="" />`}
    <${Snow} />
    <div class="tv-title">
      <h1>${book.title}</h1>
      ${book.subtitle && html`<p>${book.subtitle}</p>`}
      <div class="tv-join"><img src=${book.qr} alt="Kantutegiaren QR kodea" /><div><b>Eskaneatu eta abestu</b><span>Kantuak berez irekitzen dira zure mugikorrean</span>${live?.people > 0 && html`<small>${following(live.people)}</small>`}</div></div>
      ${queue.length > 0 && html`<ol class="tv-asked">${queue.map((song, i) => html`<li key=${song.id}><i>${i ? `${i + 1}.` : "Hurrengoa"}</i>${song.title}</li>`)}</ol>`}
      ${!queue.length && (next || asked.length > 0) && html`<ol class="tv-asked">${next && html`<li key="next"><i>Hurrengoa, agian</i>${next.title}</li>`}${asked.filter((one) => one.song !== next).map(({ song, count }) => html`<li key=${song.id}><i>♥ ${count}</i>${song.title}</li>`)}</ol>`}
    </div>
  </section>`;
}

function Singing({ book, live, index }) {
  const song = book.songs[index];
  const { chords } = book; // none while somebody leads: they are only for who plays
  const next = book.songs.find((one) => one.id === live.next);
  return html`<section class="tv-song" key=${song.id}>
    <header>${song.art && html`<${SongCover} id=${song.id} art=${song.art} />`}<b>${index + 1}</b><h1>${song.title}</h1><aside>${next && html`<span>Hurrengoa · <b>${next.title}</b></span>`}<small>Eskaneatu mugikorrean ikusteko</small><img src=${book.qr} alt="" /></aside></header>
    <${Fit} what=${`${song.id} ${chords} ${live.steps} ${JSON.stringify(song.sections).length}`} columns=${4} most=${0.075}>
      <${SongSheet} song=${song} notation=${book.notation} steps=${live.steps} chords=${chords} now=${live.section} />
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
