// The songbook on a big screen of the house (/cancionero#tv): the song whoever leads has picked, as large as it
// fits, or only the part being sung, for a room to read from the sofa. Between songs, the cover with the QR.

import { html, useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";
import { useAwake, useBook } from "./follow.js";
import { keyOf, wholeSection } from "./model.js";
import { SongSheet } from "./sheet.js";

const PLACES = { book: "/api/songs/screen", news: "/api/songs/screen/live" };

/** What is inside as large as it fits, in one, two or three columns; a line that breaks in two counts against. */
function Fit({ columns = 3, most = 0.11, what, children }) {
  const box = useRef(null);
  const [font, setFont] = useState(0); // measured again once the serif is here
  useEffect(() => { document.fonts.ready.then(() => setFont((n) => n + 1)); }, []);
  useLayoutEffect(() => {
    const el = box.current;
    const fit = () => {
      const [wide, tall] = [el.clientWidth, el.clientHeight];
      if (!wide || !tall) return;
      const holds = (size) => {
        el.style.setProperty("--size", `${size}px`);
        return el.scrollWidth <= wide + 1 && el.scrollHeight <= tall + 1;
      };
      let best = { score: 0, size: 14, count: 1 };
      for (let count = 1; count <= columns; count += 1) {
        el.style.columnCount = count;
        let [low, high] = [12, Math.round(innerHeight * most)];
        while (high - low > 1) {
          const middle = Math.floor((low + high) / 2);
          if (holds(middle)) low = middle;
          else high = middle;
        }
        for (const size of [low, Math.round(low * 0.88), Math.round(low * 0.76)]) { // a little smaller may keep its lines whole
          if (!holds(size)) continue;
          const broken = [...el.querySelectorAll(":not(.tv-after) > .sb-sheet .sb-line")].some((line) => line.offsetHeight > size * (line.querySelector(".sb-chord") ? 3.2 : 2.1));
          const score = size * (broken ? 0.7 : 1);
          if (score > best.score) best = { score, size, count };
        }
      }
      el.style.columnCount = best.count;
      el.style.setProperty("--size", `${best.size}px`);
    };
    fit();
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, [what, font]);
  return html`<div class="tv-fit" ref=${box}>${children}</div>`;
}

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
  const asked = Object.entries(live?.asks || {}).map(([id, count]) => ({ song: book.songs.find((one) => one.id === id), count })).filter((one) => one.song && !live.sung.includes(one.song.id)).sort((a, b) => b.count - a.count).slice(0, 4);
  return html`<section class="tv-cover">
    ${!["arbola", "soila"].includes(book.art) && html`<img class="tv-art" src=${`/static/songbook/covers/${book.art}-screen.webp`} alt="" />`}
    <${Snow} />
    <div class="tv-title">
      <h1>${book.title}</h1>
      ${book.subtitle && html`<p>${book.subtitle}</p>`}
      <div class="tv-join"><img src=${book.qr} alt="Kantutegiaren QR kodea" /><div><b>Eskaneatu eta abestu</b><span>Kantuak berez irekitzen dira zure mugikorrean</span>${live?.people > 0 && html`<small>${following(live.people)}</small>`}</div></div>
      ${asked.length > 0 && html`<ol class="tv-asked">${asked.map(({ song, count }) => html`<li key=${song.id}><i>♥ ${count}</i>${song.title}</li>`)}</ol>`}
    </div>
  </section>`;
}

function Singing({ book, live, index }) {
  const song = book.songs[index];
  const { chords } = book; // none while somebody leads: they are only for who plays
  const next = book.songs.slice(index + 1).find((one) => !live.sung.includes(one.id));
  const part = live.section === null ? null : wholeSection(song, live.section);
  // The part being sung and the one after it; the whole song while no part is marked.
  const after = part && wholeSection(song, live.section + 1);
  const shown = part ? { ...song, sections: [part, ...(after ? [after] : [])] } : song;
  const drawn = { notation: book.notation, steps: live.steps, chords };
  const verse = (section) => song.sections.filter((one) => one.kind === "verse").indexOf(section) + 1;
  const alone = (section) => ({ ...song, key: keyOf(song), sections: [section] }); // a part does not tell the key
  return html`<section class="tv-song" key=${song.id}>
    <header><b>${index + 1}</b><h1>${song.title}</h1></header>
    <${Fit} what=${`${song.id} ${live.section} ${chords} ${live.steps} ${JSON.stringify(shown.sections).length}`} columns=${part ? 1 : 3} most=${part ? 0.13 : 0.075}>
      ${part
        ? html`<div class="tv-part" key=${live.section}><div>${part.kind === "verse" && verse(part) > 0 && html`<h3>${verse(part)}. ahapaldia</h3>`}<${SongSheet} song=${alone(part)} ...${drawn} /></div>
            ${after && html`<div class="tv-after"><${SongSheet} song=${alone(after)} ...${drawn} /></div>`}</div>`
        : html`<${SongSheet} song=${song} ...${drawn} />`}
    </${Fit}>
    <footer><span>${next ? html`Hurrengoa · <b>${next.title}</b>` : ""}</span><div><small>Eskaneatu mugikorrean ikusteko</small><img src=${book.qr} alt="" /></div></footer>
  </section>`;
}

export function Screen() {
  const [{ book, live, problem }] = useBook({ ...PLACES, who: () => ({}) });
  useAwake();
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
