import assert from "node:assert/strict";
import test from "node:test";

import { foresee, foreseeBook, readiness, swiped, wishes } from "../../atalaya/web/static/js/songs-queue.js";
import { wishOf, wishSaid } from "../../atalaya/web/static/songbook/wish.js";

const LIVE = { song: "a", section: 2, steps: 3, sung: [], asks: { c: 1, d: 4 }, added: [], wanted: ["c", "d", "e"], queue: ["b"], no: [], making: ["e"], trail: [], next: "b" };

test("a row is decided by how far or how fast it goes, and can be thrown back", () => {
  assert.equal(swiped(150, 0.1, 360), "yes");
  assert.equal(swiped(-150, 0, 360), "no");
  assert.equal(swiped(60, 0.1, 360), "");
  assert.equal(swiped(60, 0.9, 360), "yes");
  assert.equal(swiped(-40, -0.9, 360), "no");
  assert.equal(swiped(12, 2, 360), "", "a tap that trembles");
  assert.equal(swiped(200, -0.9, 360), "");
});

test("a change is seen before the server answers", () => {
  const yes = foresee(LIVE, { yes: "c" });
  assert.deepEqual([yes.wanted, yes.queue], [["d", "e"], ["b", "c"]]);
  assert.deepEqual(foresee(yes, { yes: "c", first: true }).queue, ["c", "b"]);
  const no = foresee(LIVE, { no: "c" });
  assert.deepEqual([no.wanted, no.no], [["d", "e"], ["c"]]);
  assert.deepEqual(foresee(no, { fresh: true }).no, []);
  const sung = foresee(yes, { song: "b" });
  assert.deepEqual([sung.song, sung.section, sung.steps, sung.queue, sung.trail, sung.next], ["b", null, 0, ["c"], ["a"], "c"]);
  const back = foresee(sung, { back: true });
  assert.deepEqual([back.song, back.queue, back.trail], ["a", ["b", "c"], []]);
  assert.equal(foresee(LIVE, { back: true }).song, "a", "there is none before");
  assert.equal(foresee(LIVE, { section: 4 }).section, 4);
  assert.deepEqual(foresee(yes, { out: "b" }).queue, ["c"]);
  assert.deepEqual(LIVE.queue, ["b"]);
});

test("what can be played goes first, and then the most wanted", () => {
  const songs = ["a", "b", "c", "d", "e"].map((id) => ({ id }));
  assert.deepEqual(wishes(songs, LIVE).map((one) => one.song.id), ["d", "c", "e"]);
});

test("it is said how ready a song is", () => {
  const song = { sections: [{ lines: [{ text: "La", chords: [{ at: 0, name: "C" }] }] }] };
  assert.deepEqual(readiness(song, true), ["Buscando acordes…", false]);
  assert.deepEqual(readiness(song), ["Lista", false]);
  assert.equal(readiness({ ...song, guess: "known" })[1], false);
  assert.equal(readiness({ ...song, guess: "known", rough: true })[1], true);
  assert.equal(readiness({ sections: [{ lines: [{ text: "La", chords: [] }] }] })[0], "Lista, sin acordes");
});

test("who asked is told what became of it", () => {
  const said = (id, live = LIVE) => wishSaid(wishOf(live, id));
  assert.equal(said("a"), "Orain abesten");
  assert.equal(said("b"), "Hurrengoa da");
  assert.equal(said("c"), "Gidariaren zain");
  assert.equal(said("e"), "Akordeak prestatzen…");
  assert.equal(said("c", { ...LIVE, queue: ["b", "c"] }), "Ilaran, 2.a");
  assert.equal(said("c", { ...LIVE, no: ["c"] }), "Oraingoz ez");
});

test("a song is sung again in the tone it was left in", () => {
  const live = foresee({ ...LIVE, tones: { b: -2 } }, { steps: 5 });
  const other = foresee(live, { song: "b" });
  assert.equal(other.steps, -2);
  assert.equal(foresee(other, { song: "a" }).steps, 5);
  assert.deepEqual(foresee({ ...other, sung: ["b"] }, { back: true }).queue, [], "one already sung does not wait again");
});

test("the book is seen changed at once, as the server will have it", () => {
  const book = { title: "K", sort: "title", songs: ["a", "b", "c"] };
  assert.deepEqual(foreseeBook(book, { drop: "b" }).songs, ["a", "c"]);
  assert.deepEqual(foreseeBook(book, { drop: ["a", "c"] }).songs, ["b"]);
  assert.deepEqual(foreseeBook(book, { add: ["c", "d"] }).songs, ["a", "b", "c", "d"]);
  const put = foreseeBook(book, { order: ["c", "a"] });
  assert.deepEqual([put.songs, put.sort], [["c", "a", "b"], "hand"], "one it did not know of stays");
  assert.deepEqual(foreseeBook(book, { title: "L", cover: false }), { ...book, title: "L", cover: false });
});
