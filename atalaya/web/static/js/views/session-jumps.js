// Moving along a known broadcast of a championship, whatever screen it is on: the TV through its PC (views/pc.js),
// the Mac (views/mac-video.js) or the player inside the page (views/player.js). The server says which session or
// channel an address is (esports_tournaments.py, playing); with it, its matches to jump between, the same day with
// other casters, and the day before and after.
//
// SessionCard is the remote's card, with every match of the day. JumpStrip is the player's: the match on, the one
// before and the next, and the whole list a tap away.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { placeIn } from "../esports-timeline.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store } from "../store.js";
import "../strings-esports.js";
import "../strings-pc.js";
import { Chapters, LangTag, chaptersShown, languageName } from "./esports-tournaments.js";

/** The video's address without its moment: what names the session asked about. */
export const bareUrl = (url) => {
  try {
    const link = new URL(url);
    link.searchParams.delete("t");
    return link.toString();
  } catch {
    return url || "";
  }
};

const asked = new Map(); // address -> [until, answer]: the hero, the remote and the player ask once between them

function askPlaying(bare) {
  const kept = asked.get(bare);
  if (kept && kept[0] > Date.now()) return kept[1];
  const answer = getJson(`api/esports/playing?url=${encodeURIComponent(bare)}`).then((found) => found.playing || null);
  asked.set(bare, [Date.now() + 60_000, answer]);
  answer.catch(() => asked.delete(bare));
  return answer;
}

/** Which tournament's session or broadcast an address is (esports_tournaments.py), asked again when it changes. */
export function usePlaying(url) {
  const [found, setFound] = useState(null);
  const bare = url ? bareUrl(url) : "";
  useEffect(() => {
    if (!bare || !store.esports) {
      setFound(null);
      return undefined;
    }
    let alive = true;
    askPlaying(bare)
      .then((playing) => alive && setFound(playing))
      .catch(() => alive && setFound(null));
    return () => {
      alive = false;
    };
  }, [bare]);
  return found;
}

/** The day before and after of the championship, with the same casters when they have it. */
function OtherDays({ playing, busy, onSwitch }) {
  if (!playing.before && !playing.after) return null;
  const go = (day, icon, key) => (day ? html`<button type="button" class="chip" disabled=${busy} onClick=${() => onSwitch(day.url, null)} aria-label=${t(key)}>
    ${icon === "left" && html`<${Icon} name="left" />`}${t("esports.tl.day", { n: day.n })}<${LangTag} code=${day.language} />${icon !== "left" && html`<${Icon} name="chevron" />`}
  </button>` : html`<span></span>`);
  return html`<div class="pc-days" role="group" aria-label=${t("esports.tl.days")}>${go(playing.before, "left", "esports.tl.before")}${go(playing.after, "right", "esports.tl.after")}</div>`;
}

/**
 * A known session on a screen: its matches to jump to (the one on marked), the next and the previous match, the
 * same day with other casters and the days around it. A known live broadcast: the other languages' channels.
 * `onJump(url, at)` moves inside the video, `onSwitch(url, at)` puts another one on (`at` null: from its start,
 * or where it was left).
 */
