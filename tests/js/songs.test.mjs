import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/songbook/model.js", import.meta.url), "utf8");
const model = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const { cleanText, copyChords, doubtsOf, dropChord, editChord, layLine, moveChord, putChord, readChord, reflow, sameBeat, shiftChord, showChord, splitChord, splitSection, sungAgain } = model;
const examples = JSON.parse(await readFile(new URL("../data/chords.json", import.meta.url), "utf8"));

const line = (text, ...chords) => ({ text, chords: chords.map(([at, name]) => ({ at, name })) });
const measure = (text, face) => text.length * (face === "chord" ? 0.6 : 0.5);

test("reads, names and moves chords as the server does", () => {
  for (const [written, name] of examples.read) assert.equal(readChord(written), name, written);
  for (const [name, notation, steps, shown] of examples.show) assert.equal(showChord(name, notation, steps), shown, name);
  assert.equal(shiftChord("N.C.", 3), "N.C.");
  assert.deepEqual(splitChord("F#m7/C#"), { root: "F#", quality: "m7", bass: "C#" });
});

test("a line is cut where its chords stand", () => {
  const units = layLine(line("Noche de paz", [0, "C"], [2, "G"], [9, "Am"]), { measure, notation: "latin" });
  assert.deepEqual(units.map((unit) => unit.parts.map((part) => part.text)), [["No", "che"], [" "], ["de"], [" "], ["paz"]]);
  assert.ok(units[0].parts[1].push > 0 && units[0].parts[1].dash, "two chords that would touch open the word");
  assert.equal(units[4].parts[0].push, 0);
  // Chords with no words under them follow one another.
  const alone = layLine(line("", [0, "C"], [0, "G"]), { measure });
  assert.equal(alone.length, 2);
  assert.ok(alone[1].parts[0].push > 0);
  assert.deepEqual(layLine(line("Hola", [0, "C"]), { measure, chords: false })[0].parts[0].chord, null);
});

test("chords stay over their letters while the words are edited", () => {
  const verse = [line("Noche de paz", [0, "C"], [9, "G"]), line("noche de amor", [9, "Am"])];
  const over = (lines) => lines.map((one) => one.chords.map((chord) => `${chord.name}:${one.text.slice(chord.at, chord.at + 3)}`));
  assert.deepEqual(over(reflow(verse, "Noche santa de paz\nnoche de amor")), [["C:Noc", "G:paz"], ["Am:amo"]]);
  assert.deepEqual(over(reflow(verse, "Noche\nde paz\nnoche de amor")), [["C:Noc"], ["G:paz"], ["Am:amo"]]);
  assert.deepEqual(over(reflow(verse, "Noche de paz noche de amor")), [["C:Noc", "G:paz", "Am:amo"]]);
  assert.deepEqual(over(reflow(verse, "noche de amor")), [["Am:amo"]], "a deleted line takes its chords with it");
  assert.deepEqual(over(reflow(verse, "Noche de luz\nnoche de amor")), [["C:Noc", "G:luz"], ["Am:amo"]]);
});

test("puts, moves, changes and drops chords", () => {
  const song = { sections: [{ kind: "verse", lines: [line("Noche de paz", [0, "C"]), line("todo duerme")] }] };
  const [put, index] = putChord(song, 0, 0, 9, "G");
  assert.equal(index, 1);
  const [replaced] = putChord(put, 0, 0, 9, "F");
  assert.deepEqual(replaced.sections[0].lines[0].chords.map((chord) => chord.name), ["C", "F"]);
  const [moved, there] = moveChord(put, { s: 0, l: 0, index: 1 }, { s: 0, l: 1, at: 5 });
  assert.equal(there, 0);
  assert.deepEqual(moved.sections[0].lines.map((one) => one.chords.length), [1, 1]);
  const doubtful = { sections: [{ kind: "verse", lines: [{ text: "Paz", chords: [{ at: 0, name: "Em", doubt: true }] }] }] };
  assert.deepEqual(editChord(doubtful, 0, 0, 0, {}).sections[0].lines[0].chords, [{ at: 0, name: "Em" }]);
  assert.equal(dropChord(song, 0, 0, 0).sections[0].lines[0].chords.length, 0);
});

test("copies a verse's chords over the same syllables of another", () => {
  assert.equal(sameBeat("todo duerme en derredor", 15, "oye humilde el fiel pastor"), 15);
  assert.equal(sameBeat("Noche de paz", 0, "Oye humilde"), 0);
  const copied = copyChords({ lines: [line("Noche de paz", [0, "C"], [9, "G"])] }, { kind: "verse", lines: [line("Coros de luz"), line("más")] });
  assert.deepEqual(copied.lines[0].chords, [{ at: 0, name: "C" }, { at: 9, name: "G" }]);
  assert.deepEqual(copied.lines[1].chords, []);
});

