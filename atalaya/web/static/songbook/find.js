// Looking for a song by its title, its author, its number or any of its words: without accents, by the beginning of
// each word, and with a letter wrong. For the house's lists and for the page of the QR.

import { html } from "../vendor/preact-htm.js";

const fold = (text) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const wordsOf = (text) => fold(text).match(/[\p{L}\d]+/gu) || [];

/** Whether two words are the same but for one letter: another, one more or one less. */
function nearly(a, b) {
  let i = 0;
  while (i < a.length && a[i] === b[i]) i++;
  return a.slice(i + 1) === b.slice(i + 1) || a.slice(i) === b.slice(i + 1) || a.slice(i + 1) === b.slice(i);
}
const begins = (word, asked) => word.startsWith(asked);
const resembles = (word, asked) => asked.length > 3 && [-1, 0, 1].some((more) => nearly(word.slice(0, asked.length + more), asked));
const every = (asked, words, like) => asked.every((one) => words.some((word) => like(word, one)));

const linesOf = (song) => (song.sections ? song.sections.flatMap((section) => section.lines.map((line) => line.text)) : [song.first || ""]);

function rank(song, asked, number) {
  const title = wordsOf(song.title);
  if (asked.length === 1 && asked[0] === String(number)) return { at: 0 };
  if (every(asked, title, begins)) return { at: begins(title[0], asked[0]) ? 1 : 2 };
  const name = [...title, ...wordsOf(song.author || "")];
  if (every(asked, name, begins)) return { at: 3 };
  if (every(asked, [...name, title.join("")], (word, one) => begins(word, one) || resembles(word, one))) return { at: 4 };
  if (asked.join("").length < 3) return null; // two letters are in every lyric
  const lines = linesOf(song);
  const line = lines.find((text) => every(asked, wordsOf(text), begins));
  if (line) return { at: 5, line };
  // What they remember may go over from one line to the next, or be of two places.
  if (asked.length < 2 || !every(asked, [...name, ...lines.flatMap(wordsOf)], begins)) return null;
  const hits = (text) => asked.filter((one) => wordsOf(text).some((word) => begins(word, one))).length;
  return { at: 6, line: lines.reduce((best, text) => (hits(text) > hits(best) ? text : best), "") };
}

/** The songs that answer, the best first: [{ song, line }], with the line of the lyrics it was found in, if any. */
export function find(songs, query, numbered = false) {
  const asked = wordsOf(query);
  if (!asked.length) return songs.map((song) => ({ song }));
  return songs.map((song, i) => ({ song, ...rank(song, asked, numbered ? i + 1 : NaN) })).filter((one) => one.at !== undefined).sort((a, b) => a.at - b.at);
}

/** The text in pieces, with what was looked for apart: [[text, found]]. */
export function pieces(text, query) {
  const asked = wordsOf(query);
  const out = [];
  let from = 0;
  for (const { 0: word, index } of asked.length ? text.normalize("NFC").matchAll(/[\p{L}\d]+/gu) : []) {
    const most = Math.max(0, ...asked.filter((one) => begins(fold(word), one)).map((one) => one.length));
    if (!most) continue;
    out.push([text.slice(from, index), false], [text.slice(index, index + most), true]);
    from = index + most;
  }
  return [...out, [text.slice(from), false]].filter(([piece]) => piece);
}

export const Found = ({ text, query }) => pieces(text, query).map(([piece, on]) => (on ? html`<mark>${piece}</mark>` : piece));
