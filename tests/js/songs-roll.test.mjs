import assert from "node:assert/strict";
import { test } from "node:test";

const { lasts } = await import("../../atalaya/web/static/js/songs-roll.js");

const song = (count, seconds) => ({ sections: [{ kind: "verse", lines: Array.from({ length: count }, () => ({ text: "la", chords: [] })) }], ...(seconds && { audio: { seconds } }) });

test("a song lasts what its recording does, if it can be of these words", () => {
  assert.equal(lasts(song(40, 200)), 200);
  assert.equal(lasts(song(40)), 180);
  assert.equal(lasts(song(40, 3600)), 180, "a concert");
  assert.equal(lasts(song(40, 20)), 180, "only a piece of it");
  assert.equal(lasts(song(2)), 45);
});
