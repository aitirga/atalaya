// What the house knows of each video and stream it follows (episodes.py), and the pieces that show it:
//
//   useEpisodes    where each visible item was left, whether this person saw it and liked it, the stars they
//                  gave its channel: asked once for every view at once, changed here before the server answers
//   EpisodeCard    a live stream or an earlier one, or a video, as a card with what it is in clear words
//   EpisodeRow     the same as a row of a channel's earlier episodes
//   EpisodeSheet   one episode: continue where it was left, from the start, seen or not, liked or not, its
//                  chapters and its best moments to jump to, and the AI's recap of it
//   TastesSheet    what a person likes, in their words, and what the house learned from their marks
//
// The house's rule holds here too: while it hides results, an episode of a channel that goes with an esports
// game shows no length, views, progress along it, chapters or moments, only what gives nothing away.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { cardAttrs, ChannelFace, LiveMark, MediaCard, compactNumber, dayLabel, daysAway, hourLabel, seedColour, shortDate } from "../blocks.js";
import { Icon } from "../icons.js";
import { clock, daysAgo, episodeLink, isEpisodeId, reasonOf, readState, since, stateOf } from "../episodes-model.js";
import { t } from "../i18n.js";
import { me } from "../people.js";
import { Sheet } from "../sheet.js";
import { store, toast } from "../store.js";
import "../strings-creators.js";
import "../strings-player.js";
import { labelOn } from "../watch-target.js";

const ASK_MAX = 60; // ids asked in one request
const HIGH_SCORE = 70; // a score worth showing on a card
const KNOWN_ERRORS = ["no_ai", "not_enough", "limit_reached", "unavailable", "not_found", "invalid", "no_person", "save_failed"];
export const episodeFailure = (error) => {
  const said = String(error?.message || "");
  if (said === "not_found") return t("creators.error.episode_gone");
  if (said === "too_many") return t("creators.error.stars_full");
  if (said.startsWith("invalid")) return t("creators.error.invalid");
  return t(`creators.error.${KNOWN_ERRORS.includes(said) ? said : "unavailable"}`);
};

/** Whether an item hides what would tell how a match went: an esports channel's, while the house hides results. */
export const shieldFor = (item) => !!item?.game && !store.esports?.spoilers;

// ---- the house's knowledge, shared by every view ------------------------------------------------------

const memory = { person: undefined, items: {}, progress: {}, stars: {}, tastes: { text: "" }, topics: [], liked: [], disliked: [], whole: false, asked: new Set(), missing: false };
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener((n) => n + 1));

/** Start again for whoever this device is now (another person, other marks). */
function forPerson() {
  const person = me() || null;
  if (memory.person === person) return;
  Object.assign(memory, { person, items: {}, progress: {}, stars: {}, tastes: { text: "" }, topics: [], liked: [], disliked: [], whole: false, asked: new Set() });
}

function take(answer, whole) {
  const read = readState(answer);
  Object.assign(memory.items, read.items);
  if (whole) Object.assign(memory, { progress: read.progress, topics: read.topics, liked: read.liked, disliked: read.disliked, whole: true });
  else for (const [id, one] of Object.entries(read.items)) if (one.progress) memory.progress[id] = one.progress;
  if (answer.stars) memory.stars = read.stars;
  if (answer.tastes || answer.taste) memory.tastes = read.tastes;
  memory.missing = false;
  changed();
}

const failed = (error) => {
  if (/HTTP 404/.test(error?.message || "")) memory.missing = true; // a server without episodes: asked no more
};

/** Ask the state of these ids (those not asked yet, or all again with `again`). */
export function loadEpisodes(ids, again = false) {
  forPerson();
  if (memory.missing) return Promise.resolve();
  const wanted = [...new Set(ids)].filter((id) => isEpisodeId(id) && (again || !memory.asked.has(id)));
  if (!wanted.length) return Promise.resolve();
  wanted.forEach((id) => memory.asked.add(id));
  const batches = [];
  for (let i = 0; i < wanted.length; i += ASK_MAX) batches.push(wanted.slice(i, i + ASK_MAX));
  return Promise.all(batches.map((batch) => getJson(`api/episodes?ids=${encodeURIComponent(batch.join(","))}`).then((answer) => take(answer, false)))).catch(failed);
}

