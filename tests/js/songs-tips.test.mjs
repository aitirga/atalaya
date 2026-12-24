import assert from "node:assert/strict";
import test from "node:test";

import { editedLine, splitTips, stands, takeTip, tipName } from "../../atalaya/web/static/js/song-tips.js";

const chord = (at, name, more = {}) => ({ at, name, ...more });
const names = (line) => line.chords.map(({ at, name }) => `${at}${name}`).join(" ");
const verse = (...lines) => ({ kind: "verse", lines });
const SONG = { title: "La gata", sections: [
  verse({ text: "La gata del tejado", chords: [chord(0, "C"), chord(8, "E", { doubt: true, alt: "Em" })] }),
  verse({ text: "La perra de la fuente", chords: [chord(0, "C"), chord(9, "E")] }),
] };
const SWAP = { kind: "swap", yours: false, mark: "1", lines: [{ s: 0, l: 0, edits: [{ at: 8, name: "Am", old: "E" }, { at: 14, name: "G" }] }, { s: 1, l: 0, edits: [{ at: 9, name: "Am", old: "E" }] }] };

test("a tip is seen in its line before it is taken", () => {
  const line = editedLine(SONG.sections[0].lines[0], SWAP.lines[0].edits);
  assert.equal(names(line), "0C 8Am 14G");
  assert.deepEqual(line.chords.map((one) => !!one.fresh), [false, true, true]);
  assert.equal(line.chords[1].doubt, undefined, "nobody doubts of it any more");
});

test("it is taken in every verse and then it says nothing more", () => {
  assert.ok(stands(SONG, SWAP));
  const next = takeTip(SONG, SWAP);
  assert.deepEqual(next.sections.map((section) => names(section.lines[0])), ["0C 8Am 14G", "0C 9Am"]);
  assert.ok(next.sections.every((section) => section.lines[0].chords.every((one) => !("fresh" in one))));
  assert.equal(names(SONG.sections[0].lines[0]), "0C 8E", "the one before is as it was, to go back to it");
  assert.ok(!stands(next, SWAP));
});

test("a chord already changed by hand is not changed again", () => {
  const other = { ...SONG, sections: SONG.sections.map((section) => verse({ ...section.lines[0], chords: [chord(0, "C"), chord(8, "F")] })) };
  assert.ok(!stands(other, { ...SWAP, lines: [SWAP.lines[0]] }));
});

test("several chords in a row at the end of a line stay in their order", () => {
  const line = { text: "fin", chords: [chord(0, "C"), chord(3, "G")] };
  assert.equal(names(editedLine(line, [{ at: 3, name: "D" }, { at: 3, name: "E" }])), "0C 3G 3D 3E");
});

test("a «(bis)» changes in both rounds, unless the second one has its own chords", () => {
  const line = { text: "La gata del tejado mira la luna (bis)", chords: [chord(0, "C"), chord(27, "E")] };
  const tip = { kind: "swap", lines: [{ s: 0, l: 0, edits: [{ at: 27, name: "G", old: "E" }] }] };
  const [plain] = takeTip({ sections: [verse(line)] }, tip).sections[0].lines;
  assert.equal(names(plain), "0C 27G");
  assert.equal(plain.rep, undefined);
  assert.equal(plain.text, line.text);
  const rep = [[chord(0, "Am"), chord(27, "E")]];
  const [own] = takeTip({ sections: [verse({ ...line, rep })] }, tip).sections[0].lines;
  assert.equal(names(own), "0C 27G");
  assert.deepEqual(own.rep.map((chords) => names({ chords })), ["0Am 27E"]);
});

test("they are named by what they are about", () => {
  assert.equal(tipName(SWAP, SONG), "Otros acordes aquí");
  assert.equal(tipName({ kind: "add", lines: [{ s: 0, l: 0, edits: [{ at: 1, name: "C" }] }] }, SONG), "Falta un acorde");
  assert.equal(tipName({ kind: "fill", lines: [{ s: 0, l: 0, edits: [] }, { s: 1, l: 0, edits: [] }] }, SONG), "2 estrofas sin acordes");
  assert.deepEqual(splitTips([SWAP, { ...SWAP, yours: true }]).map((some) => some.length), [1, 1]);
});
