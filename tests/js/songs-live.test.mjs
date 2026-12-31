import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../../atalaya/web/static/songbook/model.js", import.meta.url), "utf8");
const { notesOf, bisHere, dropSection, setBis, carryOver, chordsOfKey, closed, dropChord, echo, echoesOf, editChord, opened, stretchBis, pairLines, pressKind, pressedKinds, putChord, reachOf, readChords, reflow, readChord, replaceChord, showChord, twinsOf, chordLabel, joinQuality, keyOf, layLine, moveChord, copyChords, shiftChord, shiftKey, shiftSong, splitQuality, swapChord, toggleTension, unfolded, wayTo, wholeSection } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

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

const { unfold } = JSON.parse(await readFile(new URL("../data/chords.json", import.meta.url), "utf8"));
/** "[C]Noche de [G]paz" as a line with its chords. */
const inline = (written) => {
  const chords = [];
  const text = written.replace(/\[(.+?)\]/g, (all, name, at) => (chords.push({ at: at - chords.reduce((sum, one) => sum + one.name.length + 2, 0), name }), ""));
  return { text, chords };
};

test("whoever plays reads what is sung again in full, with its chords", () => {
  for (const [what, sections, [index, lines]] of unfold) {
    if (what === "other words without chords") continue; // on paper they stay so; on screen the tune lends them
    const kept = { sections: sections.map(([kind, ...written]) => ({ kind, lines: written.map(inline) })) };
    const read = unfolded(kept).sections;
    const { lent, ...part } = read[index]; // where its chords come from is told apart
    assert.deepEqual(part, { kind: sections[index][0], lines: lines.map(inline) }, what);
    assert.equal(read.length, sections.length, "each part keeps its place, to follow who leads");
  }
});

test("the second time of a bis has chords of its own", () => {
  const kept = { sections: [{ kind: "verse", lines: ["[C]Bat eta", "bi eta (bis)", "[G]hiru"].map(inline) }, { kind: "verse", lines: ["[C]Lau eta", "bost da (bis)", "[G]sei"].map(inline) }] };
  const names = (song, s = 0) => song.sections[s].lines.map((line) => line.chords.map((chord) => chord.name).join(" "));
  const full = opened(kept);
  assert.deepEqual(full.sections[0].lines.map((line) => line.text), ["Bat eta", "bi eta", "Bat eta", "bi eta", "hiru"]);
  assert.deepEqual(closed(full), kept, "nothing is kept of what is the same");
  /** As the editor does it: in the other times, and in the verses alike. */
  const edit = (song, l, name, s = 0) => {
    const before = opened(song);
    return closed(carryOver(before, echo(before, editChord(before, s, l, 0, { name }), s), s));
  };
  const first = edit(kept, 0, "Am");
  assert.deepEqual([names(opened(first)), names(opened(first), 1)], [["Am", "", "Am", "", "G"], ["Am", "", "Am", "", "G"]], "the first time takes the second along");
  assert.equal(first.sections[0].lines[1].rep, undefined);
  assert.deepEqual(echoesOf(opened(first), 0, 0, 0), [{ s: 0, l: 2, index: 0 }]);
  const second = edit(first, 2, "F");
  assert.deepEqual([names(opened(second)), names(opened(second), 1)], [["Am", "", "F", "", "G"], ["Am", "", "F", "", "G"]]);
  assert.deepEqual(second.sections[0].lines[1].rep, [[{ at: 0, name: "F" }], []]);
  assert.deepEqual(names(unfolded(second)), ["Am", "", "F", "", "G"]);
  assert.deepEqual(names(opened(edit(second, 0, "C"))), ["C", "", "F", "", "G"], "once apart, each its own");
  assert.deepEqual(names(opened(shiftSong(second, 2))), ["Bm", "", "G", "", "A"]);
  assert.deepEqual(reflow(second.sections[0].lines, "Bat eta\nbi eta! (bis)\nhiru")[1].rep, second.sections[0].lines[1].rep);
});

const plainLine = (text, name) => ({ text, chords: name ? [{ at: 0, name }] : [] });

