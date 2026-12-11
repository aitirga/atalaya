// What the day's esports briefing (store.esports, from esports_brief.py) says, read for the views:
// what is being played now, which match an address broadcasts. No drawing here.

import { store } from "./store.js";

const EARLY_MS = 15 * 60_000; // a broadcast opens a while before its match

/** What names a broadcast's channel in its address: «lvpes» of twitch.tv/lvpes, «@chess» of YouTube's. */
export function channelOf(url) {
  try {
    return new URL(url).pathname.replace(/^\/+|\/+$/g, "").split("/")[0].toLowerCase();
  } catch {
    return "";
  }
}

/** «T1 vs Gen.G», or the round's own name. */
export const versus = (match) => (match.a && match.b ? `${match.a} vs ${match.b}` : match.title || match.event || "");

/** «Final · Superliga · Bo5». */
export const matchLine = (match, extra = null) => [extra, match.stage, match.event, match.format].filter(Boolean).join(" · ");

/** Whether a match is on at `now` (ms); its broadcast counts from a while before. */
export const isOn = (match, now = Date.now()) => match.start * 1000 - EARLY_MS <= now && now < match.until * 1000;

/** The matches being played now, the ones that matter most first: [{ game, match }]. */
export function matchesNow(now = Date.now(), game = null) {
  const briefs = store.esports?.briefs || {};
  return Object.entries(briefs)
    .filter(([key]) => !game || key === game)
    .flatMap(([key, brief]) => (brief.matches || []).filter((match) => isOn(match, now)).map((match) => ({ game: key, match })))
    .sort((a, b) => Number(b.match.followed) - Number(a.match.followed) || Number(b.match.big) - Number(a.match.big) || a.match.start - b.match.start);
}

/** The match an address is the broadcast of, when one is on: what the TV's hero says under a stream. */
export function matchOnAir(url, now = Date.now()) {
  const channel = channelOf(url);
  if (!channel) return null;
  return matchesNow(now).find(({ match }) => match.channel && channelOf(match.channel) === channel) || null;
}

/** Whether this house has esports to show: a briefing, a PC to watch them on, or the demo's. */
export const hasEsports = () => !!store.esports && (store.esports.demo || Object.keys(store.esports.briefs || {}).length > 0 || (store.pc?.pcs || []).length > 0);
