import assert from "node:assert/strict";
import { test } from "node:test";

const { find, pieces } = await import("../../atalaya/web/static/songbook/find.js");

const song = (title, ...lines) => ({ title, author: "", sections: [{ kind: "verse", lines: lines.map((text) => ({ text, chords: [] })) }] });
const songs = [
  song("Olentzero joan zaigu", "Olentzero joan zaigu", "mendira lanera"),
  song("L’estaca", "L'avi Siset em parlava", "de bon matí al portal"),
  song("Ojalá", "Ojalá que las hojas no te toquen el cuerpo"),
  song("La, la,la", "Yo canto a la mañana"),
  song("Agur Xiberua", "Sor lekhia ützirik gazte nintzalarik"),
  { title: "Mendian", author: "Benito Lertxundi", first: "Gau beltza" },
];
const titles = (query, numbered) => find(songs, query, numbered).map((one) => one.song.title);

test("a song is found by its title, its author, its words or its number", () => {
  assert.equal(titles("").length, 6);
  assert.deepEqual(titles("ojala"), ["Ojalá"]);
  assert.deepEqual(titles("mend"), ["Mendian", "Olentzero joan zaigu"], "the title first, then the lyrics");
  assert.deepEqual(titles("lertxundi"), ["Mendian"]);
  assert.deepEqual(titles("bon mati"), ["L’estaca"]);
  assert.equal(find(songs, "bon mati")[0].line, "de bon matí al portal");
  assert.deepEqual(titles("gau"), ["Mendian"], "one of which only the first words are known");
  assert.deepEqual(titles("3", true), ["Ojalá"]);
  assert.deepEqual(titles("3"), []);
  assert.deepEqual(titles("zzz"), []);
});

test("a letter wrong still finds it", () => {
  for (const query of ["olentzaro", "olentzeo", "olenttzero", "Olenzero"]) assert.deepEqual(titles(query), ["Olentzero joan zaigu"], query);
  assert.deepEqual(titles("lestaca"), ["L’estaca"]);
  assert.deepEqual(titles("lalala"), ["La, la,la"]);
  assert.deepEqual(titles("shiberua"), [], "two letters are too many");
});

test("what was looked for is marked", () => {
  assert.deepEqual(pieces("de bon matí", "mati bo"), [["de ", false], ["bo", true], ["n ", false], ["matí", true]]);
  assert.deepEqual(pieces("Ojalá", ""), [["Ojalá", false]]);
});