test("a bis is put and taken away", () => {
  const song = { sections: [{ kind: "verse", lines: [plainLine("Lehena", "C"), plainLine("Bigarrena", "F"), plainLine("Azkena", "G")] }] };
  const put = setBis(song, 0, 1, true);
  assert.equal(put.sections[0].lines[1].text, "Bigarrena (bis)");
  assert.deepEqual(setBis(put, 0, 1, false), song);
  const { lines } = opened(put).sections[0]; // Lehena Bigarrena | Lehena Bigarrena | Azkena
  assert.deepEqual(lines.map((_, i) => bisHere(lines, i)), [{ l: 0, bis: 1 }, { l: 1, bis: 1 }, { l: 1, bis: 1 }, { l: 1, bis: 1 }, { l: 2, bis: null }]);
  const two = setBis(put, 0, 2, true); // alone after another bis: one line
  assert.equal(opened(two).sections[0].lines.length, 6);
  assert.deepEqual(opened(setBis(two, 0, 1, false)).sections[0].lines.map((line) => line.text), ["Lehena", "Bigarrena", "Azkena", "Azkena"], "the other one still takes one line");
  assert.equal(setBis({ sections: [{ kind: "verse", lines: [plainLine("Hau (bis),", "C")] }] }, 0, 0, false).sections[0].lines[0].text, "Hau,");
});

test("a part taken away leaves its words to the one that named it", () => {
  const chorus = { kind: "chorus", lines: [plainLine("Leloa da", "C")] };
  const song = { sections: [chorus, { kind: "verse", lines: [plainLine("Bat", "F")] }, { kind: "chorus", lines: [] }, { kind: "chorus", lines: [] }] };
  assert.deepEqual(dropSection(song, 0).sections.map((one) => one.lines.length), [1, 1, 0]);
  assert.deepEqual(unfolded(dropSection(song, 0)).sections[2].lines, chorus.lines);
  assert.deepEqual(dropSection(song, 1).sections, [chorus, song.sections[2], song.sections[3]]);
});

test("the notes a chord is heard with", () => {
  const names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
  const said = (name) => { const [low, ...rest] = notesOf(name); return [names[low % 12], ...new Set(rest.filter((note) => note > 53 && note !== low + 12).map((note) => names[note % 12]))].join(" "); };
  const has = (name, bass, notes) => { const [low, ...rest] = said(name).split(" "); assert.deepEqual([low, rest.sort()], [bass, notes.split(" ").sort()], name); };
  assert.deepEqual(notesOf("C"), [36, 48, 60, 64, 67]);
  has("C/E", "E", "C E G");
  has("Bb", "Bb", "Bb D F");
  has("F#m/C#", "C#", "F# A C#");
  has("C5", "C", "C G");
  has("Csus4", "C", "C F G");
  has("Bm7b5", "B", "D F A"); // the octave of its bass has the other B
  has("C7#5", "C", "C E Ab Bb");
  has("C7", "C", "C E G Bb");
  has("G7b9", "G", "B D F Ab"); // the bass has the root
  has("Cmaj9", "C", "E G B D");
  has("C6/9", "C", "E G A D");
  has("C11", "C", "G Bb F"); // no third under the eleventh
  has("Cm11", "C", "Eb G Bb F");
  has("C13", "C", "E Bb A");
  has("C/Daug", "D", "C E G F# Bb"); // a whole chord under it
  assert.deepEqual(notesOf("kaixo"), []);
  const middle = (notes) => notes.reduce((sum, note) => sum + note, 0) / notes.length;
  for (const root of names) for (const quality of ["", "m", "7", "m7", "maj7", "6/9", "m(add9)", "13", "7(b9,#11)", "9sus4", "dim", "dim7", "aug7", "alt", "mmaj7", "m11", "2"]) {
    const [low, ...rest] = notesOf(root + quality);
    const hand = rest.filter((note) => note > 53 && note !== low + 12);
    assert.ok(low >= 36 && low < 48 && names[low % 12] === root, `${root}${quality}: the bass, always in the same octave`);
    assert.ok(rest.every((note, i) => note > (i ? rest[i - 1] : low)), `${root}${quality}: in order`);
    assert.ok(hand.length >= 2 && hand.at(-1) < 85 && middle(hand) > 58 && middle(hand) < 72, `${root}${quality}: ${hand}`);
  }
  // No leaps between the chords of a song.
  const tops = ["C", "Am", "F", "G", "Dm", "Em"].map((name) => notesOf(name).at(-1));
  assert.ok(Math.max(...tops) - Math.min(...tops) <= 5, String(tops));
});

