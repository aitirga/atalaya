// What the house knows of each episode (episodes.py: where a video was left, who saw it, who liked it) read
// for the channels' views: how far along a video is, which of a channel's videos are new to this person,
// what a channel is doing now, why something is offered. No drawing and no imports, so Node can test it
// (tests/js/episodes.test.mjs); the words come from strings-creators.js through the keys these return.

/** An id episodes.py keeps a place for: a YouTube video, a Twitch archive, a podcast episode, the demo's. */
const EPISODE_ID = /^(yt|tv|pd):[\w-]{1,40}$|^demo:[\w:.-]{1,80}$/;
export const isEpisodeId = (id) => typeof id === "string" && EPISODE_ID.test(id);

const DONE_SHARE = 0.92; // episodes.py counts a video seen from here on
const STARTED_S = 20; // less than this is a look, not a start

/** 8105 as «2:15:05», 754 as «12:34», 45 as «0:45». */
export function clock(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

/** How long ago something started, in hours and minutes: { hours: 1, minutes: 20 }; null without a start. */
export function since(started, now = Date.now()) {
  if (!started) return null;
  const minutes = Math.max(0, Math.floor((now - started * 1000) / 60_000));
  return { hours: Math.floor(minutes / 60), minutes: minutes % 60 };
}

/** How many whole days ago a moment (epoch seconds) was. */
export const daysAgo = (start, now = Date.now()) => Math.max(0, Math.floor((now - start * 1000) / 86_400_000));

/**
 * The state of an item: what the server answered for it last (`states[id]`), else what the feed brought
 * with it (Episodes.rank annotates feed items). { progress, seen, rating, length, done, fraction, started }:
 * `fraction` (0–1) only while it is half watched. `seen` is this person's (the server marks it for whoever
 * opened it when it is watched to the end); `done` is the house's place in it, whoever watched.
 */
export function stateOf(item, states = {}) {
  const kept = (item && states[item.id]) || {};
  const progress = kept.progress !== undefined ? kept.progress : item?.progress || null;
  const rating = kept.rating !== undefined ? kept.rating : item?.rating || 0;
  const length = progress?.length || item?.seconds || item?.length || null;
  const at = progress?.at || 0;
  const done = !!progress?.done || (!!length && at >= length * DONE_SHARE);
  const seen = kept.seen !== undefined ? !!kept.seen : !!item?.seen; // each person's own: the place is the house's
  const started = !done && at >= STARTED_S;
  const fraction = started && length ? Math.min(1, at / length) : null;
  return { progress, seen, rating: rating > 0 ? 1 : rating < 0 ? -1 : 0, length, at, done, started, fraction };
}

/** Past items of a channel narrowed to «all», «streams» (past lives), «videos» or «unseen». */
export function filterEpisodes(items, filter, states = {}) {
  if (filter === "streams") return items.filter((item) => item.kind === "stream");
  if (filter === "videos") return items.filter((item) => item.kind !== "stream");
  if (filter === "unseen") return items.filter((item) => !stateOf(item, states).seen);
  return items;
}

/** The same items with what is not seen yet first, each half newest first. */
export const unseenFirst = (items, states = {}) =>
  [...items].sort((a, b) => Number(stateOf(a, states).seen) - Number(stateOf(b, states).seen) || (b.start || 0) - (a.start || 0));

/** Items told once each by id, in the order first met. */
export function uniqueById(...lists) {
  const seen = new Map();
  for (const list of lists) for (const item of list || []) if (item?.id && !seen.has(item.id)) seen.set(item.id, item);
  return [...seen.values()];
}

// Why codes (Episodes.rank) in the order they are worth telling: the first one found is said.
const WHY_ORDER = ["continue", "stars", "topic", "channel", "mine", "live", "fresh", "seen"];

/** The one reason worth saying of an item's `why`: { key, value } (stars: n, topic: its name), or null. */
export function reasonOf(why = []) {
  const parsed = (why || []).map((code) => {
    const [key, ...rest] = String(code).split(":");
    return { key, value: rest.join(":") || null };
  });
  for (const key of WHY_ORDER) {
    const found = parsed.find((one) => one.key === key);
    if (!found) continue;
    if (key === "stars") {
      const n = Number(found.value);
      if (n >= 4) return { key, value: n }; // a low mark is no reason to offer it
      continue;
    }
    if (key === "topic" && !found.value) continue;
    return found;
  }
  return null;
}

/**
 * What a channel is doing, for its card and its sheet: live now (and since when), its next stream, or when
 * it was last live. `info` is the feed's channels[id] ({ live, last, next, new }); `lives` its live items.
 */
export function channelStatus(info, lives = [], now = Date.now()) {
  if (lives.length || info?.live > 0) {
    const started = Math.min(...lives.map((item) => item.started || Infinity));
    return { kind: "live", started: Number.isFinite(started) ? started : null, count: Math.max(lives.length, info?.live || 0) };
  }
  if (info?.next?.start && info.next.start * 1000 > now - 15 * 60_000) return { kind: "next", start: info.next.start, title: info.next.title || "" };
  if (info?.last?.start) return { kind: "last", start: info.last.start, item: info.last };
  return null;
}

/**
 * How many of a channel's recent items this person has not seen: those the page holds, judged one by one,
 * and those the server only counted (`info.new`, out in the last 14 days) taken as not seen.
 */
export function unseenCount(items, info, states = {}) {
  const held = items.filter((item) => item.kind !== "live" && !item.live);
  const unseen = held.filter((item) => !stateOf(item, states).seen).length;
  return unseen + Math.max(0, (info?.new || 0) - held.length);
}

/**
 * What was left half watched, newest first, as items the page can draw: each id of the whole state's
 * progress found among the items the page holds (`known`), or drawn from the progress itself when it
 * carries a title and an address.
 */
export function continueItems(progress = {}, known = [], limit = 8) {
  const byId = new Map(known.map((item) => [item.id, item]));
  return Object.entries(progress)
    .filter(([, one]) => one && !one.done && (one.at || 0) >= STARTED_S && (!one.length || one.at < one.length * DONE_SHARE))
    .sort(([, a], [, b]) => (b.when || 0) - (a.when || 0))
    .map(([id, one]) => {
      const item = byId.get(id);
      if (item) return { ...item, progress: one };
      if (one.title && one.url) return { id, url: one.url, title: one.title, name: one.name || "", source: one.source || "", thumb: one.thumb || "", start: one.published || null, progress: one, kind: one.kind || (id.startsWith("tv:") || id.startsWith("kv:") ? "stream" : "video"), platform: id.startsWith("tv:") ? "twitch" : id.startsWith("kv:") ? "kick" : "youtube" };
      return null;
    })
    .filter(Boolean)
    .slice(0, limit);
}

/** The address an episode id plays at (YouTube's watch page, Twitch's archive), or null for any other. */
export function episodeLink(id) {
  const [kind, mark] = String(id || "").split(":");
  if (kind === "yt" && /^[\w-]{11}$/.test(mark || "")) return `https://www.youtube.com/watch?v=${mark}`;
  if (kind === "tv" && /^\d+$/.test(mark || "")) return `https://www.twitch.tv/videos/${mark}`;
  return null;
}

/**
 * An episode drawn from what its details say (GET /api/episodes/details: title, channel, source, length,
 * published) when the page holds no item for it: something to continue, out of the feed's reach.
 */
export function itemFromDetails(found, progress = null) {
  const url = episodeLink(found?.id);
  if (!url || !found.title) return null;
  const video = found.id.startsWith("yt:") ? found.id.slice(3) : null;
  return {
    id: found.id,
    url,
    title: found.title,
    name: found.channel || "",
    source: found.source || "",
    platform: video ? "youtube" : "twitch",
    kind: video ? "video" : "stream",
    thumb: video ? `api/esports/thumb?u=${encodeURIComponent(`https://i.ytimg.com/vi/${video}/mqdefault.jpg`)}` : "",
    start: found.published || null,
    seconds: found.length || null,
    progress,
  };
}

/**
 * The person's state as the server tells it (GET /api/episodes), in one shape whatever it came in:
 * { items: { id: { progress, seen, rating } }, progress: { id: {...} }, stars, tastes, topics, liked, disliked }.
 */
export function readState(answer = {}) {
  const items = {};
  const put = (id, key, value) => {
    if (!isEpisodeId(id)) return;
    items[id] = { ...(items[id] || {}), [key]: value };
  };
  for (const [id, one] of Object.entries(answer.items || {})) {
    if (!isEpisodeId(id) || !one) continue;
    items[id] = { progress: one.progress ?? null, seen: !!one.seen, rating: one.rating || 0 };
  }
  const progress = { ...(answer.progress || {}) };
  for (const [id, one] of Object.entries(progress)) put(id, "progress", one);
  const seen = answer.seen;
  if (Array.isArray(seen)) seen.forEach((id) => put(id, "seen", true));
  else if (seen && typeof seen === "object") Object.keys(seen).forEach((id) => put(id, "seen", true));
  for (const [id, rating] of Object.entries(answer.ratings || {})) put(id, "rating", rating);
  for (const [id, one] of Object.entries(items)) if (one.progress && !progress[id]) progress[id] = one.progress;
  const tastes = answer.tastes || answer.taste || {};
  return {
    items,
    progress,
    stars: answer.stars || tastes.stars || {},
    tastes: { text: tastes.text || "" },
    topics: answer.topics || tastes.topics || [],
    liked: answer.liked || tastes.liked || [],
    disliked: answer.disliked || tastes.disliked || [],
  };
}

/**
 * Whether the page's player should tell where it is now: every `every` seconds of playing, and always
 * when it pauses, ends or closes (`now` says so). Not before it has really started, nor twice the same.
 */
export function shouldReport({ at, last, sentAt, now = false, every = 15 }) {
  if (!(at >= 0)) return false;
  if (now) return at >= 1 && Math.abs(at - (last ?? -1)) >= 1;
  return at >= 1 && (sentAt == null || at - sentAt >= every || at < sentAt);
}
