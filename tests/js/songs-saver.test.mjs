import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/js/songs-saver.js", import.meta.url), "utf8");
const kept = new Map();
globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value) };
globalThis.document = { addEventListener() {}, hidden: false };
globalThis.addEventListener = () => {};
let copies = 0;
/** The module as a page just opened has it. */
const open = () => import(`data:text/javascript;base64,${Buffer.from(`${source}\n// ${copies++}`).toString("base64")}`);
const drafts = () => JSON.parse(kept.get("atalaya.songs.unsaved") || "{}");
const song = (title, more = {}) => ({ title, author: "", capo: 0, sections: [], doubts: [], ...more });
const stale = (there) => Object.assign(new Error("stale"), { answer: { stale: true, song: there } });

test("a change made with no connection is sent when the songs are opened again", async () => {
  const first = await open();
  first.resume([{ id: "a", rev: 1, ...song("Nana") }], async () => { throw new Error("offline"); }, () => {});
  const saver = first.saverOf({ id: "a", rev: 1 });
  saver.put(song("Nana nueva"));
  await saver.flush();
  clearTimeout(saver.timer);
  assert.equal(saver.status, "error");
  assert.equal(drafts().a.song.title, "Nana nueva");

  const sent = [];
  const later = await open();
  const api = async (path, _method, body) => { sent.push([path, body.rev, body.song.title]); return { rev: 2, changed: 9 }; };
  const [shown] = later.resume([{ id: "a", rev: 1, ...song("Nana") }], api, () => {});
  assert.equal(shown.title, "Nana nueva", "drawn as it was left");
  await later.saverOf(shown).flush();
  assert.deepEqual(sent, [["/a", 1, "Nana nueva"]]);
  assert.deepEqual(drafts(), {});
});

test("a save whose answer got lost is not taken for somebody else's", async () => {
  const page = await open();
  let server = { id: "b", rev: 1, ...song("Uno") };
  let lose = true;
  const api = async (_path, _method, body) => {
    if (body.rev !== server.rev) throw stale(server);
    server = { ...server, ...body.song, rev: server.rev + 1, save: body.save };
    if (lose) throw new Error("the answer was lost");
    return { rev: server.rev, changed: 1 };
  };
  page.resume([server], api, () => {});
  const saver = page.saverOf(server);
  const seen = [];
  saver.listen = (fresh) => fresh && seen.push(fresh);
  saver.put(song("Dos"));
  await saver.flush();
  lose = false;
  saver.put(song("Tres"));
  await saver.flush(); // refused: the server is one ahead
  await saver.flush();
  clearTimeout(saver.timer);
  assert.equal(server.title, "Tres");
  assert.equal(saver.status, "saved");
  assert.deepEqual(seen, []);
});

test("a song changed on another device comes as it is there", async () => {
  const page = await open();
  const there = { id: "c", rev: 5, ...song("De otro"), save: "other" };
  page.resume([{ id: "c", rev: 1, ...song("Mía") }], async () => { throw stale(there); }, () => {});
  const saver = page.saverOf({ id: "c", rev: 1 });
  const seen = [];
  saver.listen = (fresh) => fresh && seen.push(fresh.title);
  saver.put(song("Mía, cambiada"));
  await saver.flush();
  assert.deepEqual(seen, ["De otro"]);
  assert.equal(saver.rev, 5);
  assert.equal(drafts().c.lost, true, "what was here is kept until the editor offers it");
  saver.take();
  assert.deepEqual(drafts(), {});

  kept.set("atalaya.songs.unsaved", JSON.stringify({ d: { rev: 1, song: song("Vieja"), save: "x" } }));
  const [shown] = (await open()).resume([{ id: "d", rev: 3, ...song("Nueva") }], async () => assert.fail("not sent"), () => {});
  assert.equal(shown.title, "Nueva");
});

test("what was written here is offered when the song had changed elsewhere", async () => {
  kept.clear();
  const page = await open();
  const there = { id: "e", rev: 5, ...song("De la tableta") };
  page.resume([{ id: "e", rev: 1, ...song("Antes") }], async () => { throw stale(there); }, () => {});
  const saver = page.saverOf({ id: "e", rev: 1 });
  let offered = null;
  saver.listen = (fresh) => { if (fresh) offered = [fresh.title, saver.take()?.title]; };
  saver.put(song("Del móvil"));
  await saver.flush();
  assert.deepEqual(offered, ["De la tableta", "Del móvil"]);
  assert.equal(saver.take(), null, "once");
  assert.deepEqual(drafts(), {});

  // With nobody looking, or from another day: it waits in the browser for the editor to be opened.
  saver.listen = null;
  saver.rev = 1;
  saver.put(song("Otra del móvil"));
  await saver.flush();
  const later = await open();
  const sent = [];
  const [shown] = later.resume([there], async (...what) => sent.push(what), () => {});
  assert.equal(shown.title, "De la tableta");
  assert.equal(later.saverOf(there).status, "saved");
  await later.saverOf(there).flush();
  assert.deepEqual(sent, []);
  assert.equal(later.saverOf(there).take().title, "Otra del móvil");
  assert.deepEqual(drafts(), {});
});

test("what the server does not take is said, and not sent again and again", async () => {
  kept.clear();
  const page = await open();
  let sent = 0;
  let long = true;
  const api = async () => {
    sent++;
    if (long) throw Object.assign(new Error("Demasiado larga"), { status: 400 });
    return { rev: 2, changed: 1 };
  };
  page.resume([{ id: "f", rev: 1, ...song("Larga") }], api, () => {});
  const saver = page.saverOf({ id: "f", rev: 1 });
  saver.put(song("Más larga"));
  await saver.flush();
  assert.deepEqual([saver.status, saver.refused, sent], ["refused", "Demasiado larga", 1]);
  assert.equal(drafts().f.song.title, "Más larga", "it is not lost");
  long = false;
  saver.put(song("Corta"));
  assert.deepEqual([saver.refused, saver.status], ["", "saving"]);
  await saver.flush();
  clearTimeout(saver.timer);
  assert.deepEqual([saver.status, sent, drafts()], ["saved", 2, {}]);
});
