import assert from "node:assert/strict";
import { test } from "node:test";
import { onlyIn } from "../../atalaya/web/static/js/views/songs-twins.js";

const part = (...lines) => ({ kind: "verse", lines: lines.map((text) => ({ text, chords: [] })) });

test("of a song that is here twice, only what the other really has not is told, whatever its spelling", () => {
  const full = { sections: [part("Itturengo arotza, Erramun Joakin,", "haserre omen zaude zeren degun jakin."), part("Santuak urtu eta kanpaiak egin")] };
  const other = { sections: [part("Iturengo arotza Erramun Joakin", "asarre omen zaude zeren degun jakin (bis)"), part("Beste bertso bat dago hemen idatzita"), part("la")] };
  assert.deepEqual(onlyIn(other, full), [other.sections[1]]);
  assert.deepEqual(onlyIn(full, full), []);
});