export function SessionCard({ video, playing, busy, onJump, onSwitch }) {
  const [revealed, setRevealed] = useState(() => new Set());
  const hidden = !store.esports?.spoilers;
  if (!playing) return null;
  if (playing.kind === "broadcast") {
    const others = playing.broadcasts.filter((item) => item.id !== playing.id);
    if (!others.length) return null;
    return html`<div class="pc-session">
      <div class="pc-session-head"><${Icon} name="mic" /><b>${t("pc.casters")}</b></div>
      <div class="chips pc-casters">
        ${others.map(
          (item) => html`<button type="button" key=${item.id} class="chip" disabled=${busy} onClick=${() => onSwitch(item.url, null)}>
            <${LangTag} code=${item.language} />${item.name}${item.casters.length > 0 && html`<small>${item.casters.slice(0, 2).join(", ")}</small>`}
          </button>`,
        )}
      </div>
    </div>`;
  }
  const session = playing.sessions.find((item) => item.id === playing.id);
  if (!session) return null;
  const time = typeof video?.time === "number" ? video.time : null;
  const shown = chaptersShown(session.chapters, hidden);
  const { now: current, prev: back, next } = placeIn(shown, time);
  const others = playing.sessions.filter((item) => item.id !== session.id);
  // No chapters, casters nor days: the matches found by looking say them (PcMatches).
  if (!shown.length && !others.length && !playing.before && !playing.after) return null;
  // The same match with other casters: its chapter in the other session, else that session's start.
  const sameMoment = (other) => {
    const chapter = current?.match && other.chapters.find((item) => item.match === current.match);
    return chapter ? chapter.at + Math.max(0, time - current.at) : 0;
  };
  return html`<div class="pc-session">
    ${shown.length > 0 &&
    html`<div class="pc-session-head">
        <${Icon} name="list" /><b>${t("pc.session.matches")}</b>
        <span class="grow"></span>
        <button type="button" class="round" disabled=${busy || !back} aria-label=${t("pc.session.prev")} title=${t("pc.session.prev")} onClick=${() => back && onJump(session.url, back.at)}><${Icon} name="prev" /></button>
        <button type="button" class="round" disabled=${busy || !next} aria-label=${t("pc.session.next")} title=${t("pc.session.next")} onClick=${() => next && onJump(session.url, next.at)}><${Icon} name="next" /></button>
      </div>
      <${Chapters} chapters=${session.chapters} hidden=${hidden} revealed=${revealed} onReveal=${(id) => setRevealed((all) => new Set(all).add(id))} current=${current?.at ?? null} busy=${busy} onJump=${(at) => onJump(session.url, at)} />`}
    ${others.length > 0 &&
    html`<div class="pc-session-head"><${Icon} name="mic" /><b>${t("pc.casters")}</b></div>
      <div class="chips pc-casters">
        ${others.map(
          (item) => html`<button type="button" key=${item.id} class="chip" disabled=${busy} onClick=${() => onSwitch(item.url, sameMoment(item))}>
            <${LangTag} code=${item.language} />${item.channel || languageName(item.language)}${item.casters.length > 0 && html`<small>${item.casters.slice(0, 2).join(", ")}</small>`}
          </button>`,
        )}
      </div>
      <small class="hint">${t(current?.match ? "pc.casters.same" : "pc.casters.start")}</small>`}
    <${OtherDays} playing=${playing} busy=${busy} onSwitch=${onSwitch} />
  </div>`;
}

/**
 * The same for the player inside the page: `time` is a ref with where the video is. The match on in the middle
 * (tapped, every match of the day), the one before and the next at its sides. Nothing for a video of no
 * championship.
 */
export function JumpStrip({ url, time, seek, onSwitch }) {
  const playing = usePlaying(url);
  const [, tick] = useState(0);
  const [open, setOpen] = useState(false);
  const [revealed, setRevealed] = useState(() => new Set());
  const session = playing?.kind === "session" ? playing.sessions.find((item) => item.id === playing.id) : null;
  useEffect(() => {
    if (!session) return undefined;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [session?.id]);
  if (!session) return null;
  const hidden = !store.esports?.spoilers;
  const shown = chaptersShown(session.chapters, hidden);
  const { index, now, prev, next } = placeIn(shown, time.current);
  if (!shown.length && !playing.before && !playing.after) return null;
  const covered = now?.a && hidden && now.spoiler && !revealed.has(now.match);
  const title = !now ? playing.tournament.name : covered ? t("esports.tn.match_n", { n: index + 1 }) : now.a ? `${now.a} vs ${now.b}` : now.title;
  const key = (icon, label, act) => html`<button type="button" class="player-btn" disabled=${!act} aria-label=${label} title=${label} onClick=${act}><${Icon} name=${icon} /></button>`;
  const day = playing.day && playing.days ? t("esports.tl.day_of", { n: playing.day, total: playing.days }) : playing.tournament.name;
  return html`<div class=${`player-jumps${open ? " open" : ""}`} role="group" aria-label=${t("pc.session.matches")}>
    ${open && html`<div class="player-matches">
      <${Chapters} chapters=${session.chapters} hidden=${hidden} revealed=${revealed} onReveal=${(id) => setRevealed((all) => new Set(all).add(id))} current=${now?.at ?? null}
        onJump=${(at) => { setOpen(false); seek(at); }} />
      <${OtherDays} playing=${playing} busy=${false} onSwitch=${(to) => onSwitch(to)} />
    </div>`}
    <div class="player-jump-bar">
      ${key("prev", t("pc.session.prev"), prev ? () => seek(prev.at) : null)}
      <button type="button" class="player-match" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
        <small>${day}</small><b>${title}</b><${Icon} name=${open ? "down" : "up"} />
      </button>
      ${next || !playing.after
        ? key("next", t("pc.session.next"), next ? () => seek(next.at) : null)
        : key("forward", t("esports.tl.next_day"), () => onSwitch(playing.after.url))}
    </div>
  </div>`;
}
