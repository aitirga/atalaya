// The songs that are here more than once (songs/store.py, twins), two by two: the fullest, and the other with what
// would be lost without it. Nothing goes by itself, and what goes can be brought back for 30 days.

import { html } from "../../vendor/preact-htm.js";
import { labelOf, nameOf } from "../../songbook/model.js";
import { Icon } from "../icons.js";

const bare = (text) => text.normalize("NFD").replace(/[^\p{L}\d]+/gu, "").toLowerCase();
const textOf = (section) => section.lines.map((line) => bare(line.text)).join("");
const PIECE = 5; // letters in a row: most of them are the same in another spelling
const pieces = (text) => Array.from({ length: Math.max(0, text.length - PIECE + 1) }, (_, i) => text.slice(i, i + PIECE));
const chordsIn = (song) => song.sections.reduce((all, section) => all + section.lines.reduce((sum, line) => sum + line.chords.length, 0), 0);
const many = (count, one, more) => (count === 1 ? `1 ${one}` : `${count} ${more}`);

/** The parts of a song that another has not, whatever their spelling. */
export function onlyIn(song, other) {
  const there = new Set(other.sections.flatMap((section) => pieces(textOf(section))));
  return song.sections.filter((section) => {
    const mine = pieces(textOf(section));
    return mine.length > 9 && mine.filter((one) => there.has(one)).length < mine.length * 0.4;
  });
}

function Copy({ song, label, home, onOpen }) {
  return html`<a class="tw-copy" href=${`${home}/${song.id}`} onClick=${onOpen}>
    ${song.photos[0] ? html`<img src=${`api/songs/photos/${song.photos[0]}?small`} alt="" loading="lazy" />` : html`<span class="sg-thumb"><${Icon} name="note" /></span>`}
    <span><small>${label}</small><b>${song.title}</b><small>${many(chordsIn(song), "acorde", "acordes")} · ${many(song.sections.length, "parte", "partes")}</small></span></a>`;
}

export function Twins({ songs, repeated, book, home, act, remove, onOpen }) {
  const pairs = songs.filter((song) => repeated[song.id]).map((song) => [songs.find((one) => one.id === repeated[song.id]), song]).filter(([best]) => best);
  /** Without `gone`: the one that stays takes its place in the book, if only that one was in it. */
  const keep = async (stays, gone) => {
    if (book.songs.includes(gone.id) && !book.songs.includes(stays.id) && !(await act("/book", "PUT", { add: [stays.id] }))) return;
    await remove(gone);
  };
  return html`<div class="tw-list">${pairs.map(([best, song]) => {
    const own = onlyIn(song, best);
    return html`<article class="card tw-pair" key=${song.id}>
      <div class="tw-both"><${Copy} song=${best} label="La más completa" home=${home} onOpen=${onOpen} /><${Copy} song=${song} label="La otra" home=${home} onOpen=${onOpen} /></div>
      ${own.length > 0 && html`<p class="sg-warn">Solo la otra tiene: ${own.map((section) => section.lines.find((line) => line.text)?.text || nameOf(section) || labelOf(section.kind)).slice(0, 3).map((text) => `«${text}»`).join(", ")}${own.length > 3 ? ` y ${own.length - 3} más` : ""}.</p>`}
      <div class="sg-row">
        <button type="button" class=${`btn${own.length ? "" : " primary"}`} onClick=${() => keep(best, song)}><${Icon} name="check" />Quedarme con la completa</button>
        <button type="button" class="btn" onClick=${() => keep(song, best)}>Quedarme con la otra</button>
      </div></article>`;
  })}
    <p class="sg-note">La que quitas se puede recuperar durante 30 días, abajo, en «Eliminadas hace poco».</p></div>`;
}
