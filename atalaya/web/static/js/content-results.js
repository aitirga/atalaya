// What the finders keep and suggest (views/creators.js, views/esports-search.js). No drawing here.

const RECENT = 5;

/** The last things searched on this device with `query` first, once each whatever its capitals. */
export function withRecent(kept, query) {
  const text = query.trim();
  const same = (one) => one.toLowerCase() === text.toLowerCase();
  return [text, ...(Array.isArray(kept) ? kept : []).filter((one) => typeof one === "string" && !same(one))].filter(Boolean).slice(0, RECENT);
}

/**
 * What is worth asking about these days, from the briefing: the tournaments on now or about to begin, then
 * the next match of somebody followed. Names only, never who won.
 */
export function scheduleIdeas(briefs, now = Date.now(), count = 3) {
  const rows = Object.values(briefs || {});
  const events = rows.flatMap((brief) => brief.events || [])
    .filter((event) => event.status === "live" || (event.status === "soon" && event.days <= 14))
    .sort((a, b) => Number(b.tier === "top") - Number(a.tier === "top") || Number(b.status === "live") - Number(a.status === "live") || a.days - b.days)
    .map((event) => event.name);
  const matches = rows.flatMap((brief) => brief.matches || [])
    .filter((match) => match.followed && match.a && match.b && match.until * 1000 > now)
    .sort((a, b) => a.start - b.start)
    .map((match) => `${match.a} vs ${match.b}`);
  return [...new Set([...events.slice(0, matches.length ? count - 1 : count), ...matches])].slice(0, count);
}

/** Whether a title may give a result away: any esports one, and any the AI marked as such. */
export const mayspoil = (item, esports = false) => !!(esports || item.game || item.spoiler);

// Prefer the fresh platform response, retaining the order within each group.
export function mediaResults(...lists) {
  const unique = new Map();
  for (const item of lists.flat()) {
    if (!item?.url || unique.has(item.url)) continue;
    unique.set(item.url, item);
  }
  return [...unique.values()].sort((a, b) => Number(!!b.live) - Number(!!a.live));
}