/** Ask this person's whole state: what they left half watched, their stars, tastes and learned topics. */
export function loadWhole() {
  forPerson();
  if (memory.missing) return Promise.resolve();
  return getJson("api/episodes").then((answer) => take(answer, true)).catch(failed);
}

// The page's own player told where it was left (player.js): ask again what changed.
addEventListener("atalaya:episodes", () => {
  loadWhole();
  loadEpisodes([...memory.asked], true);
});

/** What the house knows, kept current; asks for `ids` it does not know yet (and the whole state once). */
export function useEpisodes(ids = []) {
  const [, bump] = useState(0);
  forPerson();
  const key = ids.filter(isEpisodeId).sort().join(",");
  useEffect(() => {
    listeners.add(bump);
    return () => listeners.delete(bump);
  }, []);
  useEffect(() => {
    if (!memory.whole) loadWhole();
  }, [memory.person]);
  useEffect(() => {
    if (key) loadEpisodes(key.split(","));
  }, [key, memory.person]);
  return memory;
}

/** An item's state as the page knows it now (see episodes-model.js stateOf). */
export const episodeState = (item) => stateOf(item, memory.items);

/** Change an item's state here at once and on the server; back as it was if the server says no. */
function change(id, patch, path, body) {
  const before = memory.items[id];
  memory.items[id] = { ...(before || {}), ...patch };
  changed();
  return post(path, body)
    .then(() => loadEpisodes([id], true))
    .catch((error) => {
      if (before === undefined) delete memory.items[id];
      else memory.items[id] = before;
      changed();
      toast(episodeFailure(error));
      throw error;
    });
}

export const markSeen = (item, seen) => change(item.id, { seen }, "api/episodes/seen", { id: item.id, seen }).catch(() => {});

export const rateEpisode = (item, rating) =>
  change(item.id, { rating }, "api/episodes/rate", { id: item.id, rating, title: item.title || undefined, source: item.source || undefined, topic: item.topic || undefined }).catch(() => {});

/** Stars of a channel (0 takes them away), here at once. */
export function starChannel(channel, stars) {
  const before = memory.stars[channel];
  memory.stars = { ...memory.stars, [channel]: stars || undefined };
  changed();
  return post("api/episodes/stars", { channel, stars }).catch((error) => {
    memory.stars = { ...memory.stars, [channel]: before };
    changed();
    toast(episodeFailure(error));
  });
}

// ---- words --------------------------------------------------------------------------------------------

/** «1 h 20», «35 min». */
export function spanWords(parts) {
  if (!parts) return "";
  if (parts.hours >= 48) return t("creators.span.days", { d: Math.floor(parts.hours / 24) }); // a radio that never stops
  if (parts.hours) return t("creators.span.hours", { h: parts.hours, m: String(parts.minutes).padStart(2, "0") });
  return t("creators.span.minutes", { m: parts.minutes });
}

const partsOf = (seconds) => {
  const minutes = Math.max(1, Math.round(Math.max(0, seconds) / 60));
  return { hours: Math.floor(minutes / 60), minutes: minutes % 60 };
};

/** «Ayer», «Hoy», «12 dic». */
export function dateWords(start, now = Date.now()) {
  if (!start) return "";
  const away = daysAway(start * 1000, now);
  return away >= -1 && away <= 1 ? dayLabel(start * 1000, now) : shortDate(start * 1000);
}

/** «hoy», «ayer», «hace 3 días», «hace 5 h». */
export function agoWords(start, now = Date.now()) {
  const hours = Math.floor((now - start * 1000) / 3_600_000);
  if (hours < 1) return t("creators.ago.now");
  if (daysAway(start * 1000, now) === 0) return t("creators.ago.hours", { n: hours });
  if (daysAway(start * 1000, now) === -1) return t("creators.ago.yesterday");
  return t("creators.ago.days", { n: Math.max(2, daysAgo(start, now)) });
}

