// What the channels' views read of each episode (episodes-model.js), and the episode a link plays
// (embed.js). Run with `node --test tests/js`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// Loaded from their text, so Node needs no package.json to know they are modules.
const load = (path) => import(`data:text/javascript;base64,${Buffer.from(readFileSync(new URL(path, import.meta.url), "utf8")).toString("base64")}`);
const model = await load("../../atalaya/web/static/js/episodes-model.js");
const { episodeOf } = await load("../../atalaya/web/static/js/embed.js");

const NOW = Date.UTC(2026, 11, 13, 20, 0, 0);
const at = (hoursAgo) => Math.floor(NOW / 1000 - hoursAgo * 3600);

test("a length as a clock", () => {
  assert.equal(model.clock(8105), "2:15:05");
  assert.equal(model.clock(754), "12:34");
  assert.equal(model.clock(45), "0:45");
  assert.equal(model.clock(3600), "1:00:00");
  assert.equal(model.clock(null), "0:00");
});

test("how long a live stream has been on", () => {
  assert.deepEqual(model.since(at(1 + 20 / 60), NOW), { hours: 1, minutes: 20 });
  assert.deepEqual(model.since(at(0.5), NOW), { hours: 0, minutes: 30 });
  assert.equal(model.since(null, NOW), null);
});

test("the ids episodes.py keeps a place for, and the one a link plays", () => {
  assert.ok(model.isEpisodeId("yt:aqz-KE-bpKQ"));
  assert.ok(model.isEpisodeId("tv:2345678901"));
  assert.ok(model.isEpisodeId("demo:yt:UCsXVk37bltHxD1rDPwtNM8Q:v0"));
  assert.ok(!model.isEpisodeId("tw:gothamchess"));
  assert.ok(!model.isEpisodeId("yt:<script>"));
  assert.equal(episodeOf("https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=90s"), "yt:aqz-KE-bpKQ");
  assert.equal(episodeOf("https://youtu.be/aqz-KE-bpKQ"), "yt:aqz-KE-bpKQ");
  assert.equal(episodeOf("https://www.twitch.tv/videos/2345678901?t=1h0m5s"), "tv:2345678901");
  assert.equal(episodeOf("https://www.twitch.tv/gothamchess"), null);
  assert.equal(episodeOf("https://example.org/"), null);
  assert.equal(model.episodeLink("yt:aqz-KE-bpKQ"), "https://www.youtube.com/watch?v=aqz-KE-bpKQ");
  assert.equal(model.episodeLink("tv:2345678901"), "https://www.twitch.tv/videos/2345678901");
  assert.equal(model.episodeLink("demo:yt:x:v0"), null);
});

test("an item's state: what the server said last over what the feed brought", () => {
  const item = { id: "yt:aqz-KE-bpKQ", seconds: 1000, progress: { at: 300, length: 1000, done: false }, seen: false, rating: 0 };
  const half = model.stateOf(item);
  assert.equal(half.started, true);
  assert.equal(half.seen, false);
  assert.equal(half.fraction, 0.3);
  const told = model.stateOf(item, { [item.id]: { progress: { at: 950, length: 1000, done: false }, seen: false, rating: -1 } });
  assert.equal(told.done, true); // past 92 %
  assert.equal(told.seen, false); // somebody watched it to the end; this person has not
  assert.equal(model.stateOf(item, { [item.id]: { seen: true } }).seen, true);
  assert.equal(told.fraction, null);
  assert.equal(told.rating, -1);
  const glanced = model.stateOf({ id: "yt:aqz-KE-bpKQ", progress: { at: 8, length: 1000 } });
  assert.equal(glanced.started, false);
  assert.equal(model.stateOf({ id: "tv:1", seconds: 7200 }).length, 7200);
});

test("a channel's earlier episodes, filtered, and the unseen first", () => {
  const items = [
    { id: "tv:1", kind: "stream", start: at(48) },
    { id: "yt:aaaaaaaaaaa", kind: "video", start: at(2) },
    { id: "yt:bbbbbbbbbbb", kind: "video", start: at(30) },
  ];
  const states = { "yt:aaaaaaaaaaa": { seen: true } };
  assert.deepEqual(model.filterEpisodes(items, "streams").map((one) => one.id), ["tv:1"]);
  assert.deepEqual(model.filterEpisodes(items, "videos").map((one) => one.id), ["yt:aaaaaaaaaaa", "yt:bbbbbbbbbbb"]);
  assert.deepEqual(model.filterEpisodes(items, "unseen", states).map((one) => one.id), ["tv:1", "yt:bbbbbbbbbbb"]);
  assert.equal(model.filterEpisodes(items, "all").length, 3);
  assert.deepEqual(model.unseenFirst(items, states).map((one) => one.id), ["yt:bbbbbbbbbbb", "tv:1", "yt:aaaaaaaaaaa"]);
  assert.deepEqual(model.uniqueById([items[0]], [items[0], items[1]]).map((one) => one.id), ["tv:1", "yt:aaaaaaaaaaa"]);
});

test("why something is offered: the one reason worth saying", () => {
  assert.deepEqual(model.reasonOf(["live", "continue", "mine"]), { key: "continue", value: null });
  assert.deepEqual(model.reasonOf(["mine", "stars:5"]), { key: "stars", value: 5 });
  assert.deepEqual(model.reasonOf(["stars:2", "topic:Ajedrez"]), { key: "topic", value: "Ajedrez" });
  assert.deepEqual(model.reasonOf(["fresh"]), { key: "fresh", value: null });
  assert.equal(model.reasonOf([]), null);
  assert.equal(model.reasonOf(undefined), null);
});

