// The Windows PC plugged into a TV, as a part of that TV's block (views/tv.js; the server's pc.py and
// its agent in pc_agent/). While the TV shows the PC's input the TV's remote is the PC's (PcRemote:
// what Chrome plays, the video and the screen, «Volver como estaba»; the volume is the TV's one bar). What is opened on it comes from the TV's «Esports» tab
// (views/esports.js) or from a pasted link. With no PC yet, the TV's panel pairs one: a one-time
// code in a PowerShell line (AddPc, Pairing).
//
// Without spoilers (the shield, on for what Esports opens): the TV shows the video alone, none of the
// site's bar, length or suggestions. The remote shows times only on explicit request.
// «Tabla» shows where the competition of what is on screen stands, here and on the TV at once, and «Hoy»
// today's matches with a summary of what is on (watch-boards.js, shared with the Apple TV). While one of
// them is on the TV its tile is pressed, and a tap takes it off the TV.
// When what is on is a session of a tournament the house explored (esports-tournaments.js), the remote
// lists its matches to jump to (the video moves there without loading again) and the same day with
// other casters, in Spanish or English. Any other long broadcast gets its matches found by the PC while it
// plays (PcMatches): a bar of blocks, one per match, to jump between them.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { LiveMark, useNow } from "../blocks.js";
import { matchLine, matchOnAir, versus } from "../esports-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, store, toast } from "../store.js";
import { pcInputNotice, showsPc } from "../pc-input.js";
import "../strings-pc.js";
import { Chapters, LangTag, chaptersShown, clockLabel, languageName } from "./esports-tournaments.js";
import { SteamRemote, gameName } from "./games.js";
import { MacSettings } from "./mac-games.js";
import { UsbChip, UsbSettings, usbOf } from "./usb.js";
import { FloatingMenu, useHoldMenu } from "./quick-actions.js";
import { episodeOf } from "../embed.js";
import { Timeline } from "./timeline.js";
import { PcBoards } from "./watch-boards.js";

export const pcsOf = () => store.pc?.pcs || [];
/** The PC plugged into this TV, if one is paired. */
export const pcOf = (appliance) => pcsOf().find((pc) => pc.tv === appliance.id) || null;

/** The TV keeps sending live input changes even while its PC sleeps. */
export function pcShown(pc) {
  return showsPc(pc, pc?.media && store.states?.[pc.media]);
}
const api = (pc, what) => `api/pc/${encodeURIComponent(pc.id)}/${what}`;

/** Where what Chrome shows comes from: «Twitch», «YouTube», or its host. */
export function pcSite(pc) {
  const url = pc?.state?.page?.url || "";
  if (/twitch\.tv/i.test(url)) return "Twitch";
  if (/youtu\.?be/i.test(url)) return "YouTube";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

/** What Chrome shows, by its name: the page's title without the site's tail («lvpes - Twitch»). */
export function pcTitle(pc) {
  const page = pc?.state?.page;
  if (!page) return null;
  if (page.shield) return t(page.video?.ended ? "pc.ended" : "pc.shield");
  return (page.title || "").replace(/\s*[-–|]\s*(Twitch|YouTube)\s*$/i, "").replace(/^\(\d+\)\s*/, "").trim() || page.url || null;
}

/** A PC that is not connected: waking up, asleep (put to sleep from here), or off or out of reach. */
export const offLabel = (pc) =>
  t(pc.waking ? "pc.state.waking" : pc.missed ? "pc.state.missed" : pc.asleep ? "pc.asleep" : "pc.offline");

/**
 * Whether Atalaya can switch the PC on from the network, and what is missing when it cannot, from what
 * its agent read (power.py): a card on a cable, allowed to wake it, waking on a magic packet.
 */
export function wakeHint(pc) {
  const cards = pc.power?.cards;
  if (!Array.isArray(cards)) return { ok: null, text: t("pc.wake.unread") };
  const wired = cards.find((card) => card.wired && card.up);
  if (!wired) return { ok: false, text: t("pc.wake.wifi") };
  if (!wired.armed) return { ok: false, text: t("pc.wake.armed", { card: wired.name }) };
  if (wired.magic === false) return { ok: false, text: t("pc.wake.magic", { card: wired.name }) };
  if (wired.saving?.length) return { ok: false, text: t("pc.wake.saving", { card: wired.name, saving: wired.saving.join(", ") }) };
  if (pc.missed) return { ok: false, text: t("pc.wake.missed") };
  return { ok: true, text: t("pc.wake.ready", { card: wired.name }) };
}

/** Whether the PC can be put to sleep: Windows did not say it cannot. */
const sleeps = (pc) => pc.power?.sleep !== "none";

/** What the PC is up to in a few words, for the TV's line: the stream on the TV, on, or off. */
export function pcSummary(pc) {
  if (!pc) return "";
  if (!pc.online) return offLabel(pc);
  const title = pcTitle(pc);
  if (title && pcShown(pc)) return t("pc.playing", { title });
  const game = gameName(pc);
  if (game) return t("pc.gaming", { name: game });
  return pcShown(pc) ? t("pc.on_tv") : t("pc.online");
}

/** Put an address on the TV through its PC: the TV on the PC's input, Chrome at full screen (`shield`: the video alone). */
export async function watchOnPc(pc, url, { shield = false } = {}) {
  toast(t("pc.opening"));
  const answer = await post(api(pc, "watch"), { url, shield });
  const notice = pcInputNotice(answer);
  if (notice) toast(t(notice));
  else if (shield && answer.opened?.fullscreen === false) toast(t("pc.not_started"));
  return answer;
}

/** A video on the TV from a moment (a match inside a whole broadcast): moved there when it is on, else opened there. */
export async function seekOnPc(pc, url, at) {
  const answer = await post(api(pc, "seek_to"), { url, at });
  const notice = pcInputNotice(answer);
  if (notice) toast(t(notice));
  return answer;
}

// ---- pairing ------------------------------------------------------------------------------------

/** Ask for a one-time code: the TV's panel then shows the line to paste (Pairing). */
export function startPairing() {
  return post("api/pc/pairing", {})
    .then((answer) => {
      store.pc = { ...(store.pc || { pcs: [] }), pairing: { code: answer.code, until: answer.until }, command: answer.command };
    })
    .catch((error) => toast(error.message));
}

/** The TV panel's invitation, while no PC is paired. */
export function AddPc() {
  if (pcsOf().length || store.mode === "demo") return null;
  if (store.pc?.pairing) return html`<${Pairing} />`;
  return html`<div class="pc-add">
    <small>${t("pc.add.hint")}</small>
    <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="laptop" />${t("pc.add")}</button>
  </div>`;
}

function Copyable({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = () =>
    navigator.clipboard
      ?.writeText(text)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
      })
      .catch(() => toast(text));
  return html`<div class="pc-command">
    <code>${text}</code>
    <button type="button" class="btn small" onClick=${copy}><${Icon} name=${copied ? "check" : "copy"} />${t(copied ? "pc.copied" : "pc.copy")}</button>
  </div>`;
}