/** «hoy 20:00», «mañana 18:30», «sábado 14 dic 20:00». */
export const nextWords = (start, now = Date.now()) => `${dayLabel(start * 1000, now).toLowerCase()} ${hourLabel(start * 1000)}`;

const kindWords = (item) => t(item.kind === "stream" ? "creators.kind.stream" : "creators.kind.video");

/** Why it is offered, in words: «Porque te gusta: ajedrez», «★★★★★», «Nuevo», «Lo sigues tú». */
export function whyWords(why) {
  const reason = reasonOf(why);
  if (!reason) return "";
  if (reason.key === "stars") return "★".repeat(reason.value);
  if (reason.key === "topic") return t("creators.why.topic", { topic: reason.value.toLowerCase() });
  return t(`creators.why.${reason.key}`);
}

// ---- small marks -----------------------------------------------------------------------------------

/** A thumb, up (me gustó) or down (no es lo mío), drawn like the app's icons. */
export function Thumb({ down = false }) {
  return html`<svg class=${`icon ep-thumb${down ? " down" : ""}`} viewBox="0 0 24 24" aria-hidden="true">
    <path d="M7 10.5v9.5H4.5a1 1 0 0 1-1-1v-7.5a1 1 0 0 1 1-1z" />
    <path d="M7 10.5 10.6 3.6a1.9 1.9 0 0 1 2.9 1.9L13 9.5h5.6a2 2 0 0 1 2 2.4l-1.4 6.5a2 2 0 0 1-2 1.6H7" />
  </svg>`;
}

/** A score worth telling (Episodes.rank, 0–100) as a small pill; nothing below `HIGH_SCORE`. */
export function ScorePill({ score, always = false }) {
  if (score == null || (!always && score < HIGH_SCORE)) return null;
  return html`<span class="ep-score" title=${t("creators.score", { n: score })} aria-label=${t("creators.score", { n: score })}><${Icon} name="star" />${score}</span>`;
}

/** Stars 1–5: tapped to give them (the same star again takes them away), or only shown. */
export function Stars({ value = 0, onPick = null, label }) {
  if (!onPick) {
    return value > 0 ? html`<span class="ep-stars shown" aria-label=${t("creators.stars.n", { n: value })}>${[1, 2, 3, 4, 5].map((n) => html`<${Icon} key=${n} name="star" class=${`icon${n <= value ? " on" : ""}`} />`)}</span>` : null;
  }
  return html`<span class="ep-stars" role="group" aria-label=${label}>
    ${[1, 2, 3, 4, 5].map(
      (n) => html`<button type="button" key=${n} class=${n <= value ? "on" : ""} aria-pressed=${String(n === value)} aria-label=${t("creators.stars.n", { n })} onClick=${() => onPick(n === value ? 0 : n)}>
        <${Icon} name="star" />
      </button>`,
    )}
  </span>`;
}

// ---- an item as a card, as a row ------------------------------------------------------------------------

/**
 * A live stream, an earlier one or a video, with what it is in clear words. Live: «EN DIRECTO» and how many
 * watch, its category and since when. Earlier: its length in a corner, how far along it was left, «Visto»,
 * its kind and date, a thumb if it was rated. `score` shows its score when it is high; `reason` says why.
 */
