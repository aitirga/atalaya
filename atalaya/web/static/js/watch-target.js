// Presence belongs to the active viewer. A second person being home says nothing about this device.
export function watchPresence({ viewer, presence, states }) {
  const id = viewer?.person;
  if (!id) return "unknown";
  const where = presence?.people?.[id]?.where;
  if (where === "home" || where === "unknown") return where;
  if (where === "away" || where === "zone") return "away";
  const state = states?.[id]?.s;
  if (!state || state === "unknown" || state === "unavailable") return "unknown";
  return state === "home" ? "home" : "away";
}

/** Where a tap plays: "tv", "mac" or "here". The Mac only when it is chosen, and while it can (`mac`). */
export function watchTarget(place, choice, fallback, mac = false) {
  if (choice === "here" || choice === "tv" || (choice === "mac" && mac)) return choice;
  if (place === "unknown") return fallback === "here" ? "here" : "tv";
  return place === "home" ? "tv" : "here";
}

/** The string that says it for where it plays: «esports.watch», «esports.watch_tv» or «esports.watch_mac». */
export const labelOn = (key, screen) => (screen === "mac" ? `${key}_mac` : screen ? `${key}_tv` : key);

const providers = {
  disney: "https://www.disneyplus.com/",
  appletv: "https://tv.apple.com/",
  crunchyroll: "https://www.crunchyroll.com/",
  netflix: "https://www.netflix.com/",
  prime: "https://www.primevideo.com/",
  max: "https://www.hbomax.com/",
  youtube: "https://www.youtube.com/",
};

export function deviceLink(brand, episode) {
  if (typeof episode === "string" && /^https:\/\/(?:tv\.apple\.com\/es\/episode\/|www\.disneyplus\.com\/play\/|www\.crunchyroll\.com\/series\/)[a-zA-Z0-9._/-]+$/.test(episode)) return episode;
  return Object.hasOwn(providers, brand) ? providers[brand] : null;
}
