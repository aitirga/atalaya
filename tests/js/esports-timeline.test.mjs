import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/esports-timeline.js", import.meta.url), "utf8");
const line = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

const day = (date, more = {}) => ({ date, n: 1, state: "past", stages: [], sessions: [], matches: [], ...more });
const states = (map) => (session) => map[session.id] || {};

test("the stages are said in Spanish, and left as they are in English", () => {
  for (const [raw, said] of [
    ["Swiss Stage", "Fase suiza"], ["Group Stage 2 - Group A", "Fase de grupos 2 · Grupo A"], ["Play-In", "Play-In"], ["Play-ins", "Play-in"],
    ["Playoffs", "Eliminatorias"], ["Quarterfinals", "Cuartos"], ["Round of 16", "Octavos"], ["Day 3", "Día 3"],
    ["Grand final", "Gran final"], ["Upper bracket semifinal", "Cuadro superior · Semifinales"], ["Lower Bracket", "Cuadro inferior"], ["Regular Season", "Fase regular"],
    ["Fase final de Bilbao", "Fase final de Bilbao"], ["", ""],
  ]) assert.equal(stageOf(raw), said, raw);
  assert.equal(line.stageName("Group Stage 2 - Group A", "en"), "Group Stage 2 · Group A");
});
test("the names PandaScore gives its matches read well in Spanish", () => {
  assert.equal(stageOf("Play-In Elimination"), "Play-In eliminatoria");
  assert.equal(stageOf("Qualification match 1"), "Partido de clasificación 1");
  assert.equal(stageOf("Qualifying Series"), "Clasificatoria");
  assert.equal(stageOf("Semifinal 1"), "Semifinal 1");
  assert.equal(stageOf("Upper bracket semifinal 2"), "Cuadro superior · Semifinal 2");
  assert.equal(stageOf("Upper Bracket Round 1 match 2"), "Cuadro superior · Ronda 1, partido 2");
});

test("groups that take turns are one stretch", () => {
  const days = ["Play-In Group A", "Play-In Group B", "Play-In Elimination", "Group A", "Group B"].map((stage, n) => day(String(n), { stages: [stage] }));
  assert.deepEqual(line.stretches(days).map((one) => [one.stage, one.days.length]), [["Play-In", 2], ["Play-In Elimination", 1], ["Group Stage", 2]]);
});

const stageOf = (raw) => line.stageName(raw, "es");

test("the winners' match is said in Spanish however it is written", () => {
  assert.deepEqual(["Winner's match", "Winners match", "Winners' Match"].map(stageOf), Array(3).fill("Partido de ganadores"));
});

test("days of the same stage go together, and one that says none stays with those before", () => {
  const days = [day("1", { stages: ["Swiss"] }), day("2"), day("3", { stages: ["Playoffs"] }), day("4", { stages: ["Playoffs"] })];
  assert.deepEqual(line.stretches(days).map((one) => [one.stage, one.days.length]), [["Swiss", 2], ["Playoffs", 2]]);
});

test("a day opens with the broadcast chosen, else the one half watched, else this language's", () => {
  const sessions = [{ id: "a", language: "en" }, { id: "b", language: "es" }, { id: "c", language: "es" }];
  const versions = line.versionsOf(day("1", { sessions: ["a", "b", "c", "gone"] }), sessions, "es");
  assert.deepEqual(versions.map((one) => one.id), ["b", "c", "a"]);
  assert.equal(line.sessionOf(versions).id, "b");
  assert.equal(line.sessionOf(versions, { state: states({ a: { started: true } }) }).id, "a");
  assert.equal(line.sessionOf(versions, { picked: "c", state: states({ a: { started: true } }) }).id, "c");
  assert.equal(line.sessionOf([]), null);
});

test("the timeline opens where the house is: half watched, the next one, today, the first", () => {
  const sessions = ["a", "b", "c"].map((id) => ({ id, language: "es" }));
  const days = [day("1", { sessions: ["a"] }), day("2", { sessions: ["b"] }), day("3", { sessions: ["c"] }), day("4", { state: "today", matches: ["m"] })];
  const at = (map, more = {}) => line.openingDay(days, sessions, { state: states(map), ...more });
  assert.equal(at({}), "1");
  assert.equal(at({ a: { done: true }, b: { started: true } }), "2");
  assert.equal(at({ a: { done: true } }), "2");
  assert.equal(at({ c: { done: true } }), "3"); // nothing after it to watch
  assert.equal(at({}, { status: "live" }), "4");
  assert.equal(at({ b: { started: true } }, { kept: "3" }), "3");
  assert.equal(at({}, { kept: "gone" }), "1");
  assert.equal(line.openingDay([], []), null);
});

