import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const folder = new URL("../../atalaya/web/static/songbook/", import.meta.url);
const asModule = (text) => import(`data:text/javascript;base64,${Buffer.from(text).toString("base64")}`);
const source = await readFile(new URL("model.js", folder), "utf8");
const { QUALITIES, splitChord, wholeSection } = await asModule(source);
const shapes = (await readFile(new URL("shapes.js", folder), "utf8"))
  .replace('"../vendor/preact-htm.js"', '"data:text/javascript,export const html = () => null;"')
  .replace('"./model.js"', JSON.stringify(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`));
const { shapeOf } = await asModule(shapes);

const NOTES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const semitone = (note) => (NOTES[note[0]] + ({ "#": 1, b: 11 }[note[1]] || 0)) % 12;
const INTERVALS = { "": [0, 4, 7], m: [0, 3, 7], 7: [0, 4, 7, 10], m7: [0, 3, 7, 10], maj7: [0, 4, 7, 11], sus4: [0, 5, 7], sus2: [0, 2, 7], add9: [0, 2, 4, 7], 6: [0, 4, 7, 9], dim: [0, 3, 6], aug: [0, 4, 8] };
const STRINGS = [4, 9, 2, 7, 11, 4]; // E A D G B E

test("every chord the editor offers is held with its own notes", () => {
  const roots = ["C", "C#", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
  const named = roots.flatMap((root) => QUALITIES.map((quality) => root + quality));
  for (const name of [...named, "C/G", "C/E", "D/F#", "D/A", "G/B", "G/D", "Am/G", "Am/E", "A/E", "Em/G", "F/C", "B7"]) {
    const { root, quality, bass } = splitChord(name);
    const shape = shapeOf(name);
    assert.ok(shape, name);
    const sounds = shape.frets.map((fret, string) => (fret === null ? null : (STRINGS[string] + fret) % 12)).filter((note) => note !== null);
    const wanted = INTERVALS[quality].map((step) => (semitone(root) + step) % 12);
    const allowed = bass ? [...wanted, semitone(bass)] : wanted;
    assert.ok(sounds.every((note) => allowed.includes(note)), `${name}: a note that is not its own (${sounds})`);
    // The fifth is what a hand leaves out first.
    const needed = wanted.filter((_, i) => INTERVALS[quality][i] !== 7);
    assert.ok(needed.every((note) => sounds.includes(note)), `${name}: a note is missing (${sounds})`);
    assert.equal(sounds[0], semitone(bass || root), `${name}: its lowest note`);
    const held = shape.frets.filter((fret) => fret);
    assert.ok(Math.max(...held) - Math.min(...held) <= 3 && Math.max(...held) <= 13, `${name}: within a hand's reach`);
  }
  assert.equal(shapeOf("G/A").bass, "A", "a bass the shape leaves out is said");
  assert.equal(shapeOf("Cm7b5"), null);
  assert.equal(shapeOf("N.C."), null);
});

test("a chorus only named again is sung whole", () => {
  const chorus = { kind: "chorus", lines: [{ text: "Hator, hator", chords: [] }] };
  const again = { kind: "chorus", lines: [] };
  const verse = { kind: "verse", lines: [{ text: "Ikusiko duk", chords: [] }] };
  const song = { sections: [again, chorus, verse, again] };
  assert.equal(wholeSection(song, 3), chorus);
  assert.equal(wholeSection(song, 2), verse);
  assert.equal(wholeSection(song, 0), again, "there is none before it");
  assert.equal(wholeSection(song, 4), undefined);
});
