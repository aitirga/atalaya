// The games the house follows, as the tabs of «Esports» in the house's own order, and the list they are chosen
// from (views/esports-games.js). Only reckoning here: no page and no store, so Node can test it
// (tests/js/esports-games.test.mjs).

const EARLY_MS = 15 * 60_000; // a broadcast opens a while before its match (esports-model.js)
const LIST_FROM = 8; // a list this long gets a box to filter it

/** A name as it is looked for: lower case, without accents. */
export const fold = (text = "") => text.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

/** Whether the list of games is long enough to want a box to filter it. */
export const wantsFilter = (all) => all.length >= LIST_FROM;

/**
 * `keys` with `key` followed (`on`) or not; a game that comes in takes the last tab.
 * { keys }, or { error } when the house's limits say no: "too_many" past `max`, "last_game" for the only one.
 */
export function toggled(keys, key, on, max) {
  if (on === keys.includes(key)) return { keys };
  if (on) return keys.length >= max ? { error: "too_many" } : { keys: [...keys, key] };
  return keys.length <= 1 ? { error: "last_game" } : { keys: keys.filter((known) => known !== key) };
}

/** `keys` with `key` moved `step` places (-1 one tab earlier, +1 one later), never out of the list. */
export function moved(keys, key, step) {
  const from = keys.indexOf(key);
  const to = Math.max(0, Math.min(keys.length - 1, from + step));
  if (from < 0 || from === to) return keys;
  const next = keys.filter((known) => known !== key);
  next.splice(to, 0, key);
  return next;
}

/**
 * The catalogue for the list: `followed` in the tabs' order, then the `rest` by name. `query` keeps the games
 * whose name (as shown, `nameOf`, or as kept) has every word of it, accents or not.
 */
export function arranged(all, keys, query = "", nameOf = (game) => game.name) {
  const words = fold(query).split(/\s+/).filter(Boolean);
  const hit = (game) => {
    const text = fold(`${nameOf(game)} ${game.name} ${game.custom ? "" : game.key}`);
    return words.every((word) => text.includes(word));
  };
  const byKey = new Map(all.map((game) => [game.key, game]));
  const followed = keys.map((key) => byKey.get(key)).filter((game) => game && hit(game));
  const rest = all
    .filter((game) => !keys.includes(game.key) && hit(game))
    .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
  return { followed, rest };
}

const CODES = { lol: "LoL", sc2: "SC2", valorant: "VAL", cs2: "CS2", dota2: "D2", rl: "RL" };

/** A game's mark of two or three letters: its usual short name, else the initials of its name («SF6»). */
export function monogram(key, name = "") {
  if (CODES[key]) return CODES[key];
  const parts = name.split(/[\s:·/&+-]+/).filter((part) => /[\p{L}\p{N}]/u.test(part));
  if (parts.length > 1) return parts.slice(0, 3).map((part) => [...part][0]).join("").toUpperCase();
  const letters = [...(parts[0] || "?")];
  return letters[0].toUpperCase() + (letters[1] || "").toLowerCase();
}

/**
 * What a game has at a glance at `now` (ms): { live: a match on or a favourite channel live, today: the matches
 * of today still to end }. A followed game is read from its briefing (`brief`) and its live streams (`items`),
 * which the page keeps fresh; any other from what the server said of it (`game.live`, `game.today`).
 */
export function glanceOf(game, brief, items, now) {
  if (!brief) return { live: !!game.live || !!items?.some((item) => item.live && item.featured), today: game.today || 0 };
  const matches = (brief.matches || []).filter((match) => match.start && match.until);
  const day = new Date(now).toDateString();
  return {
    live:
      matches.some((match) => match.start * 1000 - EARLY_MS <= now && now < match.until * 1000) ||
      !!items?.some((item) => item.live && item.featured),
    today: matches.filter((match) => match.until * 1000 > now && new Date(match.start * 1000).toDateString() === day).length,
  };
}

/** Where a game is watched, as its row says it: «YouTube · Twitch», or YouTube alone for one without Twitch. */
export function platforms(game) {
  return [game.youtube?.length && "YouTube", (game.on_twitch ?? game.twitch?.length) && "Twitch", game.schedule && "PandaScore"].filter(Boolean);
}
