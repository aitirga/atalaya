// A bertso session as one timeline (atalaya/web/static/js/bertso.js) and its link (embed.js).

import assert from "node:assert/strict";
import { test } from "node:test";
import { exercises, locate, phaseAt, phasesShown, sessionAt, singersLine, spans, totalOf, verseMarks } from "../../atalaya/web/static/js/bertso.js";
import { embedOf, linkOf } from "../../atalaya/web/static/js/embed.js";

const clips = [
  { start: 0, seconds: 70 },
  { start: 70, seconds: 95 },
  { start: 165, seconds: 300 },
];

test("a moment of the session is a clip and a moment inside it", () => {
  assert.equal(totalOf(clips), 465);
  assert.deepEqual(locate(clips, 0), { index: 0, offset: 0 });
  assert.deepEqual(locate(clips, 69.5), { index: 0, offset: 69.5 });
  assert.deepEqual(locate(clips, 70), { index: 1, offset: 0 });
  assert.deepEqual(locate(clips, 200), { index: 2, offset: 35 });
  assert.deepEqual(locate(clips, -5), { index: 0, offset: 0 });
  assert.deepEqual(locate(clips, 9999), { index: 2, offset: 300 }); // past the end: the end
  assert.deepEqual(locate([], 10), { index: 0, offset: 0 });
  assert.equal(sessionAt(clips, 2, 35), 200);
});

const phases = [
  { start: 0, end: 70, kind: "agurra", label: "Hasierako agurra", singers: ["Xabat Illarregi"], safe: true, verses: [] },
  { start: 70, end: 165, kind: "agurra", label: "Hasierako agurra", singers: ["Saioa Alkaiza"], safe: true, verses: [] },
  {
    start: 165,
    end: 400,
    kind: "binaka",
    label: "Zortziko handia",
    meter: "zortziko handia",
    singers: ["Amets Arzallus", "Gorka Pagonabarraga"],
    safe: true,
    verses: [{ start: 170, end: 200, singer: "Amets Arzallus" }, { start: 205, end: 235, singer: "Gorka Pagonabarraga" }],
  },
  { start: 400, end: 465, kind: "scoring", label: "Puntuazioak", singers: [], safe: false, verses: [] },
];

test("the phases group by exercise, and the scoring waits for spoilers", () => {
  assert.equal(phaseAt(phases, 100), 1);
  assert.equal(phaseAt(phases, -1), -1);
  assert.equal(phasesShown(phases, true).length, 3);
  assert.equal(phasesShown(phases, false).length, 4);
  const groups = exercises(phasesShown(phases, true));
  assert.deepEqual(groups.map((group) => [group.label, group.phases.length, group.end]), [["Hasierako agurra", 2, 165], ["Zortziko handia", 1, 400]]);
  assert.equal(groups[1].meter, null); // the label says it already
  const ai = exercises([
    { start: 0, kind: "agurra", label: "Agurra · Nerea Elustondo", meter: null },
    { start: 85, kind: "agurra", label: "Agurra · Oihana Iguaran", meter: null },
    { start: 263, kind: "binaka", label: "Binaka · Hamarreko txikia", meter: "Hamarreko txikia" },
    { start: 587, kind: "binaka", label: "Binaka · Hamarreko txikia", meter: "Hamarreko txikia" },
    { start: 1203, kind: "binaka", label: "Binaka · Zortziko handia", meter: "Zortziko handia" },
  ]);
  assert.deepEqual(ai.map((group) => [group.label, group.meter, group.phases.length]), [["Agurra", null, 2], ["Binaka", "Hamarreko txikia", 2], ["Binaka", "Zortziko handia", 1]]);
  assert.deepEqual(verseMarks(phases[2]), [{ at: 170, n: 1, singer: "Amets Arzallus" }, { at: 205, n: 2, singer: "Gorka Pagonabarraga" }]);
  const placed = spans(phases, 465);
  assert.equal(placed[0].left, 0);
  assert.ok(Math.abs(placed[2].width - 235 / 465) < 1e-9);
  assert.equal(singersLine(["Amets Arzallus", "Gorka Pagonabarraga"]), "Arzallus, Pagonabarraga");
  assert.equal(singersLine(["A B", "C D", "E F", "G H"]), "B, D, F…");
});

test("a bertsoa.eus session is played here, its moment kept", () => {
  assert.deepEqual(linkOf("https://bertsoa.eus/saioak/2026-12-05-bilbo?t=120s"), { site: "bertso", video: "2026-12-05-bilbo", at: 120 });
  assert.equal(linkOf("https://bertsoa.eus/bertsoak/27385-hasierako-agurra"), null);
  assert.equal(linkOf("https://bertsoa.eus/saioak/a/b"), null);
  const page = new URL("http://192.168.1.10:8099/");
  assert.deepEqual(embedOf("https://www.bertsoa.eus/saioak/2026-12-05-bilbo", { page, at: 300 }), { site: "bertso", video: "2026-12-05-bilbo", live: false, start: 300, src: null });
});