export function EpisodeCard({ item, opening, canWatch, onPlay, onOpen, score = false, reason = false, now = Date.now() }) {
  const live = !!item.live || item.kind === "live";
  const shield = shieldFor(item);
  const site = t(`creators.platform.${item.platform || "youtube"}`);
  const why = reason ? whyWords(item.why) : "";
  if (live) {
    const uptime = since(item.started, now);
    const meta = [item.category, uptime && t("creators.uptime", { time: spanWords(uptime) })].filter(Boolean).join(" · ");
    return html`<${MediaCard}
      picture=${item.thumb}
      icon=${item.platform === "twitch" ? "gamepad" : "play"}
      badge=${html`<${LiveMark} label=${item.viewers ? `${t("creators.live_caps")} · ${compactNumber(item.viewers)}` : t("creators.live_caps")} />`}
      mark=${score ? html`<${ScorePill} score=${item.score} />` : null}
      corner=${{ text: site, tone: item.platform }}
      face=${{ picture: item.avatar, name: item.name, seed: item.source }}
      title=${item.name}
      subtitle=${item.title}
      meta=${why || meta}
      busy=${opening === item.url}
      disabled=${!!opening && opening !== item.url}
      label=${t(labelOn("creators.watch", canWatch), { name: [item.name, item.title].filter(Boolean).join(" · ") })}
      onClick=${() => onPlay(item)}
    />`;
  }
  const state = episodeState(item);
  const thumb = state.rating ? html`<${Thumb} down=${state.rating < 0} />` : null;
  return html`<${MediaCard}
    picture=${item.thumb}
    icon=${item.platform === "twitch" ? "gamepad" : "play"}
    badge=${score && item.score >= HIGH_SCORE ? html`<${ScorePill} score=${item.score} />` : null}
    mark=${thumb}
    seen=${state.seen ? t("creators.seen") : null}
    corner=${!shield && state.length ? { text: clock(state.length) } : null}
    progress=${!shield && state.fraction != null ? state.fraction : null}
    face=${{ picture: item.avatar, name: item.name, seed: item.source }}
    title=${item.title}
    subtitle=${item.name}
    meta=${[why, !why && kindWords(item), dateWords(item.start, now)].filter(Boolean).join(" · ")}
    wrap
    label=${t("creators.ep.open", { name: [item.name, item.title].filter(Boolean).join(" · ") })}
    onClick=${() => onOpen(item)}
  />`;
}

/** An earlier episode as a row: its picture with its length and progress, title, kind and date, and its state. */
export function EpisodeRow({ item, onOpen, now = Date.now() }) {
  const state = episodeState(item);
  const shield = shieldFor(item);
  const [broken, setBroken] = useState(false);
  const left = !shield && state.started && state.length ? t("creators.ep.left", { time: spanWords(partsOf(state.length - state.at)) }) : "";
  return html`<button type="button" class=${`ep-row${state.seen ? " seen" : ""}`} onClick=${() => onOpen(item)} aria-label=${t("creators.ep.open", { name: item.title })}>
    <span class="ep-row-pic" style=${{ "--face": seedColour(item.source || item.id) }}>
      ${item.thumb && !broken ? html`<img src=${item.thumb} alt="" loading="lazy" draggable=${false} onError=${() => setBroken(true)} />` : html`<${Icon} name=${item.kind === "stream" ? "film" : "play"} />`}
      ${!shield && state.length > 0 && html`<span class="ep-row-length">${clock(state.length)}</span>`}
      ${!shield && state.fraction != null && html`<span class="media-progress"><i style=${{ width: `${Math.round(Math.max(0.03, state.fraction) * 100)}%` }}></i></span>`}
    </span>
    <span class="ep-row-text">
      <b>${item.title}</b>
      <small>${[kindWords(item), dateWords(item.start, now)].filter(Boolean).join(" · ")}</small>
      ${(state.seen || !!left || state.rating !== 0) && html`<span class="ep-row-state">
        ${state.seen && html`<span class="ep-seen"><${Icon} name="check" />${t("creators.seen")}</span>`}
        ${!state.seen && left && html`<span class="ep-left">${left}</span>`}
        ${state.rating !== 0 && html`<span class=${`ep-rated${state.rating < 0 ? " down" : ""}`}><${Thumb} down=${state.rating < 0} /></span>`}
      </span>`}
    </span>
  </button>`;
}

// ---- the AI's recap ---------------------------------------------------------------------------------

const recaps = new Map(); // id -> answer, while the page lives (the server keeps them too)

