import assert from "node:assert/strict";
import { inOrder } from "../../atalaya/web/static/js/esports-streams.js";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/esports-streams.js", import.meta.url), "utf8");
const { agendaStream, streamChoices, tournamentMatches, youtubeChannel } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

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

test("future schedule prefers the announced video and never resolves a YouTube channel to today's live feed", () => {
  const channel = "https://youtube.com/@lec";
  const video = "https://youtu.be/abcdefghijk";
  const streams = [{ platform: "youtube", live: true, channel: "@lec", url: "https://youtu.be/12345678901" }];
  assert.equal(agendaStream({ streams: [{ url: channel }, { url: video }] }, streams, false).url, video);
  assert.equal(agendaStream({ channel }, streams, false).url, "https://www.youtube.com/@lec/streams");
  assert.equal(agendaStream({ channel }, streams, true).url, streams[0].url);
  assert.equal(agendaStream({}, streams, true), null);
});

test("schedule respects multiple live channels, an explicit video and the absence of a match", () => {
  const channel = "https://youtube.com/@lec";
  const streams = ["abcdefghijk", "12345678901"].map((id) => ({
    channel: "@lec", platform: "youtube", live: true, url: "https://www.youtube.com/watch?v=" + id,
  }));
  const match = { streams: [{ url: "https://youtube.com/@other" }, { url: channel }] };
  assert.equal(agendaStream(match, streams, true).url, channel);
  match.streams.push({url: streams[1].url});
  assert.equal(agendaStream(match, streams, true).url, streams[1].url);
  const twitch = { channel: "https://twitch.tv/lec" };
  assert.equal(agendaStream(twitch, streams, true).url, twitch.channel);
});

test("media results keep live broadcasts first and only one card per playback URL", async () => {
  const code = readFileSync(new URL("../../atalaya/web/static/js/content-results.js", import.meta.url), "utf8");
  const { mediaResults } = await import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
  const kick = { url: "https://kick.com/zonagemelosoficial", live: true };
  const vod = { url: "https://www.youtube.com/watch?v=abcdefghijk" };
  assert.deepEqual(mediaResults([vod, kick], [{ ...kick, viewers: 2 }, {}]), [kick, vod]);
});

test("championships go by date, by what this house wants or by how big they are, what was searched always first", () => {
  const row = (id, status, end, priority, importance) => ({ id, status, start: end, end, priority, importance });
  const rows = [row("old", "over", "2026-01-01", 30, 300), row("next", "soon", "2027-01-05", 90, 200), row("on", "live", "2026-12-30", 80, 100), row("late", "over", "2026-11-01", 30, 300)];
  const ids = (order, hits) => inOrder(rows, order, hits).map((one) => one.id).join(" ");
  assert.equal(ids(), "on next late old");
  assert.equal(ids("priority"), "next on late old");
  assert.equal(ids("importance"), "late old next on");
  assert.equal(ids("importance", ["on"]), "on late old next");
  assert.equal(rows[0].id, "old");
});
