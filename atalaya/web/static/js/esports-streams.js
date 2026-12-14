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
    const platform = option.platform || (new URL(option.url).hostname.endsWith("twitch.tv") ? "twitch" : "youtube");
    const matches = streams.filter((s) => s.live && s.platform === platform && key &&
      (channelOf(s.url) === key || s.channel?.toLowerCase() === key));
    for (const [index, stream] of (matches.length ? matches : [null]).entries()) {
      const url = stream?.url || option.url;
      const id = platform + ":" + (channelOf(url) || url);
      if (choices.has(id)) continue;
      choices.set(id, {
        ...option, id, url, platform,
        name: option.name || stream?.name || key || platform,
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
