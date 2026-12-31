import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/songbook/model.js", import.meta.url), "utf8");
const { bisEverywhere, closed, opened, reflow, sameParts, setBis, spelledIn, stretchBis, tidyPart, timesBis, writeSame } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

const line = (text, ...chords) => ({ text, chords: chords.map(([at, name]) => ({ at, name })) });
const part = (kind, ...lines) => ({ kind, lines: lines.map((one) => (typeof one === "string" ? line(one) : one)) });
const song = (...sections) => ({ sections });
const words = (lines) => lines.map((one) => one.text);

/** What is written in part `s`, a text after another, as somebody types it. */
function write(from, s, ...texts) {
  let lines = from.sections[s].lines;
  let twins = sameParts(from, s).map((twin) => ({ ...twin, lines: from.sections[twin.s].lines }));
  for (const text of texts) {
    const after = reflow(lines, text);
    twins = writeSame(lines, after, twins);
    lines = after;
  }
  return Object.fromEntries(twins.map((twin) => [twin.s, twin]));
}

test("the same chorus is found whatever its accents, capitals and commas", () => {
  const kept = song(part("chorus", "Gora, gora!", "Etxera goaz"), part("verse", "Bat"), part("chorus", "gora gora", "ETXERA GOAZ..."), part("chorus", "Beste bat"), part("chorus"));
  assert.deepEqual(sameParts(kept, 0), [{ s: 2, to: [0, 1] }]);
  assert.deepEqual(sameParts(kept, 1), []);
  assert.deepEqual(sameParts(kept, 4), [], "one that is only named follows the other by itself");
});

test("a chorus can share only some lines, a verse has to be the same whole", () => {
  const lines = [["Gora gora", "Etxera goaz"], ["Gora gora", "Mendira goaz"]];
  assert.deepEqual(sameParts(song(part("chorus", ...lines[0]), part("chorus", ...lines[1])), 0), [{ s: 1, to: [0, null] }]);
  assert.deepEqual(sameParts(song(part("verse", ...lines[0]), part("verse", ...lines[1])), 0), []);
  assert.deepEqual(sameParts(song(part("bridge", ...lines[0]), part("bridge", ...lines[0])), 0), [{ s: 1, to: [0, 1] }]);
  assert.deepEqual(sameParts(song(part("verse", ...lines[0]), part("chorus", ...lines[0])), 0), []);
  assert.deepEqual(sameParts(song(part("verse", ""), part("verse", "")), 0), [], "two empty ones say nothing");
});

test("what is written goes to the same line of the others, under their own chords", () => {
  const kept = song(part("chorus", line("Gora gora", [5, "C"]), "Etxera goaz"), part("chorus", line("Gora, gora!", [6, "G"]), line("Etxera goaz", [7, "Am"])));
  const twin = write(kept, 0, "Gora gora beti\nEtxera goaz")[1];
  assert.deepEqual(words(twin.lines), ["Gora gora beti", "Etxera goaz"]);
  assert.deepEqual(twin.lines[1].chords, [{ at: 7, name: "Am" }]);
  assert.equal(twin.lines[0].chords[0].name, "G");
});

test("typing something that is by chance in the other one does not tie them", () => {
  const kept = song(part("chorus", "Gora gora", "Etxera goazen"), part("chorus", "Gora gora", "Etxera goaz"));
  const twin = write(kept, 0, "Gora gora\nEtxera goaz", "Gora gora\nEtxera go", "Gora gora\nEtxera gogoz")[1];
  assert.deepEqual(words(twin.lines), ["Gora gora", "Etxera goaz"]);
  assert.deepEqual(twin.to, [0, null]);
});

test("lines cut, joined, added and taken out go too", () => {
  const same = ["Bat bi", "Hiru", "Lau"];
  const kept = song(part("chorus", ...same), part("chorus", line("Bat bi", [4, "F"]), "Hiru", "Lau"));
  const after = (...texts) => write(kept, 0, ...texts)[1];
  const cut = after("Bat\nbi\nHiru\nLau");
  assert.deepEqual(words(cut.lines), ["Bat", "bi", "Hiru", "Lau"]);
  assert.deepEqual(cut.to, [0, 1, 2, 3]);
  assert.deepEqual(cut.lines[1].chords, [{ at: 0, name: "F" }]);
  assert.deepEqual(words(after("Bat biHiru\nLau").lines), ["Bat biHiru", "Lau"]);
  assert.deepEqual(words(after("Bat bi\nLau").lines), ["Bat bi", "Lau"]);
  assert.deepEqual(words(after("Bat bi\nHiru\nLau\n", "Bat bi\nHiru\nLau\nBost").lines), ["Bat bi", "Hiru", "Lau", "Bost"]);
  assert.deepEqual(words(after("\nBat bi\nHiru\nLau", "Zero\nBat bi\nHiru\nLau").lines), ["Zero", "Bat bi", "Hiru", "Lau"]);
});

