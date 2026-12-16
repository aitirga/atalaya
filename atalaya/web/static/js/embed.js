// What a YouTube or Twitch link is as a player inside the page (views/player.js), without imports so
// that Node can test it (tests/js/embed.test.mjs).
//
// YouTube plays in its no-cookie player anywhere. Twitch's player only opens on a page served over
// HTTPS (or on localhost): it names the page that holds it (`parent`) and refuses plain http, which is
// how Atalaya is reached at home. There the answer says so (`blocked`) and the link is opened in Twitch.
//
// A Kick channel's live stream plays in Kick's own player (player.kick.com/<slug>), over http too. Kick's
// player has no past broadcasts («misconfigured»): kick.com/<slug>/videos/<uuid> is opened on Kick.
//
// A bertso session of bertsoa.eus (bertsoa.eus/saioak/<slug>) has no embed of its own: its clips play one
// after the other in the page's own <video> (views/player.js), straight from bertsoa.eus's video host.

const YOUTUBE = /^(?:www\.|m\.|music\.)?youtube\.com$/;
const YOUTUBE_ID = /^[\w-]{11}$/;
const TWITCH_LOGIN = /^[a-z0-9_]{2,25}$/i;
const BERTSO_SESSION = /^[\w-]{1,80}$/;
const KICK_SLUG = /^[a-z0-9][a-z0-9_-]{1,24}$/i;
const KICK_VIDEO = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// A word of kick.com's own pages, not a channel.
const KICK_PAGES = new Set(["api", "browse", "categories", "category", "following", "search", "settings", "dashboard", "video", "videos"]);
// A Twitch address of one word that is a page of the site, not a channel.
const TWITCH_PAGES = new Set(["directory", "search", "videos", "settings", "subscriptions", "downloads", "jobs", "p", "turbo", "wallet", "inventory", "drops", "friends", "messages"]);

/** «1h2m3s», «90s», «90»: a moment in a video as seconds (0 when it says nothing). */
export function secondsOf(text) {
  if (!text) return 0;
  if (/^\d+$/.test(text)) return Number(text);
  const parts = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(text);
  return parts ? Number(parts[1] || 0) * 3600 + Number(parts[2] || 0) * 60 + Number(parts[3] || 0) : 0;
}

/** Seconds as Twitch writes them: 1h2m3s. */
export const twitchTime = (seconds) => {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 3600)}h${Math.floor((s % 3600) / 60)}m${s % 60}s`;
};

/** The video or channel a link names: { site, video } / { site, channel }, or null for anything else. */
export function linkOf(url) {
  let link;
  try {
    link = new URL(url);
  } catch {
    return null;
  }
  if (!/^https?:$/.test(link.protocol)) return null;
  const host = link.hostname.toLowerCase();
  const path = link.pathname.split("/").filter(Boolean);
  const at = secondsOf(link.searchParams.get("t") || link.searchParams.get("start") || link.searchParams.get("time"));
  if ((host === "bertsoa.eus" || host === "www.bertsoa.eus") && path[0] === "saioak") {
    return BERTSO_SESSION.test(path[1] || "") && path.length === 2 ? { site: "bertso", video: path[1], at } : null;
  }
  if (host === "youtu.be") return YOUTUBE_ID.test(path[0] || "") ? { site: "youtube", video: path[0], at } : null;
  if (YOUTUBE.test(host)) {
    const video = path[0] === "watch" ? link.searchParams.get("v") : ["live", "shorts", "embed"].includes(path[0]) ? path[1] : null;
    return YOUTUBE_ID.test(video || "") ? { site: "youtube", video, at } : null;
  }
  if (host === "twitch.tv" || host === "www.twitch.tv" || host === "m.twitch.tv") {
    if (path[0] === "videos" && /^\d+$/.test(path[1] || "")) return { site: "twitch", video: path[1], at };
    if (path.length === 1 && TWITCH_LOGIN.test(path[0]) && !TWITCH_PAGES.has(path[0].toLowerCase())) return { site: "twitch", channel: path[0].toLowerCase(), at: 0 };
  }
  if (host === "kick.com" || host === "www.kick.com") {
    const channel = (path[0] || "").toLowerCase();
    if (!KICK_SLUG.test(channel) || KICK_PAGES.has(channel)) return null;
    if (path.length === 1) return { site: "kick", channel, at: 0 };
    if (path.length === 3 && path[1] === "videos" && KICK_VIDEO.test(path[2])) return { site: "kick", channel, video: path[2].toLowerCase(), at };
  }
  return null;
}

/** The episode a link plays, as episodes.py names it (pc.py's video_mark): «yt:<id>», «tv:<digits>», «kv:<uuid>», or null. */
export function episodeOf(url) {
  const found = linkOf(url);
  if (!found?.video) return null;
  if (found.site === "kick") return `kv:${found.video}`;
  return found.site === "youtube" ? `yt:${found.video}` : `tv:${found.video}`;
}

/**
 * The player for a link, or null when it has none (a YouTube channel, another site): then it is opened
 * as a link. `page` is where the page is (location): its host is the one Twitch is told, and its
 * scheme says whether Twitch will play at all. `shield` hides YouTube's own bar, so nothing says how
 * long the video is; `at` starts it at that moment (seconds), over the link's own.
 */
export function embedOf(url, { page, at = null, shield = false, lang = "es", userAgent = "", inline = false } = {}) {
  const found = linkOf(url);
  if (!found) return null;
  const start = Math.max(0, Math.round(at ?? found.at ?? 0));
  if (found.site === "bertso") return { site: "bertso", video: found.video, live: false, start, src: null };
  if (found.site === "youtube") {
    // Let iOS take the video fullscreen on play, including in the installed
    // app. Enlarging the iframe itself clips the player under Safari's bars.
    const iphone = /\b(iPhone|iPod)\b/i.test(userAgent);
    const native = iphone && !inline;
    const query = new URLSearchParams({
      autoplay: "1",
      playsinline: native ? "0" : "1",
      rel: "0",
      enablejsapi: "1",
      origin: page.origin,
      controls: shield ? "0" : "1",
      hl: lang,
    });
    if (start) query.set("start", String(start));
    return { site: "youtube", video: found.video, live: false, iphone, native, src: `https://www.youtube-nocookie.com/embed/${found.video}?${query}` };
  }
  if (found.site === "kick") {
    // Only a live stream has Kick's player: a past broadcast is opened on Kick (null).
    if (found.video) return null;
    return { site: "kick", channel: found.channel, video: null, live: true, src: `https://player.kick.com/${found.channel}?autoplay=true` };
  }
  const secure = page.protocol === "https:" || page.hostname === "localhost" || /^127\./.test(page.hostname);
  const query = new URLSearchParams({ parent: page.hostname, autoplay: "true", muted: "false" });
  if (found.channel) query.set("channel", found.channel);
  else {
    query.set("video", `v${found.video}`);
    if (start) query.set("time", twitchTime(start));
  }
  return {
    site: "twitch",
    channel: found.channel || null,
    video: found.video || null,
    live: !!found.channel,
    blocked: !secure,
    src: secure ? `https://player.twitch.tv/?${query}` : null,
  };
}
