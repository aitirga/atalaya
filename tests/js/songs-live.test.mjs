import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/songbook/model.js", import.meta.url), "utf8");
const { shiftSong, wholeSection } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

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
