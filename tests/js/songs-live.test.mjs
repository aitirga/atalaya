import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/songbook/model.js", import.meta.url), "utf8");
const { bassesOf, chordLabel, joinQuality, keyOf, layLine, lettersFor, moveChord, copyChords, shiftChord, shiftKey, shiftSong, splitQuality, swapChord, toggleTension, wayTo, wholeSection } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("a sheet for a capo goes to the tone the song sounds in", () => {
  const written = { capo: 3, sections: [{ kind: "verse", lines: [{ text: "Noche de paz", chords: [{ at: 0, name: "C" }, { at: 9, name: "Am7/G", doubt: true, alt: "Am" }] }] }] };
  const [first, second] = shiftSong(written, written.capo).sections[0].lines[0].chords;
  assert.deepEqual(first, { at: 0, name: "Eb" });
  assert.deepEqual(second, { at: 9, name: "Cm7/Bb", doubt: true, alt: "Cm" });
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

const song = (...names) => ({ sections: [{ kind: "verse", lines: [{ text: "", chords: names.map((name) => ({ at: 0, name })) }] }] });
const names = (one) => one.sections[0].lines[0].chords.map((chord) => chord.name).join(" ");

test("the key of a song is told from its chords", () => {
  assert.equal(keyOf(song("C", "G7", "C", "F", "C", "G7", "C")), "C");
  assert.equal(keyOf(song("D", "A7", "D", "G", "D", "A", "D")), "D");
  assert.equal(keyOf(song("G", "C", "D7", "G")), "G");
  assert.equal(keyOf(song("Am", "Dm", "E7", "Am")), "Am");
  assert.equal(keyOf(song("Em", "Am", "B7", "Em", "G", "D", "Em")), "Em");
  assert.equal(keyOf(song("Bb", "Eb", "F7", "Bb")), "Bb");
  assert.equal(keyOf(song("F#m", "Bm", "C#7", "F#m")), "F#m");
  assert.equal(keyOf(song("Dm7", "G7(b9,#11)", "Cmaj9")), "C");
  assert.equal(keyOf(song("C/E", "F", "G/F", "C")), "C");
  assert.equal(keyOf(song()), null);
  assert.equal(keyOf({ ...song("C", "G", "C"), key: "F" }), "F", "what somebody says goes first");
});

test("a song goes straight to another key, its chords written as they are there", () => {
  const to = (from, key) => shiftSong(from, wayTo(keyOf(from), key));
  const carol = song("C", "F", "G7", "Am", "E7/G#", "C");
  assert.equal(names(to(carol, "F")), "F Bb C7 Dm A7/C# F");
  assert.equal(names(to(carol, "E")), "E A B7 C#m G#7/B# E".replace("B#", "C"));
  assert.equal(names(to(carol, "Ab")), "Ab Db Eb7 Fm C7/E Ab");
  assert.equal(names(to(carol, "Db")), "Db Gb Ab7 Bbm F7/A Db");
  assert.equal(names(to(song("Am", "Dm", "E7", "Am"), "Cm")), "Cm Fm G7 Cm");
  for (const key of ["Db", "E", "F#", "Bb", "A"]) assert.equal(names(to(to(carol, key), "C")), names(carol), `there and back by ${key}`);
  assert.equal(wayTo("C", "A"), -3);
  assert.equal(wayTo("C", "F#"), 6);
  assert.equal(shiftKey("Am", 3), "Cm");
  assert.equal(lettersFor(song(), 3), null);
  assert.equal(shiftSong({ ...carol, key: "C" }, 2).key, "D");
  assert.equal(names(shiftSong(song("N.C.", "C"), 1)), "N.C. Db");
});

test("a chord is built a tension at a time", () => {
  const built = (...steps) => steps.reduce(toggleTension);
  assert.equal(built("7", "b9"), "7b9");
  assert.equal(built("7", "b9", "#11"), "7(b9,#11)");
  assert.equal(built("7", "9"), "9");
  assert.equal(built("7", "9", "#11"), "9#11");
  assert.equal(built("7", "9", "13"), "13(9)");
  assert.equal(built("maj7", "9"), "maj9");
  assert.equal(built("maj7", "#11"), "maj7#11");
  assert.equal(built("m7", "11"), "m11");
  assert.equal(built("6", "9"), "6/9");
  assert.equal(built("", "9"), "9");
  assert.equal(built("", "#5"), "aug");
  assert.equal(built("m7", "b5"), "m7b5");
  assert.equal(built("7alt", "b9"), "7b9");
  assert.equal(built("7sus4", "b9"), "7sus4b9");
  for (const base of ["7", "m7", "maj7", "7sus4", "6", "m6"]) {
    for (const one of ["b9", "9", "#9", "11", "#11", "b13", "13"]) {
      assert.equal(built(base, one, one), base, `${base} with ${one} and without it`);
      const twice = built(base, one, "b5");
      assert.ok(shiftChord(`C${twice}`, 2) === `D${twice}`, `C${twice} is a chord`);
      assert.deepEqual(splitQuality(twice).tensions.length, 2, twice);
    }
  }
  assert.deepEqual(splitQuality("add9"), { base: "", tensions: ["9"], added: true });
  assert.equal(joinQuality("m7b5", []), "m7b5");
  assert.deepEqual(bassesOf("E").slice(6, 9), ["F#", "G", "G#"]);
  assert.equal(bassesOf("F")[8], "Ab");
});

test("the player's own version has more chords, and only they see them", () => {
  const line = { text: "Noche de paz", chords: [{ at: 0, name: "C", or: "Am7" }, { at: 6, name: "G7", mine: true }, { at: 9, name: "Fmaj7" }] };
  const drawn = (how) => layLine(line, { measure: () => 0, ...how }).flatMap((unit) => unit.parts).filter((part) => part.chord !== null).map((part) => chordLabel(line.chords[part.chord], how));
  assert.deepEqual(drawn({ notation: "english" }), ["C", "FΔ"]);
  assert.deepEqual(drawn({ notation: "english", mine: true }), ["C (Am7)", "(G7)", "FΔ"]);
  const one = { sections: [{ kind: "verse", lines: [line, { text: "todo duerme", chords: [] }] }] };
  assert.equal(shiftSong(one, 2).sections[0].lines[0].chords[0].or, "Bm7");
  const [moved] = moveChord(one, { s: 0, l: 0, index: 0 }, { s: 0, l: 1, at: 5 });
  assert.deepEqual(moved.sections[0].lines[1].chords, [{ at: 5, name: "C", or: "Am7" }]);
  assert.equal(copyChords({ lines: [line] }, { kind: "verse", lines: [{ text: "Noche de luz", chords: [] }] }).lines[0].chords[1].mine, true);
});

test("chords without words change places", () => {
  const [swapped, there] = swapChord(song("C", "G", "Am"), 0, 0, 2, -1);
  assert.equal(names(swapped), "C Am G");
  assert.equal(there, 1);
  assert.equal(swapChord(song("C"), 0, 0, 0, 1)[1], 0);
});
