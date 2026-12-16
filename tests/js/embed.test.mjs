// A YouTube or Twitch link as the player inside the page (embed.js). Run with `node --test tests/js`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// Loaded from its text, so Node needs no package.json to know it is a module.
const source = readFileSync(new URL("../../atalaya/web/static/js/embed.js", import.meta.url), "utf8");
const { embedOf, episodeOf, linkOf, secondsOf } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

const home = new URL("http://homeassistant.local:8099/");
const outside = new URL("https://casa.example.org:8443/");
const query = (src) => Object.fromEntries(new URL(src).searchParams);

test("a moment written any way is seconds", () => {
  assert.equal(secondsOf("1h2m3s"), 3723);
  assert.equal(secondsOf("90s"), 90);
  assert.equal(secondsOf("90"), 90);
  assert.equal(secondsOf("2m"), 120);
  assert.equal(secondsOf(""), 0);
  assert.equal(secondsOf("soon"), 0);
});

test("YouTube's videos in every form of link, and nothing else of YouTube", () => {
  for (const url of [
    "https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=90s",
    "https://youtu.be/aqz-KE-bpKQ?t=90",
    "https://m.youtube.com/live/aqz-KE-bpKQ?t=1m30s",
    "https://youtube.com/shorts/aqz-KE-bpKQ?start=90",
  ]) {
    assert.deepEqual(linkOf(url), { site: "youtube", video: "aqz-KE-bpKQ", at: 90 }, url);
  }
  assert.equal(linkOf("https://www.youtube.com/@lolesports"), null);
  assert.equal(linkOf("https://www.youtube.com/watch?v=short"), null);
  assert.equal(linkOf("https://example.org/watch?v=aqz-KE-bpKQ"), null);
  assert.equal(linkOf("javascript:alert(1)"), null);
  assert.equal(linkOf("not a link"), null);
});

test("Twitch's channels and archives, not its other pages", () => {
  assert.deepEqual(linkOf("https://www.twitch.tv/LVPes"), { site: "twitch", channel: "lvpes", at: 0 });
  assert.deepEqual(linkOf("https://www.twitch.tv/videos/2345678901?t=1h0m5s"), { site: "twitch", video: "2345678901", at: 3605 });
  assert.equal(linkOf("https://www.twitch.tv/directory"), null);
  assert.equal(linkOf("https://www.twitch.tv/lvpes/clips"), null);
});

test("YouTube plays here without its bar when it must not spoil, from the moment asked", () => {
  const embed = embedOf("https://www.youtube.com/watch?v=aqz-KE-bpKQ&t=90s", { page: home, at: 600, shield: true, lang: "es" });
  assert.equal(embed.site, "youtube");
  assert.ok(embed.src.startsWith("https://www.youtube-nocookie.com/embed/aqz-KE-bpKQ?"));
  const asked = query(embed.src);
  assert.equal(asked.controls, "0");
  assert.equal(asked.start, "600");
  assert.equal(asked.enablejsapi, "1");
  assert.equal(asked.origin, "http://homeassistant.local:8099");
  assert.equal(asked.playsinline, "1");
  const plain = query(embedOf("https://youtu.be/aqz-KE-bpKQ", { page: home }).src);
  assert.equal(plain.controls, "1");
  assert.equal(plain.start, undefined);
});

test("Twitch plays here only on a page served over https, naming that page", () => {
  const live = embedOf("https://www.twitch.tv/lvpes", { page: outside });
  assert.equal(live.blocked, false);
  assert.equal(live.live, true);
  assert.deepEqual(query(live.src), { parent: "casa.example.org", autoplay: "true", muted: "false", channel: "lvpes" });
  const archive = embedOf("https://www.twitch.tv/videos/2345678901", { page: outside, at: 3723 });
  assert.equal(query(archive.src).video, "v2345678901");
  assert.equal(query(archive.src).time, "1h2m3s");
  const atHome = embedOf("https://www.twitch.tv/lvpes", { page: home });
  assert.equal(atHome.blocked, true);
  assert.equal(atHome.src, null);
  assert.equal(embedOf("https://www.twitch.tv/lvpes", { page: new URL("http://localhost:8099/") }).blocked, false);
});

test("a link without a player here has no embed", () => {
  assert.equal(embedOf("https://www.youtube.com/@lolesports", { page: home }), null);
  assert.equal(embedOf("https://vimeo.com/someone", { page: home }), null);
});

test("iPhone opens YouTube in the system player without losing a match's start or the shield", () => {
  const userAgent = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148";
  const url = "https://youtu.be/aqz-KE-bpKQ?t=90s";
  const options = { page: home, userAgent, shield: true };
  const native = embedOf(url, options);
  assert.equal(native.native, true);
  assert.equal(query(native.src).playsinline, "0");
  assert.equal(query(native.src).controls, "0");
  assert.equal(query(native.src).start, "90");
  const inline = embedOf(url, { ...options, inline: true, at: 324 });
  assert.equal(inline.iphone, true);
  assert.equal(inline.native, false);
  assert.equal(query(inline.src).playsinline, "1");
  assert.equal(query(inline.src).start, "324");
  assert.equal(query(embedOf(url, { ...options, shield: false }).src).controls, "1");
  assert.equal(query(embedOf(url, { ...options, userAgent: "Mozilla/5.0 (Linux; Android 15)" }).src).playsinline, "1");
  const twitch = "https://www.twitch.tv/lvpes";
  assert.deepEqual(embedOf(twitch, { page: outside, userAgent }), embedOf(twitch, { page: outside }));
});

test("Kick's channels play live in Kick's player, over http too; its past broadcasts open on Kick", () => {
  const uuid = "01a26c2c-0168-708c-be28-e96bbeacce2c";
  assert.deepEqual(linkOf("https://kick.com/ZonaGemelosOficial"), { site: "kick", channel: "zonagemelosoficial", at: 0 });
  assert.deepEqual(linkOf(`https://kick.com/zonagemelosoficial/videos/${uuid}`), { site: "kick", channel: "zonagemelosoficial", video: uuid, at: 0 });
  assert.equal(linkOf("https://kick.com/browse"), null);
  assert.equal(linkOf("https://kick.com/zonagemelosoficial/videos/not-a-uuid"), null);
  assert.equal(linkOf("https://evil.example/kick.com/zonagemelosoficial"), null);
  const live = embedOf("https://kick.com/zonagemelosoficial", { page: home });
  assert.equal(live.site, "kick");
  assert.equal(live.live, true);
  assert.equal(live.src, "https://player.kick.com/zonagemelosoficial?autoplay=true");
  assert.equal(embedOf(`https://kick.com/zonagemelosoficial/videos/${uuid}`, { page: outside }), null);
  assert.equal(episodeOf(`https://kick.com/zonagemelosoficial/videos/${uuid}`), `kv:${uuid}`);
  assert.equal(episodeOf("https://kick.com/zonagemelosoficial"), null);
});