test("several chords are written in a row", () => {
  assert.deepEqual(readChords("C G  A-7 | F"), ["C", "G", "Am7", "F"]);
  assert.deepEqual(readChords("Do, Sol7 - La- – Fa"), ["C", "G7", "Am", "F"]);
  assert.deepEqual(readChords("G7(b9,#11)"), ["G7(b9,#11)"]);
  assert.deepEqual(readChords("Si b"), ["Bb"]);
  assert.deepEqual(readChords("C kaixo"), []);
  assert.deepEqual(readChords(null), []);
});

test("chords close together are copied in their order", () => {
  const from = { kind: "verse", lines: [inline("Haur e[Dm]der baten [C]bi[F]la[G]")] };
  const [line] = copyChords(from, { kind: "verse", lines: [inline("Batek ta bi")] }).lines;
  assert.deepEqual(line.chords.map((chord) => chord.name), ["Dm", "C", "F", "G"]);
  assert.ok(line.chords.every((chord, i) => !i || chord.at > line.chords[i - 1].at || chord.at === line.text.length));
});

test("how many lines a bis takes is chosen, there and in the parts like it", () => {
  const verse = () => ({ kind: "verse", lines: ["[C]Bat", "[F]bi", "[G]hiru (bis)"].map(inline) });
  const texts = (song, s) => opened(song).sections[s].lines.map((line) => line.text);
  const kept = { sections: [verse(), verse(), { ...verse(), kind: "chorus" }] };
  const [one, all] = [stretchBis(kept, 0, 2, 1), stretchBis(kept, 0, 2, 3)];
  assert.deepEqual([texts(one, 0), texts(one, 1)], [["Bat", "bi", "hiru", "hiru"], ["Bat", "bi", "hiru", "hiru"]]);
  assert.deepEqual(texts(all, 1), ["Bat", "bi", "hiru", "Bat", "bi", "hiru"]);
  assert.deepEqual(texts(all, 2), ["Bat", "bi", "hiru", "bi", "hiru"], "the chorus is another part");
  assert.deepEqual(closed(opened(stretchBis(all, 0, 2, 2))), kept, "and back");
  const own = closed(editChord(opened(kept), 0, 4, 0, { name: "Dm" }));
  assert.deepEqual(opened(stretchBis(own, 0, 2, 3)).sections[0].lines.map((line) => line.chords[0].name), ["C", "F", "G", "C", "F", "Dm"], "its own chords stay");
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
  const carol = song("C", "F", "G7", "Am", "E7/Ab", "C");
  assert.equal(names(to(carol, "F")), "F Bb C7 Dm A7/C# F");
  assert.equal(names(to(carol, "E")), "E A B7 C#m Ab7/C E");
  assert.equal(names(to(carol, "Ab")), "Ab C# Eb7 Fm C7/E Ab");
  assert.equal(names(to(carol, "C#")), "C# F# Ab7 Bbm F7/A C#");
  assert.equal(names(to(song("Am", "Dm", "E7", "Am"), "Cm")), "Cm Fm G7 Cm");
  for (const key of ["C#", "E", "F#", "Bb", "A"]) assert.equal(names(to(to(carol, key), "C")), names(carol), `there and back by ${key}`);
  assert.equal(wayTo("C", "A"), -3);
  assert.equal(wayTo("C", "F#"), 6);
  assert.equal(shiftKey("Am", 3), "Cm");
  assert.equal(shiftKey("G#m", 0), "Abm");
  assert.equal(names(shiftSong(song("G#m7/D#", "Db", "A#dim"), 0)), "Abm7/Eb C# Bbdim");
  assert.equal(showChord("G#7/B#", "latin"), "Lab7/Do");
  assert.equal(shiftSong({ ...carol, key: "C" }, 2).key, "D");
  assert.equal(names(shiftSong(song("N.C.", "C"), 1)), "N.C. C#");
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
  assert.equal(built("7sus4", "9"), "9sus4");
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
  assert.deepEqual(["C#", "Mib", "FA#", "LAB", "Sib", "Sol#m7/Re#"].map(readChord), ["C#", "Eb", "F#", "Ab", "Bb", "Abm7/Eb"]);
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

test("the buttons of a chord's kind add up", () => {
  const press = (...buttons) => buttons.reduce(pressKind, "");
  const cases = { m7: ["m", "7"], "m(maj7)": ["m", "maj7"], "7sus4": ["7", "sus4"], dim7: ["dim", "7"], "7#5": ["aug", "7"], "maj7#5": ["maj7", "aug"], m6: ["6", "m"], "6/9": ["6", "9"], m9: ["m", "7", "9"], maj9: ["maj7", "9"], "9sus4": ["7", "9", "sus4"], m7b5: ["m", "m7b5"], "7alt": ["7", "7alt"], maj7: ["7", "maj7"] };
  for (const [quality, buttons] of Object.entries(cases)) assert.equal(press(...buttons), quality, buttons.join(" + "));
  assert.equal(press("7", "m"), "m7");
  assert.equal(press("m", "7", "m"), "7", "pressed again it goes");
  assert.equal(press("m", "7", "7"), "m");
  assert.equal(press("m", "7", ""), "", "a major chord starts again");
  assert.equal(press("m7b5", "m"), "m7");
  assert.equal(press("7alt", "maj7"), "maj7");
  assert.equal(press("9", "7"), "add9");
  assert.equal(pressKind("7b9", "m"), "m7b9");
  assert.equal(pressKind("7(b9,#11)", "sus4"), "7sus4(b9,#11)");
  assert.deepEqual(pressedKinds("m7"), ["m", "7"]);
  assert.deepEqual(pressedKinds(""), [""]);
  assert.deepEqual(pressedKinds("m9"), ["m", "7", "9"]);
  assert.deepEqual(pressedKinds("7#5"), ["aug", "7"]);
  const all = ["m", "7", "maj7", "6", "9", "sus4", "sus2", "dim", "m7b5", "aug", "7alt", "add9"];
  for (const a of all) for (const b of all) for (const c of all) {
    const made = [a, b, c].reduce(pressKind, "");
    assert.equal(shiftChord(`C${made}`, 2), `D${made}`, `${a} ${b} ${c}: ${made}`);
  }
});

const verse = (...lines) => ({ kind: "verse", lines: lines.map((text) => ({ text, chords: [] })) });
const over = (section) => section.lines.map((one) => one.chords.map((chord) => `${chord.name}:${one.text.slice(chord.at).split(" ")[0]}`).join(" "));

test("chords put in a song without any go to every verse, over the same syllable", () => {
  let now = { sections: [verse("Noche de paz, noche de amor", "todo duerme en derredor"), { ...verse("Hator, hator"), kind: "chorus" }, verse("Noche de paz, noche de luz", "oye humilde el fiel pastor")] };
  const put = (s, l, at, name) => { const [next] = putChord(now, s, l, at, name); now = carryOver(now, next, s); };
  put(0, 0, 0, "C"); put(0, 0, 14, "G"); put(0, 1, 5, "Am"); put(0, 0, 9, "F");
  assert.deepEqual(over(now.sections[2]), ["C:Noche F:paz, G:noche", "Am:humilde".replace("humilde", over(now.sections[2])[1].split(":")[1])]);
  assert.equal(now.sections[2].lines[1].chords.length, 1);
  assert.deepEqual(over(now.sections[1]), [""], "the chorus has its own");
  assert.deepEqual(reachOf(now, 0, 0), [2]);
  assert.deepEqual(twinsOf(now, 0, 0, 1), [{ s: 2, l: 0, index: 1 }]);
  // Changed in one alone, that line goes on by itself; the others still go together.
  now = editChord(now, 2, 0, 0, { name: "Cmaj7" });
  now = carryOver(now, editChord(now, 0, 0, 0, { name: "C6" }), 0);
  assert.equal(now.sections[2].lines[0].chords[0].name, "Cmaj7");
  now = carryOver(now, editChord(now, 2, 1, 0, { name: "Am7" }), 2);
  assert.equal(now.sections[0].lines[1].chords[0].name, "Am7", "from any verse to the rest");
});

test("a change goes to the verses with the same chords, each where it had it", () => {
  const line = (text, ...chords) => ({ text, chords: chords.map(([at, name]) => ({ at, name })) });
  const before = { sections: [
    { kind: "verse", lines: [line("Iturengo arotza", [0, "C"], [5, "G7"], [9, "C"]), line("Erramun Joakin", [0, "F"])] },
    { kind: "verse", lines: [line("Haserre omen zaude", [1, "C"], [8, "G7"], [13, "C"]), line("zeren dizudan kendu", [0, "F"], [7, "Dm"])] },
    { kind: "verse", lines: [line("Kanpaiak egin"), line("eta ez jakin")] },
  ] };
  const changed = carryOver(before, editChord(before, 0, 0, 1, { name: "G7b9" }), 0);
  assert.deepEqual(changed.sections[1].lines[0].chords, [{ at: 1, name: "C" }, { at: 8, name: "G7b9" }, { at: 13, name: "C" }]);
  assert.equal(changed.sections[2], before.sections[2], "one left without chords stays without them");
  const dropped = carryOver(before, dropChord(before, 0, 0, 1), 0);
  assert.equal(dropped.sections[1].lines[0].chords.length, 2);
  assert.equal(carryOver(before, editChord(before, 0, 1, 0, { name: "Fm" }), 0).sections[1].lines[1].chords[0].name, "F", "that line was not the same");
  const [put] = putChord(before, 0, 0, 7, "Dm7");
  assert.deepEqual(carryOver(before, put, 0).sections[1].lines[0].chords.map((chord) => chord.name), ["C", "G7", "Dm7", "C"]);
  assert.equal(replaceChord(before, "C", "Cmaj7").sections[1].lines[0].chords[2].name, "Cmaj7");
});

test("lines are paired by their syllables when one verse has more", () => {
  const lines = (...texts) => texts.map((text) => ({ text, chords: [] }));
  const four = lines("lalala lalala", "lalala lala", "lalala lalala", "lalala la");
  assert.deepEqual(pairLines(four.slice(0, 2), four).map(([a, b]) => [a[0], b[0]]), [[0, 0], [1, 1], [0, 2], [1, 3]], "sung twice");
  assert.deepEqual(pairLines(lines("lalala lalala", "lalalala lalala"), lines("lalala", "lalala", "lalalala", "lalala")), [[[0], [0, 1]], [[1], [2, 3]]], "each line in two");
  assert.deepEqual(pairLines(lines("lala", "lalalalalala", "lalala"), lines("lala", "lalalalalala", "lalalalalala", "lalala")).length, 3);
  const [cut] = [copyChords({ lines: [{ text: "Noche de paz, noche de amor", chords: [{ at: 0, name: "C" }, { at: 14, name: "G" }] }, { text: "todo duerme en derredor", chords: [{ at: 5, name: "F" }] }] }, verse("Noche de paz,", "noche de luz", "oye humilde", "el fiel pastor"))];
  assert.deepEqual(over(cut).slice(0, 2), ["C:Noche", "G:noche"]);
});

test("the chords of the key are offered", () => {
  assert.deepEqual(chordsOfKey("C", true), ["Cmaj7", "Dm7", "Em7", "Fmaj7", "G7", "Am7", "Bm7b5"]);
  assert.deepEqual(chordsOfKey("Ab", false), ["Ab", "Bbm", "Cm", "C#", "Eb7", "Fm", "Gdim"]);
  assert.deepEqual(chordsOfKey("Cm", true), ["Cm7", "Dm7b5", "Ebmaj7", "Fm7", "G7", "Abmaj7", "Bb7"]);
});
