// Presence belongs to the active viewer. A second person being home says nothing about this device.
export function watchPresence({ viewer, presence, states }) {
  const id = viewer?.person;
  if (!id) return "unknown";
  const where = presence?.people?.[id]?.where;
  if (where === "home") return "home";
  if (where === "away" || where === "zone") return "away";
  const state = states?.[id]?.s;
  if (!state || state === "unknown" || state === "unavailable") return "unknown";
  return state === "home" ? "home" : "away";
}

export function watchTarget(place, choice, fallback) {
  if (choice === "here" || choice === "tv") return choice;
  if (place === "unknown") return fallback === "here" ? "here" : "tv";
  return place === "home" ? "tv" : "here";
}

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
