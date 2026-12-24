// What waits while singing together, without a page: what a swipe means, how a change is seen before the server
// answers (songs/live.py does the same for good), and what is said of a song that has just come.

const FAR = 0.34; // of the row's width: past it a slow finger has decided
const FLICK = 0.55; // px a millisecond: a quick one decides sooner
const LEAST = 28; // px

/** What letting go of a row means: "yes" to the right, "no" to the left, or nothing. */
export function swiped(dx, speed, width) {
  const far = Math.abs(dx) >= width * FAR;
  const flicked = Math.abs(dx) >= LEAST && Math.abs(speed) >= FLICK && Math.sign(speed) === Math.sign(dx);
  if (!far && !flicked) return "";
  if (far && Math.abs(speed) >= FLICK && Math.sign(speed) !== Math.sign(dx)) return ""; // thrown back
  return dx > 0 ? "yes" : "no";
}

const without = (list, id) => list.filter((one) => one !== id);
const settled = (live, id) => ({ ...live, wanted: without(live.wanted, id), queue: without(live.queue, id), no: without(live.no, id) });

/** The book as it will be with a change of it: `drop` is a song or several (songs/store.py, set_book). */
export function foreseeBook(book, { songs, order, add, drop, ...rest }) {
  let ids = songs ?? book.songs;
  if (order) ids = [...order.filter((id) => ids.includes(id)), ...ids.filter((id) => !order.includes(id))];
  if (add) ids = [...ids, ...add.filter((id) => !ids.includes(id))];
  if (drop) ids = ids.filter((id) => ![drop].flat().includes(id));
  return { ...book, ...(order && { sort: "hand" }), ...rest, songs: ids };
}

/** The session as it will be with a change of whoever leads. */
export function foresee(live, { yes, first, no, out, order, song, back, fresh, ...rest }) {
  let next = { ...live, ...rest, ...("steps" in rest && live.song && { tones: { ...live.tones, [live.song]: rest.steps } }) };
  const sing = (id) => ({ ...settled(next, id), song: id, section: null, steps: next.tones?.[id] || 0, next: next.queue.find((one) => one !== id && !next.making.includes(one)) ?? (next.next === id ? null : next.next) });
  if (back) {
    const id = next.trail.at(-1);
    if (id) next = { ...sing(id), trail: next.trail.slice(0, -1) };
    if (id && live.song && !live.sung.includes(live.song)) next.queue = [live.song, ...next.queue];
  } else if (song !== undefined && song !== live.song) next = { ...sing(song), trail: live.song ? [...next.trail, live.song] : next.trail };
  if (yes) {
    next = settled(next, yes);
    next.queue = first ? [yes, ...next.queue] : [...next.queue, yes];
  }
  if (no) next = { ...settled(next, no), no: [...without(next.no, no), no] };
  if (out) next.queue = without(next.queue, out);
  if (order) next.queue = order;
  if (fresh) next = { ...next, sung: [], no: [] };
  return next;
}

/** The songs asked for, for who decides: first those that can be played, and of them the most wanted. */
export function wishes(songs, live) {
  const found = live.wanted.map((id) => songs.find((song) => song.id === id)).filter(Boolean);
  const making = (song) => live.making.includes(song.id);
  return found.map((song, i) => ({ song, i, making: making(song), hearts: live.asks[song.id] || 0 }))
    .sort((a, b) => a.making - b.making || b.hearts - a.hearts || a.i - b.i);
}

/** How ready a song is to be played: [what is said, whether its chords want a look]. */
export function readiness(song, making) {
  if (making) return ["Buscando acordes…", false];
  if (!song.sections.some((section) => section.lines.some((line) => line.chords.length))) return ["Lista, sin acordes", true];
  if (song.rough || song.guess === "new") return ["Repasa los acordes", true];
  return [song.guess ? "Lista, acordes aproximados" : "Lista", false];
}