test("a line that is not the same stays, and those after it are still tied", () => {
  const kept = song(part("chorus", "Bat", "Bi", "Hiru"), part("chorus", "Bat", "Beste bat", "Hiru"));
  const twin = write(kept, 0, "Bat\nBi eta erdi\nHiru", "Bat\nBi\neta erdi\nHiru", "Bat\nBi\neta erdi\nHiru lau")[1];
  assert.deepEqual(words(twin.lines), ["Bat", "Beste bat", "Hiru lau"]);
});

test("when it ends an empty line has made two verses, and the ones at its ends are gone", () => {
  const tidied = (kept, s) => tidyPart(kept, s)?.map((one) => words(one.lines)) ?? null;
  assert.deepEqual(tidied(song(part("verse", "Bat", "", "Bi", "")), 0), [["Bat"], ["Bi"]]);
  assert.deepEqual(tidied(song(part("verse", "", "Bat", "Bi", "", "")), 0), [["Bat", "Bi"]]);
  assert.equal(tidied(song(part("verse", "Bat", "Bi")), 0), null);
  assert.equal(tidied(song(part("verse", line("", [0, "C"]), "Bi")), 0), null);
  assert.deepEqual(tidied(song(part("chorus", "Gora"), part("chorus", "")), 1), [[]]);
  assert.equal(tidied(song(part("chorus", "")), 0), null);
});

test("a chord told by its keys is written as the song would", () => {
  const inKey = (key, ...chords) => ({ key, sections: [{ kind: "verse", lines: [{ text: "Bat", chords: chords.map((name, at) => ({ at, name })) }] }] });
  const spell = (key, name, ...chords) => spelledIn(inKey(key, ...chords), name);
  assert.equal(spell("E", "Ab"), "G#");
  assert.equal(spell("E", "E/Ab"), "E/G#");
  assert.equal(spell("Db", "F#"), "Gb");
  assert.equal(spell("C", "C#dim"), "C#dim");
  assert.equal(spell("C", "C#"), "Db");
  assert.equal(spell("C", "F#m7b5"), "F#m7b5");
  assert.equal(spell("C", "D/F#"), "D/F#");
  assert.equal(spell("Fm", "Ab7"), "Ab7");
  assert.equal(spell("C", "Eb7", "D#"), "D#7");
  assert.equal(spelledIn({ sections: [] }, "Bb7"), "Bb7");
});

test("a «bis» is sung more times or fewer, and what it does goes to the equal choruses", () => {
  const line = (text, ...names) => ({ text, chords: names.map((name, at) => ({ at, name })) });
  const chorus = () => ({ kind: "chorus", lines: [line("Bat eta", "C"), line("bi eta (bis)", "G")] });
  const song = { sections: [chorus(), { kind: "verse", lines: [line("beste bat (bis)", "F")] }, chorus()] };
  const texts = (made) => made.sections.map((part) => part.lines.at(-1).text);
  const three = bisEverywhere(song, 0, 1, (now, s, l) => timesBis(now, s, l, 3));
  assert.deepEqual(texts(three), ["bi eta (x3)", "beste bat (bis)", "bi eta (x3)"]);
  assert.equal(opened(three).sections[0].lines.length, 6);
  assert.deepEqual(closed(opened(three)), three);
  assert.deepEqual(texts(bisEverywhere(three, 0, 1, (now, s, l) => timesBis(now, s, l, 2))), texts(song));
  assert.deepEqual(texts(bisEverywhere(song, 2, 1, (now, s, l) => setBis(now, s, l, false))), ["bi eta", "beste bat (bis)", "bi eta"]);
  const apart = stretchBis(song, 0, 1, 1); // its own chords the second time, kept for the third
  assert.deepEqual(timesBis(apart, 0, 1, 3).sections[0].lines[1].rep, [apart.sections[0].lines[1].rep[0], apart.sections[0].lines[1].rep[0]]);
});