test("copied chords stay on their letter in the same words, and by their syllable in others", () => {
  assert.equal(sameBeat("Noche de paz, noche de amor,", 11, "Noche de paz, noche de amor,"), 11);
  assert.equal(sameBeat("Noche de paz, noche de amor,", 11, "Noche de luz, noche de amor,"), 11);
  assert.equal(sameBeat("todo duerme", 11, "oye humilde"), 11);
});

test("a chord goes over the start of the syllable, not into its word", () => {
  assert.equal(sameBeat("Una noche", 0, "luna clara"), 0, "a word that starts with a vowel over one that does not");
  assert.equal(sameBeat("la estrella", 5, "un castillo"), 6, "«tre» over «ti»: the s before closes the syllable before");
  const verse = { lines: [line("a la una y a las dos", [0, "C"], [2, "G"], [5, "Am"])] };
  const copied = copyChords(verse, { kind: "verse", lines: [line("sol")] }).lines[0].chords;
  assert.deepEqual(copied.map((chord) => chord.name), ["C", "G", "Am"], "none is lost in a shorter line");
});

test("a word deleted and written again keeps its chord", () => {
  let lines = [line("Noche de paz", [0, "C"], [9, "G"])];
  const type = (text) => { lines = reflow(lines, text); };
  for (const text of ["Noche de pa", "Noche de p", "Noche de ", "Noche de l", "Noche de lu", "Noche de luz"]) type(text);
  assert.deepEqual(lines[0].chords, [{ at: 0, name: "C" }, { at: 9, name: "G" }]);
  type("Una noche de luz");
  assert.deepEqual(lines[0].chords.map((chord) => chord.at), [4, 13], "what is written before a word pushes it");
});

test("joining lines loses no chord", () => {
  const over = (lines) => lines.map((one) => one.chords.map((chord) => `${chord.name}@${chord.at}`));
  assert.deepEqual(over(reflow([line("Noche", [5, "G7"]), line("de paz", [3, "C"])], "Noche de paz")), [["G7@5", "C@9"]]);
  assert.deepEqual(over(reflow([line("", [0, "C"], [0, "G"]), line("Noche", [0, "Am"])], "Noche")), [["C@0", "G@0", "Am@0"]]);
});

test("each line keeps its place on the photo, and what is typed counts the letters the server keeps", () => {
  const lines = [{ ...line("uno"), box: [0, 1, 2, 3, 4] }, { ...line("dos"), box: [0, 5, 6, 7, 8] }, { ...line("tres"), box: [0, 9, 9, 9, 9] }];
  assert.deepEqual(reflow(reflow(lines, "uno\nnuevo\ndos\ntres"), "uno\nnuevo\ndos\ntres!").map((one) => one.box?.[1]), [1, undefined, 5, 9]);
  assert.equal(cleanText("cafe\u0301\tcon \u{1F384}leche"), "café    con leche");
  assert.deepEqual(cleanText("a ".repeat(150).trim()).split("\n").map((one) => one.length), [199, 99]);
});

test("an empty line cuts a section in two", () => {
  const verse = { kind: "verse", lines: [line("uno", [0, "C"]), line(""), line(""), line("dos")] };
  assert.deepEqual(splitSection(verse).map((part) => part.lines.map((one) => one.text)), [["uno"], ["dos"]]);
  const whole = { kind: "verse", lines: [line("uno"), line("", [0, "C"]), line("dos")] };
  assert.deepEqual(splitSection(whole), [whole], "a line of chords alone is not empty");
});

test("doubts are found in order, and confirming one forgets what else it could be", () => {
  const song = { sections: [{ kind: "verse", lines: [{ text: "Paz", chords: [{ at: 0, name: "Am", doubt: true, alt: "A" }, { at: 2, name: "C" }] }] }] };
  assert.deepEqual(doubtsOf(song), [{ s: 0, l: 0, index: 0 }]);
  assert.deepEqual(editChord(song, 0, 0, 0, { name: "A" }).sections[0].lines[0].chords[0], { at: 0, name: "A" });
});

test("tells a line that is sung twice from its words", () => {
  for (const [written, text, again] of examples.again) {
    const [sung, found] = sungAgain(line(written, [written.length, "C"]));
    assert.deepEqual([sung.text, found, sung.chords[0].at], [text, again, text.length], written);
  }
});