test("without spoilers as many games as the best of says and only the marks that give nothing away", () => {
  const match = (id, format) => ({ id, a: id, b: "x", format });
  const matches = [match("m1", "Bo5"), match("m2", "Bo1"), match("m3", "Bo3")];
  const session = { chapters: [
    { at: 0, title: "Intro", safe: true },
    { at: 100, match: "m1", a: "m1", b: "x", safe: true, exact: true, games: [100, 200, 300] },
    { at: 600, title: "m1 wins", safe: false },
    { at: 700, match: "m2", a: "m2", b: "x", safe: true, games: [700] },
  ] };
  const rows = line.trackOf(day("1", { matches: ["m1", "m2", "m3"] }), session, matches, true);
  assert.deepEqual(rows.map((row) => [row.id, row.at, row.games.length]), [["m1", 100, 5], ["m2", 700, 0], ["m3", null, 0]]);
  assert.equal(line.trackOf(day("1", { matches: ["m1"] }), session, matches, false)[0].games.length, 3);
  const rounds = { chapters: [{ at: 0, title: "Round 1", safe: true }, { at: 90, title: "Carlsen wins", safe: false }] };
  assert.deepEqual(line.trackOf(day("1"), rounds, [], true).map((row) => row.chapter.title), ["Round 1"]);
  assert.deepEqual(line.trackOf(day("1", { matches: ["m1"] }), null, matches, true).map((row) => row.at), [null]);
});

test("back goes to the start of the match on, or to the one before when it has just begun", () => {
  const rows = [{ at: 100 }, { at: null }, { at: 900 }, { at: 1800 }];
  const at = (seconds) => { const { now, prev, next } = line.placeIn(rows, seconds); return [now?.at, prev?.at, next?.at]; };
  assert.deepEqual(at(10), [undefined, undefined, 100]);
  assert.deepEqual(at(500), [100, 100, 900]);
  assert.deepEqual(at(905), [900, 100, 1800]);
  assert.deepEqual(at(5000), [1800, 1800, undefined]);
  assert.equal(line.placeIn(rows, null).next.at, 100);
});

test("an edition is said by its year, and by its season when it has one", () => {
  const said = (name, of) => line.editionLabel({ name, start: "2025-01-10" }, of);
  assert.equal(said("Worlds 2023", "Worlds 2026"), "2023");
  assert.equal(said("LEC Spring 2025", "LEC Summer 2026"), "Spring 2025");
  assert.equal(said("Torneo de Candidatos", "Torneo de Candidatos 2024"), "2025");
});

test("a device remembers its place, and opens again what was left open a while ago", () => {
  const kept = {};
  const get = (key) => kept[key] ?? null;
  const set = (key, value) => { if (value === null) delete kept[key]; else kept[key] = value; };
  line.keepPlace(get, set, "worlds", { day: "2026-10-23" }, 1);
  line.keepPlace(get, set, "worlds", { session: "yt:a" }, 2);
  assert.deepEqual(line.placeKept(get, "worlds"), { day: "2026-10-23", session: "yt:a", when: 2 });
  for (let n = 0; n < 40; n += 1) line.keepPlace(get, set, `t${n}`, { day: "x" }, 10 + n);
  assert.deepEqual(line.placeKept(get, "worlds"), {}); // only the last ones
  line.keepOpen(set, { id: "worlds", game: "lol", name: "Worlds", guide: { heavy: true } }, 1000);
  assert.equal(line.leftOpen(get, 60_000).name, "Worlds");
  assert.equal(line.leftOpen(get, 60_000).guide, undefined);
  assert.equal(line.leftOpen(get, 1000 + 31 * 60_000), null);
  line.keepOpen(set, null);
  assert.equal(line.leftOpen(get, 1001), null);
  kept["esports.tn.last"] = "{broken";
  assert.equal(line.leftOpen(get, 1001), null);
});

test("a series that ended early shows the same games as one that went the distance", () => {
  const shown = (games, format) => line.gamesShown(games, format, true);
  assert.deepEqual(shown([1, 2, 3], "Bo5"), [1, 2, 3, null, null]);
  assert.equal(shown([1, 2, 3, 4], "Bo5").length, shown([1, 2, 3, 4, 5], "Bo5").length);
  assert.deepEqual(shown([1, 2], "Bo3"), [1, 2, null]);
  assert.deepEqual(shown([1, 2, 3, 4], "Bo3"), [1, 2, 3]); // a game played again
  assert.deepEqual([shown([1, 2, 3], null), shown([1], "Bo5"), shown(undefined, "Bo3"), shown([1, 2], "Bo1")], [[], [], [], []]);
  assert.deepEqual(line.gamesShown([1, 2, 3], "Bo5", false), [1, 2, 3]);
});