/** No PC yet: the one line to paste in PowerShell, with a code good for ten minutes. */
function Pairing() {
  const pairing = store.pc?.pairing;
  const now = useNow(1000);
  const left = pairing ? Math.max(0, Math.round(pairing.until - now / 1000)) : 0;
  const command = pairing && (store.pc.command || `irm http://${location.host}/pc/install.ps1?code=${pairing.code} | iex`);
  const cancel = () => post("api/pc/pairing", undefined, "DELETE").catch(() => {});
  return html`<div class="card pc-pair">
    <span class="appliance-icon"><${Icon} name="laptop" /></span>
    <h2>${t("pc.pair.title")}</h2>
    <p>${t("pc.pair.lead")}</p>
    ${left > 0
      ? html`<ol>
            <li>${t("pc.pair.step1")}</li>
            <li>${t("pc.pair.step2")}<${Copyable} text=${command} /></li>
            <li>${t("pc.pair.step3")}</li>
          </ol>
          <small class="hint">${t("pc.pair.until", { time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` })}</small>
          <div class="pc-row">
            <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="refresh" />${t("pc.pair.again")}</button>
            <button type="button" class="btn small quiet" onClick=${cancel}><${Icon} name="x" />${t("pc.pair.cancel")}</button>
          </div>`
      : html`<small class="hint">${t("pc.pair.expired")}</small>
          <div class="pc-row">
            <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="plus" />${t("pc.pair.again")}</button>
            <button type="button" class="btn small quiet" onClick=${cancel}><${Icon} name="x" />${t("pc.pair.cancel")}</button>
          </div>`}
  </div>`;
}

// ---- what the PC does ---------------------------------------------------------------------------

/** The PC's orders, each saying when it fails; `busy` names the one under way. */
export function usePc(pc) {
  const [busy, setBusy] = useState(null);
  const run = (path, body = {}, done = null) => {
    navigator.vibrate?.(8);
    setBusy(path);
    return post(api(pc, path), body)
      .then((answer) => {
        const notice = pcInputNotice(answer);
        if (notice) toast(t(notice));
        else if (done) toast(done);
        return answer;
      })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  return {
    busy,
    retry: (url) => run("watch", { url, shield: true }),
    media: (action) => post(api(pc, "media"), { action }).catch((error) => toast(error.message)),
    seek: (seconds) => post(api(pc, "seek"), { seconds }).catch((error) => toast(error.message)),
    speed: (rate) => post(api(pc, "speed"), { rate }).catch((error) => toast(error.message)),
    shield: (on) => post(api(pc, "shield"), { on }).catch((error) => toast(error.message)),
    key: (key) => post(api(pc, "key"), { key }).catch((error) => toast(error.message)),
    back: () => run("back", {}, t("pc.back.done")),
    wake: () => run("wake", {}, t("pc.waking")),
    sleep: () => run("sleep", {}, t("pc.sleeping")),
    show: () => run("show"),
    stash: () => run("stash"),
    close: () => run("close"),
  };
}

/** Whether there is something to put back: the TV as it was, windows put away, or Chrome open. */
const canGoBack = (pc) => !!(pc.before || pc.state?.stashed > 0 || pc.state?.page);

function BackButton({ pc, orders, small = false }) {
  if (!canGoBack(pc)) return null;
  return html`<button type="button" class=${`btn pc-back${small ? " small" : ""}`} disabled=${orders.busy === "back"} onClick=${orders.back}>
    <${Icon} name="repeat" />${t("pc.back")}
  </button>`;
}

// The computer's keys that drive the PC's video while its remote is on screen: [order, argument].
const KEYBOARD = { " ": ["media", "play_pause"], ArrowLeft: ["seek", -10], ArrowRight: ["seek", 10], m: ["media", "mute"], f: ["media", "fullscreen"] };
const SHIFTED = { ArrowLeft: ["seek", -120], ArrowRight: ["seek", 120] };
// The bigger jumps (the small ones are by the play button) and the speeds: none says what is left.
const JUMPS = [-600, -120, -30, 30, 120, 600];
const RATES = [1, 1.25, 1.5, 2, 4];
const jumpLabel = (seconds) => `${seconds > 0 ? "+" : "−"}${Math.abs(seconds) >= 60 ? `${Math.abs(seconds) / 60} min` : `${Math.abs(seconds)} s`}`;
const rateLabel = (rate) => `${rate.toLocaleString(effectiveLang())}×`;

/** The video's address without its moment: what names the session the remote asks about. */
const bareUrl = (url) => {
  try {
    const link = new URL(url);
    link.searchParams.delete("t");
    return link.toString();
  } catch {
    return url || "";
  }
};

const asked = new Map(); // address -> [until, answer]: the hero and the remote ask once between them

function askPlaying(bare) {
  const kept = asked.get(bare);
  if (kept && kept[0] > Date.now()) return kept[1];
  const answer = getJson(`api/esports/playing?url=${encodeURIComponent(bare)}`).then((found) => found.playing || null);
  asked.set(bare, [Date.now() + 60_000, answer]);
  answer.catch(() => asked.delete(bare));
  return answer;
}

/** Which tournament's session or broadcast is on the TV (esports_tournaments.py), asked again when the video changes. */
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

/**
 * What the TV shows, as a card: where it comes from, its name (the match, the session, or the page's
 * title), how far into it the video is (never how much is left) and, for a known session, its casters.
 */
// A broadcast this far behind its live edge is being watched late: its mark says by how much.
const BEHIND_SECONDS = 90;
/** 12 min, 1 h 05 min: how far behind the live edge a broadcast is watched; null at the edge. */
export function behindWords(video) {
  const behind = video?.live ? video.behind : null;
  if (typeof behind !== "number" || behind < BEHIND_SECONDS) return null;
  const minutes = Math.round(behind / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

function NowPlaying({ pc, page, video, site, playing, now }) {
  const on = !page.shield && matchOnAir(page.url, now);
  const session = playing?.kind === "session" ? playing.sessions.find((item) => item.id === playing.id) : null;
  const broadcast = playing?.kind === "broadcast" ? playing.broadcasts.find((item) => item.id === playing.id) : null;
  const title = session ? session.title || playing.tournament.name : on ? versus(on.match) : broadcast ? broadcast.name : pcTitle(pc);
  const line = session || broadcast ? playing.tournament.name : on ? matchLine(on.match) : null;
  const casters = (session || broadcast)?.casters || [];
  const language = (session || broadcast)?.language;
  const time = video && !video.live && typeof video.time === "number" ? video.time : null;
  return html`<div class=${`pc-now ${(site || "").toLowerCase()}${video && !video.paused ? " playing" : ""}`}>
    <span class=${`tv-mark pc-mark ${(site || "").toLowerCase()}`}><${Icon} name=${site === "YouTube" ? "play" : site === "Twitch" ? "gamepad" : "monitor"} /></span>
    <span class="pc-now-text">
      <small>${[site, line].filter(Boolean).join(" · ")}${video?.live && html` <${LiveMark} label=${behindWords(video) ? t("pc.live_behind", { time: behindWords(video) }) : undefined} quiet=${!!behindWords(video)} />`}</small>
      <b>${title || t("pc.nothing")}</b>
      ${(casters.length > 0 || language) &&
      html`<small class="pc-now-casters"><${Icon} name="mic" /><${LangTag} code=${language} on />${casters.join(", ") || languageName(language)}</small>`}
    </span>
    ${time !== null && html`<span class="pc-now-time" title=${t("pc.elapsed")}>${clockLabel(time)}</span>`}
  </div>`;
}

/**
 * A known session on the TV: its matches to jump to (the one on marked), the next and the previous
 * match, and the same day with other casters. A known live broadcast: the other languages' channels.
 */
function PcSession({ pc, page, video, playing, busy, onJump, onSwitch }) {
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
  const current = time === null ? null : [...shown].reverse().find((chapter) => chapter.at <= time + 3) || null;
  const next = time === null ? shown[0] : shown.find((chapter) => chapter.at > time + 3);
  const index = current ? shown.indexOf(current) : -1;
  // Back: to the start of this match, or to the one before when it has only just begun.
  const back = current && time - current.at < 20 ? shown[index - 1] : current;
  const others = playing.sessions.filter((item) => item.id !== session.id);
  if (!shown.length && !others.length) return null; // no chapters: the matches found by looking say them (PcMatches)
  // The same match with other casters: its chapter in the other session, else that session's start.
  const sameMoment = (other) => {
    const chapter = current?.match && other.chapters.find((item) => item.match === current.match);
    return chapter ? chapter.at : 0;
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
  </div>`;
}

/** What names one video in its address (YouTube's v=…, Twitch's videos/…), like the server's video_mark. */
function videoMark(url) {
  try {
    const link = new URL(url);
    const host = link.hostname.replace(/^(www|m)\./, "");
    const path = link.pathname.split("/").filter(Boolean);
    if (host === "youtube.com" && path[0] === "watch") return `yt:${link.searchParams.get("v") || ""}`;
    if (host === "youtu.be" && path[0]) return `yt:${path[0]}`;
    if (host === "twitch.tv" && path[0] === "videos" && path[1]) return `tv:${path[1]}`;
  } catch {
    // not an address
  }
  return null;
}

/** The matches found inside the broadcast on the TV (live_matches.py), asked again while they are looked for.
 * A failed ask keeps what was known and tries again later, each time a little later; a new video starts afresh. */
function useMatches(pc, url) {
  const [found, setFound] = useState(null);
  const bare = url ? bareUrl(url) : "";
  useEffect(() => {
    setFound(null);
    if (!bare || !pc.online) return undefined;
    let alive = true;
    let timer = 0;
    let failures = 0;
    const ask = () =>
      getJson(api(pc, "matches"))
        .then((answer) => {
          if (!alive) return;
          failures = 0;
          setFound(answer);
          // While they are looked for, often; then now and then (a live stream's new part is looked at again).
          if (answer.state !== "off") timer = setTimeout(ask, answer.state === "looking" ? 6_000 : 60_000);
        })
        .catch(() => {
          if (!alive) return;
          failures += 1;
          timer = setTimeout(ask, Math.min(60_000, 4_000 * 2 ** failures));
        });
    ask();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [pc.id, pc.online, bare]);
  return found;
}

/** A match's two sides, face to face. */
const Sides = ({ teams }) =>
  html`<span class="pc-match-sides"><b>${teams[0]}</b><i>${t("pc.matches.vs")}</i><b>${teams[1]}</b></span>`;

/**
 * The matches inside a long broadcast, found by the PC while it plays (live_matches.py). A thick bar of
 * segments all the same size (a segment's length would say how a series went): the ones seen filled, the
 * one on lit, the ones to come empty, and on a live stream «En directo» at the end. Under it, the match on
 * screen. A tap on a segment opens it below, to go there or not; with spoilers hidden, a match still to
 * come says only its number until it is asked to show its sides.
 */
export function PcMatches({ pc, page, video, busy, onJump, onSwitch }) {
  const found = useMatches(pc, page?.url);
  const [picked, setPicked] = useState(null); // the segment opened: an index, or "live"
  const [shown, setShown] = useState(() => new Set()); // matches to come whose sides were asked for
  const hidden = !store.esports?.spoilers;
  const items = found?.blocks || [];
  const key = items.map((block) => block.at).join(",");
  useEffect(() => setPicked(null), [found?.url, key]);
  if (!found || found.state === "off") return null;
  const looking = found.state === "looking";
  if (!items.length && !looking) return null;
  const onRecording = !!videoMark(page.url) && videoMark(page.url) === videoMark(found.url);
  const onLive = !onRecording && !!found.live;
  const time = onRecording && typeof video?.time === "number" ? video.time : null;
  let current = -1;
  if (onLive) current = items.length;
  else if (time !== null) current = items.findLastIndex((block) => block.at <= time + 3);
  const next = items[current + 1];
  // Back: to the start of this match, or to the one before when it has only just begun; from the live picture, the last one.
  let back = null;
  if (onLive) back = items[items.length - 1] || null;
  else if (current >= 0) back = time - items[current].at < 20 ? items[current - 1] || null : items[current];
  const masked = (index) => hidden && index > current + 1 && index > 0 && !shown.has(items[index].at);
  const go = (block) => {
    setPicked(null);
    onJump(found.url, block.at);
  };
  const toggle = (which) => {
    navigator.vibrate?.(6);
    setPicked((now) => (now === which ? null : which));
  };
  const on = current >= 0 && current < items.length ? items[current] : null;
  const open = typeof picked === "number" ? items[picked] : null;
  return html`<div class="pc-session pc-matches">
    <div class="pc-session-head">
      <${Icon} name="list" /><b>${t("pc.matches.title")}</b>
      ${items.length > 0 && html`<span class="pc-matches-count">${items.length}</span>`}
      <span class="grow"></span>
      ${looking && html`<small class="pc-matches-looking" role="status"><span class="pc-matches-dot"></span>${t(items.length ? "pc.matches.more" : "pc.matches.looking")}</small>`}
      ${items.length > 0 &&
      html`<button type="button" class="round" disabled=${busy || !back} aria-label=${t("pc.session.prev")} title=${t("pc.session.prev")} onClick=${() => back && go(back)}><${Icon} name="prev" /></button>
        <button type="button" class="round" disabled=${busy || !next || onLive} aria-label=${t("pc.session.next")} title=${t("pc.session.next")} onClick=${() => next && go(next)}><${Icon} name="next" /></button>`}
    </div>
    <div class="pc-matches-bar" role="group" aria-label=${t("pc.matches.title")}>
      ${items.map((block, index) => {
        const state = index < current ? "seen" : index === current ? "on" : "later";
        const label = masked(index) ? t("pc.matches.number", { n: index + 1 }) : block.teams.join(" – ");
        return html`<button type="button" key=${block.at} class=${`pc-seg ${state}${picked === index ? " picked" : ""}`} aria-expanded=${String(picked === index)} aria-current=${index === current ? "true" : undefined} aria-label=${t("pc.matches.seg", { n: index + 1, name: label })} disabled=${busy} onClick=${() => toggle(index)}></button>`;
      })}
      ${looking && html`<span class="pc-seg looking" aria-hidden="true"></span>`}
      ${found.live && html`<button type="button" class=${`pc-seg live${onLive ? " on" : ""}${picked === "live" ? " picked" : ""}`} aria-expanded=${String(picked === "live")} aria-label=${t("pc.matches.live")} disabled=${busy} onClick=${() => toggle("live")}><span class="pc-live-dot"></span></button>`}
    </div>
    ${picked === null &&
    html`<div class="pc-matches-now">
      ${on
        ? html`<small>${t("pc.matches.now", { n: current + 1, of: items.length })}${on.game ? ` · ${on.game}` : ""}</small><${Sides} teams=${on.teams} />`
        : onLive
          ? html`<small>${t("pc.matches.on_live")}</small>${items.length > 0 && html`<span class="hint">${t("pc.matches.tap")}</span>`}`
          : items.length > 0
            ? html`<small>${t("pc.matches.before")}</small><span class="hint">${t("pc.matches.tap")}</span>`
            : html`<span class="hint">${t("pc.matches.looking_long")}</span>`}
    </div>`}
    ${open &&
    html`<div class="pc-matches-pick" role="dialog" aria-label=${t("pc.matches.seg", { n: picked + 1, name: "" })}>
      <small>${t("pc.matches.which", { n: picked + 1, of: items.length })}${open.game && !masked(picked) ? ` · ${open.game}` : ""}${picked === current ? ` · ${t("pc.matches.on_now")}` : ""}</small>
      ${masked(picked)
        ? html`<button type="button" class="pc-matches-reveal" onClick=${() => setShown((all) => new Set(all).add(open.at))}><${Icon} name="eye" />${t("pc.matches.reveal")}</button>`
        : html`<${Sides} teams=${open.teams} />`}
      <div class="pc-matches-actions">
        <button type="button" class="btn small" onClick=${() => setPicked(null)}>${t("pc.matches.cancel")}</button>
        <button type="button" class="btn small primary" disabled=${busy} onClick=${() => go(open)}><${Icon} name="play" />${t(picked === current ? "pc.matches.restart" : "pc.matches.go_there")}</button>
      </div>
    </div>`}
    ${picked === "live" &&
    html`<div class="pc-matches-pick">
      <small>${t("pc.matches.live")}</small>
      <span class="hint">${t(onLive ? "pc.matches.on_live" : "pc.matches.back_live")}</span>
      <div class="pc-matches-actions">
        <button type="button" class="btn small" onClick=${() => setPicked(null)}>${t("pc.matches.cancel")}</button>
        <button type="button" class="btn small primary" disabled=${busy || onLive || !found.channel} onClick=${() => {
          setPicked(null);
          onSwitch(found.channel, null);
        }}><${Icon} name="antenna" />${t("pc.matches.to_live")}</button>
      </div>
    </div>`}
  </div>`;
}

/** Whether the known session on the TV lists its matches itself (its chapters); else they are found by looking. */
function sessionChapters(playing) {
  if (playing?.kind !== "session") return false;
  const session = playing.sessions.find((item) => item.id === playing.id);
  return !!session && chaptersShown(session.chapters, !store.esports?.spoilers).length > 0;
}

/** A switch of the remote as a tile: its icon over its name, lit while it is on. */
const Tile = ({ icon, label, pressed, title, onClick, disabled = false }) =>
  html`<button type="button" class="pc-tile" aria-pressed=${pressed === undefined ? undefined : String(!!pressed)} title=${title || label} disabled=${disabled} onClick=${onClick}>
    <${Icon} name=${icon} /><span>${label}</span>
  </button>`;

function MotionButton({ pc, settings = false }) {
  const [busy, setBusy] = useState(false);
  const on = !!pc.lsfg;
  const toggle = () => {
    setBusy(true);
    post(`api/pc/${encodeURIComponent(pc.id)}`, { lsfg: !on }, "PUT")
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return html`<button type="button" class=${settings ? "chip" : "pc-tile"}
    aria-pressed=${String(on)} title=${t("pc.lsfg.hint")} disabled=${busy} onClick=${toggle}>
    <${Icon} name="layers" /><span>LSFG 4.0</span>
  </button>`;
}

function MotionNote({ pc }) {
  const motion = pc.state?.lsfg;
  if (!pc.lsfg || !motion) return null;
  const status = motion.status === "off" ? "waiting" : motion.status;
  return html`<small class="hint pc-note pc-motion" role="status"><${Icon} name="layers" />${t(`pc.lsfg.${status}`, { hz: motion.hz })}</small>`;
}

const SCALERS = {
  auto: "sparkles", balanced_sharp: "star", performance_sharp: "eye", balanced: "layers",
  performance: "bolt", detail: "sparkles", temporal: "layers", vsr: "monitor", natural: "power",
};

/** A tap toggles the last choice. Hold and slide, like the TV sound output. */
function UpscaleButton({ pc, settings = false, note = null }) {
  const [busy, setBusy] = useState(false);
  const state = pc.state?.upscale;
  const enabled = pc.upscale !== false;
  const selected = enabled ? pc.scaler || "auto" : "natural";
  const waiting = busy || state?.moving || state?.restarting;
  const apply = (body) => {
    if (waiting) return;
    setBusy(true);
    post(`api/pc/${encodeURIComponent(pc.id)}`, body, "PUT")
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  const pick = (id) => apply(id === "natural" ? { upscale: false } : { upscale: true, scaler: id });
  const [menu, hold, close, show] = useHoldMenu(pick, !waiting);
  const actions = Object.entries(SCALERS)
    .filter(([id]) => ["auto", "natural", "vsr"].includes(id)
      || (pc.state?.player?.mpv && (state?.models || ["performance"]).includes(id)))
    .map(([id, icon]) => ({
      id, icon, kind: `scaler ${id}`, checked: selected === id,
      label: t(`pc.upscale.${id}`), place: t(`pc.upscale.${id}.hint`),
    }));
  const title = t(note ? "pc.upscale.choose" : "pc.upscale.hint");
  const mode = t(`pc.upscale.${selected}`);
  return html`<button
    type="button" class=${note ? "hint pc-note pc-upscale" : `${settings ? "chip" : "pc-tile"} pc-scaler`}
    aria-pressed=${note ? undefined : String(enabled)} aria-haspopup="menu" aria-expanded=${String(!!menu)}
    aria-label=${note ? `${title} · ${note}` : `${t("pc.upscale")} · ${mode}`} title=${title} disabled=${waiting}
    ...${hold}
    onKeyDown=${(event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        event.stopPropagation();
        show(event.currentTarget);
      }
    }}
    onClick=${(event) => note ? show(event.currentTarget) : apply({ upscale: !enabled })}
  >
    <${Icon} name="sparkles" /><span>${note || t("pc.upscale")}${settings ? ` · ${mode}` : ""}</span>
    ${note && html`<${Icon} name="chevron" />`}
  </button>
  ${menu && html`<${FloatingMenu}
    actions=${actions} anchor=${menu.anchor} active=${menu.active} held=${menu.held}
    label=${t("pc.upscale")} width=${Math.min(320, innerWidth - 24)}
    onPick=${(id) => { close(); pick(id); }} onClose=${close}
  />`}`;
}

/** Keep the requested preference separate from the filter mpv kept after watching dropped frames. */
export function upscaleSaid(pc, video) {
  const state = pc.state?.upscale;
  if (!state?.nvidia) return null;
  if (state.moving || state.restarting) return t("pc.upscale.changing");
  if (pc.upscale === false) return t("pc.upscale.natural.hint");
  const from = video?.height;
  const to = video?.screen;
  if (!from || !to || video.ad) return null;
  if (from >= to) return t("pc.upscale.native", { from });
  const mpv = pc.state?.page?.player === "mpv";
  const mode = mpv ? state.applied || (pc.scaler === "auto" ? "performance" : pc.scaler) : "vsr";
  if (mpv && state.limited && (!state.applied || mode === "natural")) return t("pc.upscale.limited");
  if (mode === "natural") return t("pc.upscale.natural.hint");
  if (mpv && state.applied === null) return t("pc.upscale.changing");
  if (mode === "vsr") {
    if (state.driver === 0) return t("pc.upscale.driver_off");
    if (from > 1440) return t("pc.upscale.native", { from });
    if (from < 360) return t("pc.upscale.small", { from });
    if (!mpv && state.chrome === false) return t("pc.upscale.inactive");
  }
  if (!mode) return null;
  const info = t(mpv && state.limited ? "pc.upscale.fallback" : "pc.upscale.output", { mode: t(`pc.upscale.${mode}`), from, to });
  if (!mpv || video.paused || !Number.isInteger(state.recent_drops)) return info;
  return info + " · " + t("pc.upscale.drops", { count: state.recent_drops });
}

/**
 * The TV's remote while it drives the PC: the video Chrome shows and its screen (the volume is the
 * TV's one bar, above). With the PC off it offers to wake it; with the TV elsewhere, to put the PC on it.
 */
export function PcRemote({ pc }) {
  const orders = usePc(pc);
  const now = useNow();
  const [board, setBoard] = useState(null);
  const [jumping, setJumping] = useState(false);
  const page = pc.state?.page;
  const video = page?.video;
  const shielded = !!page?.shield;
  const site = pcSite(pc);
  const inMpv = page?.player === "mpv";
  const playing = usePlaying(page?.url);
  // Twitch keeps no past of a live stream: no jumps back, and nothing to speed through.
  const seekable = !(video?.live && site === "Twitch");
  const episode = page?.url && !video?.live && !video?.ad && Number.isFinite(video?.time) ? episodeOf(page.url) : null;
  const elapsed = useRef(0);
  elapsed.current = video?.time ?? 0;
  const skipAds = (on) => post(`api/pc/${encodeURIComponent(pc.id)}`, { skip_ads: on }, "PUT").catch((error) => toast(error.message));
  const upscaling = pc.state?.upscale;
  const player = (name) => post(`api/pc/${encodeURIComponent(pc.id)}`, { player: name }, "PUT").catch((error) => toast(error.message));
  const upscaleNote = upscaleSaid(pc, video);
  // The board on the TV now, as the PC says it (agent 0.9.2): its tile is pressed, and a tap takes it off the TV.
  const boardTile = (name, icon, view) => {
    const shown = page?.layer === view;
    const hide = () => post(api(pc, "board"), { view: "hide" }).catch((error) => toast(error.message));
    return html`<${Tile} icon=${icon} label=${t(`pc.board.${name}`)} title=${shown ? t("pc.board.off_tv") : null} pressed=${shown} onClick=${() => (shown ? hide() : setBoard(name))} />`;
  };
  const jump = (url, at) => {
    if (jumping) return;
    setJumping(true);
    navigator.vibrate?.(8);
    seekOnPc(pc, url, at)
      .catch((error) => toast(error.message))
      .finally(() => setJumping(false));
  };
  const switchTo = (url, at) => {
    if (jumping) return;
    setJumping(true);
    const done = at ? seekOnPc(pc, url, at) : watchOnPc(pc, url, { shield: shielded || !!playing });
    done.catch((error) => toast(error.message)).finally(() => setJumping(false));
  };
  useEffect(() => {
    if (!page || board || !pc.online) return undefined;
    const onKey = (event) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.target?.closest?.("input, textarea, select, [contenteditable], .sheet")) return;
      if (event.key === "t") {
        event.preventDefault();
        setBoard("table");
        return;
      }
      const order = (event.shiftKey && SHIFTED[event.key]) || KEYBOARD[event.key];
      if (!order) return;
      if (event.key === " " && event.target?.closest?.("button, a")) return;
      event.preventDefault();
      orders[order[0]](order[1]);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [pc.id, !!page, pc.online, board]);
  const round = (action, icon, label, extra = "") =>
    html`<button type="button" class=${`pad-key round ${extra}`} aria-label=${label} title=${label} onClick=${() => orders.media(action)}><${Icon} name=${icon} /></button>`;
  const step = (seconds, icon, label) =>
    html`<button type="button" class="pad-key round" aria-label=${label} title=${label} onClick=${() => orders.seek(seconds)}><${Icon} name=${icon} /></button>`;
  if (!pc.online) {
    return html`<div class=${`tv-remote-off${pc.waking ? " waking" : ""}`}>
      <span class="appliance-icon"><${Icon} name=${pc.asleep && !pc.waking ? "moon" : "monitor"} /></span>
      <small>${offLabel(pc)}</small>
      ${pc.missed && html`<small class="hint">${wakeHint(pc).ok === false ? wakeHint(pc).text : t("pc.wake.missed")}</small>`}
      ${pc.wakes && !pc.waking && html`<button type="button" class="btn small" disabled=${orders.busy === "wake"} onClick=${orders.wake}><${Icon} name="power" />${t("pc.wake")}</button>`}
    </div>`;
  }
  return html`<div class="pc-remote">
    ${usbOf(pc) && pc.usb_keep !== false && html`<div class="pc-usb"><${UsbChip} pc=${pc} /></div>`}
    ${!pcShown(pc) &&
    html`<div class="tv-remote-off">
      <span class="appliance-icon"><${Icon} name="monitor" /></span>
      <small>${t("pc.not_on_tv")}</small>
      <button type="button" class="btn small" disabled=${orders.busy === "show"} onClick=${orders.show}><${Icon} name="input" />${t("pc.show")}</button>
    </div>`}
    ${page
      ? html`<${NowPlaying} pc=${pc} page=${page} video=${video} site=${site} playing=${playing} now=${now} />
          ${page.blocked === "consent" && html`<small class="hint pc-note" role="status">${t("pc.consent")}</small>`}
          ${page.blocked === "offline" && html`<small class="hint pc-note" role="status">${t("pc.channel_offline")}</small>`}
          ${page.blocked === "error" && html`<div class="pc-row">
            <small class="hint pc-note" role="status">${t("pc.not_started")}</small>
            <button type="button" class="btn small" disabled=${!!orders.busy} onClick=${() => orders.retry(page.url)}><${Icon} name="refresh" />${t("pc.retry")}</button>
          </div>`}
          ${video?.ad && html`<small class="hint pc-note pc-ad" role="status"><${Icon} name="info" />${t(pc.skip_ads && site !== "Twitch" ? "pc.ad.skipping" : "pc.ad")}</small>`}
          ${episode && /^(yt|tv):/.test(episode) && html`<${Timeline} key=${pc.id + episode} episode=${episode}
            time=${elapsed} busy=${jumping} seek=${(at) => jump(page.url, at)} />`}
          <div class="pc-transport">
            ${seekable && step(-10, "rewind", t("pc.key.back10"))}
            ${round("play_pause", video?.ended ? "repeat" : video && !video.paused ? "pause" : "play", t(video?.ended ? "pc.replay" : "pc.key.play_pause"), "big")}
            ${seekable && step(10, "forward", t("pc.key.fwd10"))}
          </div>
          ${seekable &&
          html`<div class="pc-jumps" role="group" aria-label=${t("pc.jumps")}>
            ${JUMPS.map(
              (seconds) => html`<button type="button" key=${seconds} class=${`pc-jump${seconds > 0 ? " fwd" : ""}`} aria-label=${t(seconds > 0 ? "pc.jump.fwd" : "pc.jump.back", { size: jumpLabel(seconds).slice(1) })} onClick=${() => orders.seek(seconds)}>${jumpLabel(seconds)}</button>`,
            )}
          </div>`}
          <${PcSession} pc=${pc} page=${page} video=${video} playing=${playing} busy=${jumping} onJump=${jump} onSwitch=${switchTo} />
          ${!sessionChapters(playing) && html`<${PcMatches} pc=${pc} page=${page} video=${video} busy=${jumping} onJump=${jump} onSwitch=${switchTo} />`}
          ${seekable &&
          html`<div class="pc-speeds" role="group" aria-label=${t("pc.speed")}>
            <small>${t("pc.speed")}</small>
            <span class="pc-segments">
              ${RATES.map(
                (rate) => html`<button type="button" key=${rate} aria-pressed=${String((video?.rate || 1) === rate)} onClick=${() => orders.speed(rate)}>${rateLabel(rate)}</button>`,
              )}
            </span>
          </div>`}
          <div class="pc-tiles pc-controls">
            ${!inMpv && (shielded || site === "YouTube" || site === "Twitch") && html`<${Tile} icon="eyeoff" label=${t("pc.shield")} title=${t("pc.shield.hint")} pressed=${shielded} onClick=${() => orders.shield(!shielded)} />`}
            ${!inMpv && html`<${Tile} icon="forward" label=${t("pc.ads")} title=${t("pc.ads.hint")} pressed=${pc.skip_ads !== false} onClick=${() => skipAds(pc.skip_ads === false)} />`}
            <${Tile} icon=${video?.muted ? "mute" : "volume"} label=${t("pc.key.mute")} pressed=${!!video?.muted} onClick=${() => orders.media("mute")} />
            ${!shielded && !inMpv && html`<${Tile} icon="monitor" label=${t("pc.key.fullscreen")} onClick=${() => orders.media("fullscreen")} />`}
            ${video?.live && html`<${Tile} icon="antenna" label=${t("pc.key.live")} onClick=${() => orders.media("live")} />`}
            ${boardTile("table", "trophy", "now")}
            ${boardTile("today", "calendar", "today")}
          </div>
          <div class="pc-tiles pc-picture">
            ${upscaling?.nvidia && html`<${UpscaleButton} pc=${pc} />`}
            ${pc.state?.lsfg && html`<${MotionButton} pc=${pc} />`}
            ${inMpv && html`<${Tile} icon="monitor" label=${t("pc.player.to_chrome")} title=${t("pc.player.to_chrome.hint")} onClick=${() => player("chrome")} />`}
            ${!inMpv && pc.state?.player?.mpv && (site === "YouTube" || site === "Twitch") && html`<${Tile} icon="sparkles" label=${t("pc.player.to_mpv")} title=${t("pc.player.mpv.hint")} onClick=${() => player("mpv")} />`}
          </div>
          ${upscaleNote && html`<div role="status"><${UpscaleButton} pc=${pc} note=${upscaleNote} /></div>`}
          <${MotionNote} pc=${pc} />
          <small class="hint tv-keys-hint">${t("pc.remote.keys")}</small>
          ${board && html`<${PcBoards} pc=${pc} view=${board} onClose=${() => setBoard(null)} />`}`
      : html`${!pc.state?.steam?.game && html`<small class="hint pc-note">${t(upscaling?.restarting ? "pc.upscale.restarting" : pc.steam ? "pc.nothing.games" : "pc.nothing")}</small>`}
          <${SteamRemote} pc=${pc} />`}
  </div>`;
}

/**
 * The PC's screen, at the bottom of «Mando» with the cinema mode (tv.js): clear the screen, close
 * Chrome (or mpv), and «Volver como estaba».
 */
export function PcScreen({ pc }) {
  const orders = usePc(pc);
  const page = pc.state?.page;
  return html`<div class="pc-row pc-screen">
    ${pc.online && html`<button type="button" class="btn small" disabled=${orders.busy === "stash"} onClick=${orders.stash}><${Icon} name="layers" />${t("pc.desktop")}</button>`}
    ${page && html`<button type="button" class="btn small quiet" disabled=${orders.busy === "close"} onClick=${orders.close}><${Icon} name="x" />${t(page.player === "mpv" ? "pc.close.mpv" : "pc.close")}</button>`}
    <${BackButton} pc=${pc} orders=${orders} small />
    ${pc.online && sleeps(pc) && html`<${SleepButton} orders=${orders} />`}
  </div>`;
}

function SleepButton({ orders }) {
  return html`<button type="button" class="btn small quiet pc-sleep" disabled=${orders.busy === "sleep"} onClick=${orders.sleep}><${Icon} name="moon" />${t("pc.sleep")}</button>`;
}

/** In the PC's settings: switching it on and putting it to sleep from here, and whether it can be woken. */
function PcPower({ pc }) {
  const orders = usePc(pc);
  const hint = wakeHint(pc);
  return html`<div class="group-title"><span>${t("pc.power")}</span></div>
    <div class="pc-row pc-power">
      <span class=${`pc-power-state${pc.online ? " on" : ""}`}><${Icon} name=${pc.online ? "power" : pc.asleep ? "moon" : "monitor"} />${pc.online ? t("pc.online") : offLabel(pc)}</span>
      ${pc.online && sleeps(pc) && html`<${SleepButton} orders=${orders} />`}
      ${!pc.online && pc.wakes && !pc.waking && html`<button type="button" class="btn small" disabled=${orders.busy === "wake"} onClick=${orders.wake}><${Icon} name="power" />${t("pc.wake")}</button>`}
    </div>
    <small class=${`hint pc-wake-hint${hint.ok === false ? " warn" : ""}`}>${hint.text}</small>
    ${!sleeps(pc) && html`<small class="hint">${t("pc.cannot_sleep")}</small>`}
    ${sleeps(pc) && html`<${PcSleepSettings} pc=${pc} />`}`;
}

/** When Atalaya puts the PC to sleep by itself and wakes it: nobody using it, its TV off or on. */
function PcSleepSettings({ pc }) {
  const settle = (body) => post(`api/pc/${encodeURIComponent(pc.id)}`, body, "PUT").catch((error) => toast(error.message));
  const auto = pc.auto_sleep !== false;
  const minutes = pc.idle_minutes || 30;
  return html`<div class="chips">
      <button type="button" class="chip" aria-pressed=${String(auto)} title=${t("pc.auto_sleep.hint")} onClick=${() => settle({ auto_sleep: !auto })}>
        <${Icon} name="moon" />${t("pc.auto_sleep")}
      </button>
      <button type="button" class="chip" aria-pressed=${String(pc.sleep_tv !== false)} title=${t("pc.sleep_tv.hint")} onClick=${() => settle({ sleep_tv: pc.sleep_tv === false })}>
        <${Icon} name="tv" />${t("pc.sleep_tv")}
      </button>
      ${pc.wakes &&
      html`<button type="button" class="chip" aria-pressed=${String(pc.wake_with_tv !== false)} title=${t("pc.wake_with_tv.hint")} onClick=${() => settle({ wake_with_tv: pc.wake_with_tv === false })}>
        <${Icon} name="power" />${t("pc.wake_with_tv")}
      </button>`}
    </div>
    ${auto &&
    html`<div class="chips" role="group" aria-label=${t("pc.auto_sleep.after")}>
        <small>${t("pc.auto_sleep.after")}</small>
        ${[15, 30, 60, 120].map((n) => html`<button type="button" key=${n} class="chip small" aria-pressed=${String(n === minutes)} onClick=${() => settle({ idle_minutes: n })}>${n < 60 ? t("pc.minutes", { n }) : t("pc.hours", { n: n / 60 })}</button>`)}
      </div>
      <small class="hint">${t("pc.auto_sleep.rules", { minutes })}</small>`}`;
}

/** The PC's own settings, folded under its remote: its input on the TV, its version, forgetting it. */
export function PcSettings({ pc }) {
  const [sure, setSure] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const settle = (body) => post(`api/pc/${encodeURIComponent(pc.id)}`, body, "PUT").catch((error) => toast(error.message));
  const forget = () => {
    if (!sure) {
      setSure(true);
      timer.current = setTimeout(() => setSure(false), 3000);
      return;
    }
    post(`api/pc/${encodeURIComponent(pc.id)}`, undefined, "DELETE").catch((error) => toast(error.message));
  };
  const card = pc.state?.upscale;
  const player = pc.state?.player;
  return html`<details class="pc-settings">
    <summary><${Icon} name="settings" />${t("pc.settings", { name: pc.name })}</summary>
    ${(card?.nvidia || pc.state?.lsfg) &&
    html`<div class="group-title"><span>${t("pc.picture")}</span></div>
      <div class="chips">
        ${card?.nvidia && html`<${UpscaleButton} pc=${pc} settings />`}
        ${pc.state?.lsfg && html`<${MotionButton} pc=${pc} settings />`}
      </div>
      ${pc.state?.lsfg && html`<small class="hint">${t("pc.lsfg.hint")}</small>`}
      <${MotionNote} pc=${pc} />
      ${player &&
      html`<div class="group-title"><span>${t("pc.player")}</span></div>
        <div class="chips" role="group" aria-label=${t("pc.player")}>
          <button type="button" class="chip" aria-pressed=${String(pc.player !== "mpv")} onClick=${() => settle({ player: "chrome" })}>Chrome</button>
          <button type="button" class="chip" aria-pressed=${String(pc.player === "mpv")} title=${t("pc.player.mpv.hint")} onClick=${() => settle({ player: "mpv" })}>${t("pc.player.mpv")}</button>
        </div>
        ${pc.player === "mpv" && html`<small class="hint">${t(player.mpv ? "pc.player.mpv.ready" : "pc.player.mpv.missing")}</small>`}`}
      ${card?.gpu && html`<small class="hint">${card.gpu}</small>`}`}
    <div class="group-title"><span>${t("pc.input")}</span></div>
    ${pc.inputs?.length
      ? html`<div class="chips">
          ${pc.inputs.map((name) => html`<button type="button" class="chip" aria-pressed=${String(name === pc.input)} onClick=${() => settle({ input: name })}><${Icon} name="input" />${name}</button>`)}
        </div>`
      : html`<small class="hint">${t("pc.input.none")}</small>`}
    <${PcPower} pc=${pc} />
    <${UsbSettings} pc=${pc} />
    <${MacSettings} />
    <div class="pc-row">
      ${pc.version && html`<small class="hint">${t("pc.version", { version: pc.version })}</small>`}
      <button type="button" class=${`btn small quiet${sure ? " danger" : ""}`} onClick=${forget}><${Icon} name="trash" />${t(sure ? "pc.forget.confirm" : "pc.forget")}</button>
    </div>
  </details>`;
}