/** Ask for the recap of an episode: { busy, answer, error, ask }. */
export function useRecap(id) {
  const [state, setState] = useState(() => ({ busy: false, answer: recaps.get(id) || null, error: "" }));
  useEffect(() => setState({ busy: false, answer: recaps.get(id) || null, error: "" }), [id]);
  const ask = () => {
    setState({ busy: true, answer: null, error: "" });
    post("api/episodes/recap", { id })
      .then((answer) => {
        recaps.set(id, answer);
        setState({ busy: false, answer, error: "" });
      })
      .catch((error) => setState({ busy: false, answer: null, error: episodeFailure(error) }));
  };
  return { ...state, ask };
}

const BASIS = { description: "creators.recap.basis.description", chapters: "creators.recap.basis.chapters", clips: "creators.recap.basis.clips" };

/** The recap as a card the AI wrote: a headline, a few sentences and the moments to jump to. */
export function RecapCard({ recap, busy, error, onSeek }) {
  if (busy) {
    return html`<section class="brief ai busy ep-recap" aria-busy="true">
      <header class="brief-head"><span class="brief-icon"><${Icon} name="sparkles" /></span><small class="brief-eyebrow">${t("creators.recap.writing")}</small></header>
      <i class="ep-ghost"></i><i class="ep-ghost"></i><i class="ep-ghost short"></i>
    </section>`;
  }
  if (error) return html`<small class="es-error" role="alert">${error}</small>`;
  if (!recap) return null;
  const basis = (recap.basis || []).map((key) => BASIS[key] && t(BASIS[key])).filter(Boolean);
  return html`<section class="brief ai ep-recap" ...${cardAttrs(recap.design)}>
    <header class="brief-head">
      <span class="brief-icon"><${Icon} name="sparkles" /></span>
      <small class="brief-eyebrow">${t("creators.recap")}</small>
      <span class="grow"></span>
      <span class="tag ai"><${Icon} name="sparkles" />${t("creators.find.ai_tag")}</span>
    </header>
    ${recap.headline && html`<h3 class="brief-title">${recap.headline}</h3>`}
    ${recap.text && html`<p class="brief-text">${recap.text}</p>`}
    ${recap.moments?.length > 0 && html`<div class="ep-recap-moments">
      ${recap.moments.map((moment) => html`<button type="button" class="ep-jump" key=${moment.at} onClick=${() => onSeek(moment.at)} aria-label=${t("creators.ep.jump", { at: clock(moment.at) })}>
        <span class="ep-at">${clock(moment.at)}</span><span class="grow">${moment.label}</span><${Icon} name="play" />
      </button>`)}
    </div>`}
    <footer class="brief-meta">${[recap.at && t("creators.recap.made", { time: hourLabel(recap.at * 1000) }), basis.length && t("creators.recap.from", { what: basis.join(", ") })].filter(Boolean).join(" · ")}</footer>
  </section>`;
}

// ---- one episode ------------------------------------------------------------------------------------

const details = new Map(); // id -> answer: they hardly change

function useDetails(item) {
  const [state, setState] = useState(() => ({ answer: details.get(item.id) || null, busy: !details.has(item.id), error: "" }));
  useEffect(() => {
    if (details.has(item.id) || !isEpisodeId(item.id)) {
      setState({ answer: details.get(item.id) || null, busy: false, error: "" });
      return undefined;
    }
    let alive = true;
    setState({ answer: null, busy: true, error: "" });
    getJson(`api/episodes/details?id=${encodeURIComponent(item.id)}&url=${encodeURIComponent(item.url || "")}`)
      .then((answer) => {
        details.set(item.id, answer);
        if (alive) setState({ answer, busy: false, error: "" });
      })
      .catch((error) => alive && setState({ answer: null, busy: false, error: episodeFailure(error) }));
    return () => {
      alive = false;
    };
  }, [item.id]);
  return state;
}

const looking = new Set();
const LOOKED_MAX = 6;

/**
 * The details of episodes the page holds no item for (what was left half watched long ago, or on the TV),
 * asked a few at a time and kept: [{ id, title, channel, source, length, published, … }].
 */