test("what a channel is doing: live, next, or when it was last on", () => {
  const live = model.channelStatus({ live: 1 }, [{ started: at(1.5) }, { started: at(0.5) }], NOW);
  assert.equal(live.kind, "live");
  assert.equal(live.started, at(1.5));
  assert.deepEqual(model.channelStatus({ live: 0, next: { start: at(-2), title: "Torneo" }, last: { start: at(30) } }, [], NOW), { kind: "next", start: at(-2), title: "Torneo" });
  assert.equal(model.channelStatus({ live: 0, next: { start: at(3) }, last: { start: at(30) } }, [], NOW).kind, "last"); // that «next» was hours ago
  assert.equal(model.channelStatus({ live: 0, next: null, last: null }, [], NOW), null);
  assert.equal(model.channelStatus(undefined, [], NOW), null);
});

test("how many of a channel's items are new to this person", () => {
  const items = [
    { id: "yt:aaaaaaaaaaa", kind: "video" },
    { id: "yt:bbbbbbbbbbb", kind: "video", seen: true },
    { id: "yt:ccccccccccc", kind: "live", live: true },
  ];
  assert.equal(model.unseenCount(items, { new: 2 }), 1);
  assert.equal(model.unseenCount(items, { new: 5 }), 4); // three only counted by the server
  assert.equal(model.unseenCount(items, { new: 2 }, { "yt:aaaaaaaaaaa": { seen: true } }), 0);
});

test("what was left half watched, newest first, joined with what the page holds", () => {
  const progress = {
    "yt:aaaaaaaaaaa": { at: 300, length: 1000, when: 10, done: false },
    "yt:bbbbbbbbbbb": { at: 400, length: 1000, when: 20, done: false },
    "yt:ccccccccccc": { at: 990, length: 1000, when: 30, done: true },
    "yt:ddddddddddd": { at: 5, length: 1000, when: 40, done: false },
    "yt:eeeeeeeeeee": { at: 50, length: 1000, when: 50, done: false },
  };
  const known = [{ id: "yt:aaaaaaaaaaa", title: "A" }, { id: "yt:bbbbbbbbbbb", title: "B" }];
  const found = model.continueItems(progress, known);
  assert.deepEqual(found.map((one) => one.id), ["yt:bbbbbbbbbbb", "yt:aaaaaaaaaaa"]);
  assert.equal(found[0].progress.at, 400);
});

test("an episode drawn from its details", () => {
  const item = model.itemFromDetails({ id: "yt:aqz-KE-bpKQ", title: "Un vídeo", channel: "Canal", source: "yt:UCx", length: 600, published: 100 }, { at: 60 });
  assert.equal(item.url, "https://www.youtube.com/watch?v=aqz-KE-bpKQ");
  assert.equal(item.name, "Canal");
  assert.equal(item.seconds, 600);
  assert.ok(item.thumb.startsWith("api/esports/thumb?u="));
  assert.equal(model.itemFromDetails({ id: "yt:aqz-KE-bpKQ", title: null }), null);
  assert.equal(model.itemFromDetails({ id: "tv:123", title: "Directo" }).kind, "stream");
});

test("the person's state in one shape, whole or for some ids", () => {
  const whole = model.readState({
    progress: { "yt:aaaaaaaaaaa": { at: 10, length: 100, done: false, when: 1 } },
    seen: ["yt:bbbbbbbbbbb"],
    ratings: { "yt:ccccccccccc": -1 },
    stars: { "tw:gothamchess": 4 },
    tastes: { text: "ajedrez" },
    topics: [{ topic: "Ajedrez", weight: 0.6 }],
  });
  assert.equal(whole.items["yt:aaaaaaaaaaa"].progress.at, 10);
  assert.equal(whole.items["yt:bbbbbbbbbbb"].seen, true);
  assert.equal(whole.items["yt:ccccccccccc"].rating, -1);
  assert.equal(whole.stars["tw:gothamchess"], 4);
  assert.equal(whole.tastes.text, "ajedrez");
  assert.equal(whole.topics[0].topic, "Ajedrez");
  const some = model.readState({ items: { "tv:1": { progress: null, seen: true, rating: 1 }, "bad id": { seen: true } }, stars: {}, tastes: { text: "" } });
  assert.deepEqual(Object.keys(some.items), ["tv:1"]);
  assert.equal(some.items["tv:1"].rating, 1);
});

test("the page's player tells where it is every so often and when it stops, not twice the same", () => {
  assert.equal(model.shouldReport({ at: 0.4, sentAt: null }), false);
  assert.equal(model.shouldReport({ at: 5, sentAt: null }), true);
  assert.equal(model.shouldReport({ at: 12, sentAt: 5 }), false);
  assert.equal(model.shouldReport({ at: 21, sentAt: 5 }), true);
  assert.equal(model.shouldReport({ at: 3, sentAt: 40 }), true); // went back
  assert.equal(model.shouldReport({ at: 40.2, last: 40, now: true }), false);
  assert.equal(model.shouldReport({ at: 52, last: 40, now: true }), true);
});
