// A PC's game played on a Mac, without the page: what the server says (store.pc.mac and each PC's
// state.mac) made into what the selector and the card show (views/mac-games.js).

/** The Mac to play on: the one connected, or the first paired, or null. */
export const macOf = (house) => house?.mac?.macs?.find((mac) => mac.online) || house?.mac?.macs?.[0] || null;

/** Why the Mac cannot be chosen now: "none" (none paired yet), "offline", or null when it can. */
export function whyNotMac(house) {
  const mac = macOf(house);
  if (!mac) return "none";
  return mac.online ? null : "offline";
}

/**
 * The Mac a video can be put on: { mac, why }. `why` is null when it can now, "offline", "chrome" (it has none), or
 * "none" when no Mac is paired. One that is connected goes before.
 */
export function videoMac(house) {
  const mac = macOf(house);
  if (!mac) return { mac: null, why: "none" };
  return { mac, why: !mac.online ? "offline" : mac.chrome ? null : "chrome" };
}

/** What a Mac shows in Atalaya's Chrome: { mac, page }, or null. */
export function macVideo(house) {
  const mac = house?.mac?.macs?.find((item) => item.online && item.state?.video);
  return mac ? { mac, page: mac.state.video } : null;
}

/** The Moonlights a Mac may have, the one that opens first by itself before. */
export const CLIENTS = ["enhanced", "moonlight"];

/** A Mac's Moonlights for its settings: { names, client, building, problem }; `client` is null with nothing to choose. */
export function moonlights(mac) {
  const { version, enhanced } = mac?.moonlight || {};
  const names = [enhanced?.version && `Enhanced ${enhanced.version}`, version && `Moonlight ${version}`].filter(Boolean);
  const client = names.length > 1 ? (CLIENTS.includes(mac.client) ? mac.client : CLIENTS[0]) : null;
  return { names, client, building: enhanced?.building || null, problem: (enhanced?.version && enhanced.problem) || null };
}

/** Where a tap on a game plays it: this device's choice; on a Mac, the Mac; else the TV. */
export function playTarget(house, choice, onMac = false) {
  if (whyNotMac(house)) return "tv";
  if (choice === "mac" || choice === "tv") return choice;
  return onMac ? "mac" : "tv";
}

/** How a game's frames can be made: as they are, up to the picture's rate, or that and enlarged (old games). */
export const FRAMES = ["native", "smooth", "retro"];

const SIZES = { home: "1440p 120 fps", away: "1440p 60 fps", light: "1080p 60 fps" };

/**
 * The game of this PC on the Mac, for its card: { phase, step, appid, name, left, picture, mac } or null.
 * `phase` is starting, playing, away (Moonlight was closed: `left` seconds to come back) or ending. `opened`: it is
 * starting only because its Moonlight has not connected yet, so it can be opened again or closed.
 */
export function macGame(house, pc) {
  const mac = house?.mac;
  if (!mac || !pc) return null;
  const kept = mac.session?.pc === pc.id ? mac.session : null;
  const name = (mac.macs || []).find((item) => item.id === kept?.mac)?.name || macOf(house)?.name || "Mac";
  const shape = { step: null, left: null, picture: kept?.picture || null, size: SIZES[kept?.picture] || null, mac: name, instead: CLIENTS.includes(kept?.instead) ? kept.instead : null };
  if (mac.starting?.pc === pc.id) {
    const { appid, step } = mac.starting;
    return { ...shape, phase: "starting", step, appid, name: mac.starting.name };
  }
  const now = pc.online ? pc.state?.mac?.session : null;
  if (!now) return null;
  const phase = ["playing", "away", "ending"].includes(now.phase) ? now.phase : "starting";
  const frames = FRAMES.includes(now.frames) ? now.frames : "native";
  const lost = frames !== "native" && (now.lsfg === "missing" || now.lsfg === "failed") ? now.lsfg : null; // why there are none
  return { ...shape, phase, step: phase === "starting" ? "opening" : null, opened: phase === "starting", appid: now.appid, name: now.name, left: now.left ?? null, frames, lost };
}

/** «1:43», for the time left to come back. */
export const clock = (seconds) => `${Math.floor(Math.max(0, seconds) / 60)}:${String(Math.max(0, seconds) % 60).padStart(2, "0")}`;

/** Another game the PC runs, which would be closed to play `appid` on the Mac: { appid, name } or null. */
export function inTheWay(pc, appid) {
  const steam = pc?.online ? pc.state?.steam : null;
  if (!steam?.game || steam.game === appid || pc.state?.mac?.session) return null;
  return { appid: steam.game, name: steam.name || (pc.games || []).find((game) => game.appid === steam.game)?.name || null };
}