export function useLooked(ids) {
  const [, bump] = useState(0);
  const key = ids.filter((id) => episodeLink(id) && !details.has(id)).slice(0, LOOKED_MAX).join(",");
  useEffect(() => {
    if (!key || memory.missing) return undefined;
    let alive = true;
    const asked = key.split(",").filter((id) => !looking.has(id));
    Promise.all(
      asked.map((id) => {
        looking.add(id);
        return getJson(`api/episodes/details?id=${encodeURIComponent(id)}&url=${encodeURIComponent(episodeLink(id))}`)
          .then((answer) => details.set(id, answer))
          .catch(() => details.set(id, null)) // nothing to read of it: not asked again
          .finally(() => looking.delete(id));
      }),
    ).then(() => alive && bump((n) => n + 1));
    return () => {
      alive = false;
    };
  }, [key]);
  return ids.map((id) => details.get(id)).filter(Boolean);
}

/** A list of moments to jump to: a chapter's start, a clip's place. */
function Jumps({ rows, onSeek, views = false }) {
  return html`<ol class="ep-jumps">
    ${rows.map((row) => html`<li key=${`${row.at}-${row.title}`}>
      <button type="button" class="ep-jump" onClick=${() => onSeek(row.at)} aria-label=${t("creators.ep.jump", { at: clock(row.at) })}>
        <span class="ep-at">${clock(row.at)}</span>
        <span class="grow">${row.title}${views && row.views ? html`<small>${t("creators.ep.clip_views", { n: compactNumber(row.views) })}</small>` : null}</span>
        <${Icon} name="play" />
      </button>
    </li>`)}
  </ol>`;
}

/**
 * One episode: its picture and how far along it was left, what it is, and what to do with it: continue
 * there (or start), from the start, seen or not, liked or not; its chapters and its most watched moments to
 * jump to; and the AI's recap. `onPlay(item)` plays it from where its address says, `onSeek(item, at)` at a
 * moment (on the TV through its PC, or here).
 */
