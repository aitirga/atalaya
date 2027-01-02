// What a person's own corner of Tools is made of, apart from the page so it can be tested (views/own-tools.js).

const MOST_VIEWS = 4; // the rest are in «Vistas», which has them all

/** Theirs first, in the order they were added, then what the others share. */
export function ownAndShared(items, me) {
  const mine = items.filter((item) => item.person === me);
  return { mine, shared: items.filter((item) => item.person !== me && item.shared) };
}

/** The pages the assistant made for this person: the pinned first, then the newest. */
export const viewsOf = (made, me) =>
  made
    .filter((page) => me && page.person === me)
    .sort((a, b) => Number(!!b.pinned) - Number(!!a.pinned) || (b.at || 0) - (a.at || 0))
    .slice(0, MOST_VIEWS);

/** Only an address of the web is ever opened, whatever the list says. */
export function safeUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && !url.username ? url.href : null;
  } catch {
    return null;
  }
}

/** «example.org/recetas», for under a title that has no note. */
export function shortUrl(value) {
  const href = safeUrl(value);
  if (!href) return "";
  const url = new URL(href);
  return (url.host.replace(/^www\./, "") + url.pathname).replace(/\/$/, "");
}
