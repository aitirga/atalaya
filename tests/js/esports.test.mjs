import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/esports-streams.js", import.meta.url), "utf8");
const { streamChoices, tournamentMatches, youtubeChannel } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("a live channel resolves to each playable video, with no duplicate shortcuts", () => {
  const streams = ["abcdefghijk", "12345678901"].map((id) => ({
    channel: "@LEC", platform: "youtube", live: true, url: "https://www.youtube.com/watch?v=" + id,
  }));
  const choices = streamChoices([
    { url: "https://twitch.tv/lec" },
    { url: "https://youtube.com/@lec/live", language: "en" },
    { url: "https://youtu.be/abcdefghijk" },
  ], streams);
  assert.deepEqual(choices.map((s) => s.url), [...streams.map((s) => s.url), "https://twitch.tv/lec"]);
  assert.equal(choices[1].language, "en");
  assert.equal(choices[1].variantNumber, "#2");
  assert.equal(choices[2].live, false);
});

test("a previous live badge expires and other channels do not replace the chosen one", () => {
  const [choice] = streamChoices([{ url: "https://twitch.tv/les", live: true }],
    [{ platform: "twitch", url: "https://twitch.tv/lec", live: true }]);
  assert.equal(choice.live, false);
  assert.equal(choice.url, "https://twitch.tv/les");
});

test("local search combines title, place and stage ignoring accents", () => {
  const item = { name: "Rápidas", place: "Doha", stage: "Final" };
  assert.ok(tournamentMatches(item, "DOHA rapidas final"));
  assert.ok(!tournamentMatches(item, "Doha blitz"));
});

test("resolve YouTube channels without intercepting videos or other hosts", () => {
  assert.equal(youtubeChannel("https://www.youtube.com/@chess/live?hl=es"), "@chess");
  assert.equal(youtubeChannel("https://m.youtube.com/@ChesscomES/streams"), "@ChesscomES");
  assert.equal(youtubeChannel("https://youtube.com/channel/UC5kS0l76kC0xOzMPtOmSFGw"), "channel/UC5kS0l76kC0xOzMPtOmSFGw");
  for (const url of ["https://youtube.com/live/abcdefghijk", "https://youtube.com.evil.test/@chess", "https://youtu.be/abcdefghijk", "not a link"])
    assert.equal(youtubeChannel(url), null);
});