export function EpisodeSheet({ item, opening, canWatch, onPlay, onSeek, onClose, onChannel = null, now = Date.now() }) {
  useEpisodes([item.id]);
  const state = episodeState(item);
  const shield = shieldFor(item);
  const [revealed, reveal] = useState(null);
  const showProgress = !shield || revealed === item.id;
  const info = useDetails(item);
  const recap = useRecap(item.id);
  const [broken, setBroken] = useState(false);
  const found = info.answer || {};
  const length = state.length || found.length || null;
  const fraction = state.started && length ? Math.min(1, state.at / length) : null;
  const views = found.views ?? item.views;
  const busy = !!opening;
  const seek = (at) => onSeek(item, at);
  const meta = [!shield && length > 0 && clock(length), !shield && views > 0 && t("creators.ep.views", { n: compactNumber(views) })].filter(Boolean);
  const chapters = !shield ? found.chapters || [] : [];
  const moments = !shield ? found.moments || [] : [];
  const colour = seedColour(item.source || item.id);
  const rgb = [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16)).join(" ");
  const rate = (rating) => rateEpisode(item, state.rating === rating ? 0 : rating);
  return html`<${Sheet} className="lit cr-sheet ep-sheet" glow=${[rgb]} label=${item.title} title=${item.name || t("creators.kind.video")}
    subtitle=${[kindWords(item), dateWords(item.start || found.published, now)].filter(Boolean).join(" · ")} onClose=${onClose}
    actions=${onChannel && html`<button type="button" class="round" aria-label=${t("creators.ep.channel", { name: item.name })} title=${t("creators.ep.channel", { name: item.name })} onClick=${onChannel}><${ChannelFace} picture=${item.avatar} name=${item.name} seed=${item.source} size="s" /></button>`}>
    <div class="ep">
      <div class="ep-hero" style=${{ "--face": colour }}>
        ${item.thumb && !broken ? html`<img src=${item.thumb} alt="" draggable=${false} onError=${() => setBroken(true)} />` : html`<${Icon} name=${item.kind === "stream" ? "film" : "play"} />`}
        ${state.seen && html`<span class="media-seen"><${Icon} name="check" />${t("creators.seen")}</span>`}
        ${showProgress && length > 0 && html`<span class="media-corner">${clock(length)}</span>`}
        ${showProgress && fraction != null && html`<span class="media-progress"><i style=${{ width: `${Math.round(Math.max(0.02, fraction) * 100)}%` }}></i></span>`}
      </div>
      <h3 class="ep-title">${item.title}</h3>
      ${meta.length > 0 && html`<p class="ep-meta">${meta.join(" · ")}</p>`}
      ${shield && length > 0 && html`<button class="chip" type="button" aria-expanded=${showProgress}
        onClick=${()=>reveal(showProgress ? null : item.id)}><${Icon} name=${showProgress?"eyeoff":"clock"}/>
        ${t(showProgress ? "player.hide_progress" : "player.show_progress")}</button>`}
      ${shield && !showProgress && html`<p class="ep-shield"><${Icon} name="eyeoff" />${t("creators.ep.shield")}</p>`}

      <div class="ep-play">
        ${state.started
          ? html`<button type="button" class=${`btn primary ep-main${opening === item.url ? " busy" : ""}`} disabled=${busy} onClick=${() => seek(Math.max(0, Math.floor(state.at) - 3))}>
              <${Icon} name="play" /><span>${t("creators.ep.continue", { at: clock(state.at) })}</span>
            </button>
            <button type="button" class="btn ep-again" disabled=${busy} onClick=${() => seek(0)}><${Icon} name="repeat" />${t("creators.ep.from_start")}</button>`
          : html`<button type="button" class=${`btn primary ep-main${opening === item.url ? " busy" : ""}`} disabled=${busy} onClick=${() => onPlay(item)}>
              <${Icon} name=${canWatch === "mac" ? "laptop" : canWatch ? "tv" : "play"} /><span>${t(canWatch ? labelOn("creators.ep.watch", canWatch) : "creators.ep.watch_here")}</span>
            </button>`}
      </div>

      <div class="ep-marks" role="group" aria-label=${t("creators.ep.marks")}>
        <button type="button" class=${`ep-mark${state.seen ? " on seen" : ""}`} aria-pressed=${String(state.seen)} onClick=${() => markSeen(item, !state.seen)}>
          <${Icon} name="check" /><span>${t(state.seen ? "creators.ep.seen" : "creators.ep.mark_seen")}</span>
        </button>
        <button type="button" class=${`ep-mark${state.rating > 0 ? " on liked" : ""}`} aria-pressed=${String(state.rating > 0)} onClick=${() => rate(1)}>
          <${Thumb} /><span>${t("creators.ep.like")}</span>
        </button>
        <button type="button" class=${`ep-mark${state.rating < 0 ? " on disliked" : ""}`} aria-pressed=${String(state.rating < 0)} onClick=${() => rate(-1)}>
          <${Thumb} down /><span>${t("creators.ep.dislike")}</span>
        </button>
      </div>

      ${recap.answer || recap.busy || recap.error
        ? html`<${RecapCard} recap=${recap.answer} busy=${recap.busy} error=${recap.error} onSeek=${seek} />`
        : store.creators?.smart !== false && html`<button type="button" class="cr-ai-go ep-ask" onClick=${recap.ask}>
            <span class="cr-ai-icon"><${Icon} name="sparkles" /></span>
            <span><b>${t("creators.recap.ask")}</b><small>${t("creators.recap.ask.hint")}</small></span>
            <${Icon} name="chevron" />
          </button>`}
      ${recap.error && html`<button type="button" class="chip small ep-retry" onClick=${recap.ask}><${Icon} name="refresh" />${t("creators.recap.again")}</button>`}

      ${info.busy && !shield && html`<small class="hint" role="status">${t("creators.ep.loading")}</small>`}
      ${chapters.length > 0 && html`<div class="group-title"><span>${t("creators.ep.chapters")}</span><span class="count">${chapters.length}</span></div>
        <${Jumps} rows=${chapters} onSeek=${seek} />`}
      ${moments.length > 0 && html`<div class="group-title"><span>${t("creators.ep.moments")}</span><span class="count">${moments.length}</span></div>
        <small class="hint ep-hint">${t("creators.ep.moments.hint")}</small>
        <${Jumps} rows=${moments} onSeek=${seek} views />`}
      ${!shield && found.description && html`<details class="ep-about">
        <summary>${t("creators.ep.about")}</summary>
        <p>${found.description}</p>
      </details>`}
    </div>
  <//>`;
}

