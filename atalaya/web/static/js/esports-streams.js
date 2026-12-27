// A YouTube channel may have several live videos. Keep each playable URL separately.
export function channelOf(url) {
  try {
    const target = new URL(url);
    const path = target.pathname.split("/").filter(Boolean);
    if (path[0] === "watch") return target.searchParams.get("v") ? "video:" + target.searchParams.get("v") : "";
    if (target.hostname === "youtu.be") return "video:" + path[0];
    if (["live", "shorts"].includes(path[0]) && path[1]) return "video:" + path[1];
    if (["videos", "channel"].includes(path[0])) return path.slice(0, 2).join("/");
    return path[0]?.toLowerCase() || "";
  } catch {
    return "";
  }
}

export function streamChoices(options, streams) {
  const choices = new Map();
  for (const option of options) {
    const key = channelOf(option.url);
    const host = new URL(option.url).hostname;
    const platform = option.platform || (host.endsWith("twitch.tv") ? "twitch" : host.endsWith("kick.com") ? "kick" : "youtube");
    const matches = streams.filter((s) => s.live && s.platform === platform && key &&
      (channelOf(s.url) === key || s.channel?.toLowerCase() === key));
    for (const [index, stream] of (matches.length ? matches : [null]).entries()) {
      const url = stream?.url || option.url;
      const id = platform + ":" + (channelOf(url) || url);
      if (choices.has(id)) continue;
      choices.set(id, {
        ...option, id, url, platform,
        name: option.name || stream?.name || (/^(video:|channel\/)/.test(key) ? "YouTube" : key || platform),
        sourceUrl: option.url,
        live: !!stream, viewers: stream?.viewers,
        variant: matches.length > 1 ? stream.title || `#${index + 1}` : "",
        variantNumber: matches.length > 1 ? `#${index + 1}` : "",
      });
    }
  }
  return [...choices.values()].sort((a, b) => Number(b.live) - Number(a.live));
}

export function tournamentMatches(item, query) {
  const fold = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const haystack = fold([item.name, item.stage, item.place, item.note].join(" "));
  return fold(query).trim().split(/\s+/).every((term) => haystack.includes(term));
}

/** Only channel pages need resolving. /live/VIDEO, watch and short links are already playable. */
export function youtubeChannel(raw) {
  try {
    const url = new URL(raw);
    if (!/^https?:$/.test(url.protocol) || !/^(?:www\.|m\.)?youtube\.com$/.test(url.hostname)) return null;
    return /^\/(?:(@[\p{L}\p{N}_.-]{1,60}|channel\/UC[\w-]{22}))(?:\/(?:live|streams|videos|featured))?\/?$/u.exec(decodeURIComponent(url.pathname))?.[1] || null;
  } catch {
    return null;
  }
}

/** Prefer an announced waiting room over the channel's unrelated live feed before a match. */
export function agendaStream(match, live, onAir) {
  const options = match.streams?.length ? match.streams : match.channel ? [{ url: match.channel }] : [];
  const choices = streamChoices(options, onAir ? live : []);
  const first = choices[0];
  if (!first) return null;
  if (!onAir) {
    const video = choices.find((s) => channelOf(s.url).startsWith("video:"));
    if (video) return video;
    const handle = youtubeChannel(first.url);
    return handle ? { ...first, url: "https://www.youtube.com/" + handle + "/streams", listing: true } : first;
  }
  // With parallel feeds, prefer an explicitly scheduled video, otherwise ask in the channel picker.
  if (!first.variantNumber) return first;
  const scheduled = options.find((option) => channelOf(option.url).startsWith("video:") &&
    choices.some((s) => s.live && channelOf(s.url) === channelOf(option.url)));
  return { ...first, url: scheduled?.url || first.sourceUrl };
}

/** The ways the championships found can be put in order; the server says how much each one is (esports_tournaments.py). */
export const ORDERS = ["date", "priority", "importance"];
const WHEN = { live: 0, soon: 1, over: 2 };

const byDate = (a, b) =>
  WHEN[a.status] - WHEN[b.status] || (a.status === "over" ? b.end.localeCompare(a.end) : a.status === "soon" ? a.start.localeCompare(b.start) : 0);

/** Championships in the order asked for, those a search found always first. A tie goes by date. */
export function inOrder(items, order = "date", hits = []) {
  const found = new Set(hits);
  return [...items].sort((a, b) =>
    Number(found.has(b.id)) - Number(found.has(a.id)) || (order === "date" ? 0 : (b[order] || 0) - (a[order] || 0)) || byDate(a, b));
}
