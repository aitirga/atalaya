import assert from "node:assert/strict";
import { test } from "node:test";

import * as draw from "../../atalaya/web/static/js/esports-bracket.js";

const match = (id, round, prev = [], more = {}) => ({ id, round, prev, stage: "Playoffs", in: [], ...more });
const W = (id) => [id, "winner"];
const L = (id) => [id, "loser"];
const at = (tree, id) => { const node = tree.nodes.find((one) => one.match.id === id); return [node.x, node.y, node.lower]; };

test("a knockout is a tree: each match halfway between the two it comes from", () => {
  const tree = draw.treeOf([
    match("f", "Grand final", [W("s1"), W("s2")]), match("s2", "Semifinal 2", [W("q3"), W("q4")]), match("s1", "Semifinal 1", [W("q1"), W("q2")]),
    match("q4", "Quarterfinal 4"), match("q3", "Quarterfinal 3"), match("q2", "Quarterfinal 2"), match("q1", "Quarterfinal 1"),
  ]);
  assert.deepEqual(["q1", "q2", "q3", "q4", "s1", "s2", "f"].map((id) => at(tree, id)), [
    [0, 0, false], [0, 1, false], [0, 2, false], [0, 3, false], [1, 0.5, false], [1, 2.5, false], [2, 1.5, false],
  ]);
  assert.deepEqual([tree.columns, tree.rows, tree.split, tree.edges.length], [3, 4, null, 6]);
});

test("the lower bracket goes under the upper one, and the final is of both", () => {
  const tree = draw.treeOf([
    match("u1", "Upper bracket semifinal 1"), match("u2", "Upper bracket semifinal 2"), match("uf", "Upper bracket final", [W("u1"), W("u2")]),
    match("l1", "Lower bracket quarterfinal 1", [L("u1")]), match("l2", "Lower bracket quarterfinal 2", [L("u2")]),
    match("ls", "Lower bracket semifinal", [W("l1"), W("l2")]), match("lf", "Lower bracket final", [L("uf"), W("ls")]),
    match("gf", "Grand final", [W("uf"), W("lf")]),
  ]);
  assert.equal(tree.split, 2);
  assert.deepEqual(at(tree, "gf"), [4, 0.5, false]);
  assert.deepEqual(["l1", "l2", "ls", "lf"].map((id) => at(tree, id)), [[1, 2, true], [1, 3, true], [2, 2.5, true], [3, 2.5, true]]);
  const places = tree.nodes.map((node) => `${node.x}/${node.y}`);
  assert.equal(new Set(places).size, places.length); // none over another
});

test("a final played again stays up, and a ring in the data does not hang it", () => {
  const again = draw.treeOf([match("a", "Grand final"), match("b", "Grand final 2", [W("a"), L("a")])]);
  assert.deepEqual(at(again, "b"), [1, 0, false]);
  assert.equal(draw.treeOf([match("a", "1", [W("b")]), match("b", "2", [W("a")])]).nodes.length, 2);
});

test("a stage without a tree goes by its rounds, or by its days", () => {
  const swiss = [match("1", "Round 1", [], { date: "2026-10-19" }), match("2", "Round 1", [], { date: "2026-10-20" }), match("3", "Round 2", [], { date: "2026-10-20" })];
  assert.deepEqual(draw.roundsOf(swiss).map((row) => [row.round, row.matches.length, row.dates.length]), [["Round 1", 2, 2], ["Round 2", 1, 1]]);
  const league = [match("1", null, [], { date: "2026-07-25" }), match("2", null, [], { date: "2026-07-26" })];
  assert.deepEqual(draw.roundsOf(league).map((row) => [row.round, row.dates]), [[null, ["2026-07-25"]], [null, ["2026-07-26"]]]);
  assert.deepEqual(["Qualification match 2", "Round 1 match 2", "Round 3", "Grand final"].map(draw.roundOf), ["Qualification match", "Round 1", "Round 3", "Grand final"]);
});

test("in its half of the bracket a match says only its round", () => {
  assert.deepEqual(["Upper bracket final", "Lower Bracket Round 1 Match 2", "Grand final"].map(draw.inHalf), ["Final", "Round 1 Match 2", "Grand final"]);
});

test("the stages keep their order, each drawn its own way", () => {
  const found = draw.drawOf([match("a", "Round 1", [], { stage: "Swiss" }), match("b", "Semifinal 1"), match("c", "Grand final", [W("b"), W("gone")])]);
  assert.deepEqual(found.map((one) => [one.stage, !!one.tree, !!one.rounds]), [["Swiss", false, true], ["Playoffs", true, false]]);
});

test("a match is seen when its broadcast was watched past it", () => {
  const sessions = [{ id: "s", chapters: [{ at: 100, a: "A" }, { at: 900, a: "C" }] }];
  const first = match("1", null, [], { in: [{ session: "s", at: 100 }] });
  const second = match("2", null, [], { in: [{ session: "s", at: 900 }] });
  const watched = (at, done = false) => () => ({ started: at > 0, done, at });
  assert.equal(draw.matchPlace(first, sessions, watched(50)), null);
  assert.equal(draw.matchPlace(first, sessions, watched(400)), "half");
  assert.equal(draw.matchPlace(first, sessions, watched(1000)), "seen");
  assert.equal(draw.matchPlace(second, sessions, watched(1000)), "half");
  assert.equal(draw.matchPlace(second, sessions, watched(0, true)), "seen");
});