// ---- what a person likes ----------------------------------------------------------------------------

/**
 * «Tus gustos»: what this person likes and avoids, in their words (the AI reads it for «Para ti»), what the
 * house learned from their thumbs, stars and what they watch to the end, and the channels they starred.
 */
export function TastesSheet({ channels, onClose, onOpenChannel }) {
  const known = useEpisodes();
  const person = me();
  const [text, setText] = useState(known.tastes.text || "");
  const [busy, setBusy] = useState(false);
  useEffect(() => setText(known.tastes.text || ""), [known.tastes.text]);
  const save = (event) => {
    event.preventDefault();
    setBusy(true);
    post("api/episodes/tastes", { text: text.trim() }, "PUT")
      .then(() => {
        memory.tastes = { text: text.trim() };
        changed();
        toast(t("creators.taste.saved"));
      })
      .catch((error) => toast(episodeFailure(error)))
      .finally(() => setBusy(false));
  };
  const topics = [...(known.topics || [])].sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight)).slice(0, 12);
  const starred = channels.filter((channel) => known.stars[channel.id] > 0).sort((a, b) => known.stars[b.id] - known.stars[a.id]);
  return html`<${Sheet} className="ep-tastes" title=${t("creators.taste.title")} label=${t("creators.taste.title")}
    subtitle=${person ? null : t("creators.taste.house")} onClose=${onClose}>
    <form class="ep-taste-form" onSubmit=${save}>
      <label class="ep-taste-label" for="ep-taste">${t("creators.taste.text")}</label>
      <textarea id="ep-taste" rows="4" maxlength="300" value=${text} placeholder=${t("creators.taste.hint")} disabled=${busy} onInput=${(event) => setText(event.target.value)}></textarea>
      <div class="ep-taste-foot">
        <small>${t("creators.taste.ai")}</small>
        <span class="grow"></span>
        <small class="ep-count">${text.length}/300</small>
        <button type="submit" class="btn small primary" disabled=${busy || text.trim() === (known.tastes.text || "")}>${t("creators.sheet.save")}</button>
      </div>
    </form>

    <div class="group-title"><span>${t("creators.taste.topics")}</span></div>
    ${topics.length
      ? html`<ul class="ep-topics">
          ${topics.map((one) => html`<li key=${one.topic} class=${one.weight < 0 ? "down" : "up"}>
            <span class="ep-topic-name">${one.weight < 0 ? html`<${Thumb} down />` : html`<${Thumb} />`}${one.topic}</span>
            <span class="ep-weight" aria-label=${t(one.weight < 0 ? "creators.taste.dislike" : "creators.taste.like")}><i style=${{ width: `${Math.round(Math.min(1, Math.abs(one.weight)) * 100)}%` }}></i></span>
          </li>`)}
        </ul>`
      : html`<small class="hint es-note">${t("creators.taste.topics.none")}</small>`}
    <small class="hint ep-hint">${t("creators.taste.topics.hint")}</small>

    <div class="group-title"><span>${t("creators.taste.stars")}</span></div>
    ${starred.length
      ? html`<div class="ep-starred">
          ${starred.map((channel) => html`<button type="button" class="cr-hit" key=${channel.id} onClick=${() => onOpenChannel?.(channel.id)}>
            <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} size="s" />
            <span><b>${channel.name}</b><small>${channel.topic || t(`creators.platform.${channel.platform}`)}</small></span>
            <${Stars} value=${known.stars[channel.id]} />
          </button>`)}
        </div>`
      : html`<small class="hint es-note">${t("creators.taste.stars.none")}</small>`}
  <//>`;
}
