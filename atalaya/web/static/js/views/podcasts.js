// The podcasts of Podimo each person follows (podcasts.py): their newest episodes, each podcast's own list,
// and listening here or on the living room's speaker. It is the «Podcasts» side of the TV's «Esports» tab,
// and its pieces stand on their own:
//
//   PodcastsPane    what is half heard, what is new, the podcasts themselves, and the finder
//   EpisodeCard     an episode: its cover, how far along it is, ✓ once heard, «Premium» when it cannot play
//   PodcastSheet    a podcast: what it is about, the stars this person gives it, following it for them or for
//                   the house, and its episodes page by page (Todos · Sin escuchar)
//   EpisodeSheet    an episode: its description, «Continuar en 12:34» / «Escuchar aquí» / «En el salón»,
//                   heard or not, 👍 / 👎
//   PodcastFinder   Podimo's own search, or a pasted link to a podcast's page
//   PlayerBar       the small player at the foot while an episode plays here (or on the speaker)
//
// Where an episode was left, heard, liked and the stars are the episodes' (/api/episodes, ids pd:… and pdp:…):
// the player here says where it is every 15 s and when it pauses or ends; the server does the same for the
// speaker. The audio is Podimo's HLS: Safari and iPhones play it themselves; other browsers are told so.
// The player lives in this module, so it goes on playing while the pane is not shown.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { dayLabel, daysAway, durationLabel, seedColour, shortDate } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { AvatarStack, WhoseChips, me } from "../people.js";
import { Sheet } from "../sheet.js";
import { readPref, toast, writePref } from "../store.js";
import "../strings-podcasts.js";
import { Toggle } from "../ui.js";

const FEED_MS = 10 * 60_000;
const SPEAKER_MS = 15_000;
const REPORT_MS = 15_000;
const SCOPE_PREF = "podcasts.scope";
const SPEED_PREF = "podcasts.speed";
const SPEEDS = [1, 1.25, 1.5];
const DONE_SHARE = 0.92;
const STARTED_S = 20;
const HLS = "application/vnd.apple.mpegurl";
const KNOWN_ERRORS = ["no_account", "login_failed", "unavailable", "not_found", "premium", "no_speaker", "speaker_failed", "too_many", "full", "invalid_query", "not_playing"];

export const failure = (error) => t(`podcasts.error.${KNOWN_ERRORS.includes(error?.message) ? error.message : "unavailable"}`);
const rgbOf = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(" ");

/** 754 as «12:34», 8105 as «2:15:05». */
export function clock(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

// ---- what every view shares: the podcasts, the feed, where each episode was left ----------------------

const shelf = { data: null, error: null, loading: false };
const feed = { data: null, error: null, loading: false, at: 0 };
const marks = {}; // episode id -> { progress, seen, rating } from /api/episodes
let stars = {}; // podcast id -> 1..5, this person's
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener((n) => n + 1));

function useShared() {
  const [, bump] = useState(0);
  useEffect(() => {
    listeners.add(bump);
    return () => listeners.delete(bump);
  }, []);
}

function keepShelf(answer) {
  const { ok, id, ...rest } = answer;
  shelf.data = rest;
  shelf.error = null;
  changed();
  return id;
}

export function loadShelf() {
  if (shelf.loading) return shelf.promise;
  shelf.loading = true;
  shelf.promise = getJson("api/podcasts")
    .then(keepShelf)
    .catch((error) => {
      shelf.error = error.message;
      changed();
    })
    .finally(() => {
      shelf.loading = false;
    });
  return shelf.promise;
}

/** Where each of these episodes was left, whether this person heard it and liked it (40 at a time). */
async function loadMarks(ids) {
  const wanted = [...new Set(ids)];
  for (let n = 0; n < wanted.length; n += 40) {
    try {
      const answer = await getJson(`api/episodes?ids=${wanted.slice(n, n + 40).map(encodeURIComponent).join(",")}`);
      Object.assign(marks, answer.items || {});
      stars = answer.stars || stars;
    } catch {
      return; // the episodes are not there: the cards go without
    }
  }
  changed();
}

export function loadFeed() {
  if (feed.loading) return feed.promise;
  feed.loading = true;
  changed();
  feed.promise = getJson("api/podcasts/feed")
    .then((data) => {
      Object.assign(feed, { data, error: null, at: Date.now() });
      return loadMarks(data.items.map((item) => item.id));
    })
    .catch((error) => Object.assign(feed, { error: error.message }))
    .finally(() => {
      feed.loading = false;
      changed();
    });
  return feed.promise;
}

/** How far along an episode is: { at, length, fraction (0–1 while half heard), heard, rating }. */
export function stateOf(item) {
  const kept = marks[item.id] || {};
  const progress = kept.progress || null;
  const length = progress?.length || item.seconds || 0;
  const at = progress?.at || 0;
  const heard = !!kept.seen || !!progress?.done || (length > 0 && at >= length * DONE_SHARE);
  const fraction = !heard && length > 0 && at >= STARTED_S ? Math.min(1, at / length) : null;
  return { at, length, fraction, heard, rating: kept.rating || 0 };
}

function whenLabel(published) {
  if (!published) return "";
  const date = published * 1000;
  return daysAway(date) >= -6 ? dayLabel(date) : shortDate(date);
}

// ---- the player here ------------------------------------------------------------------------------

const player = { item: null, audio: null, playing: false, at: 0, length: 0, rate: Number(readPref(SPEED_PREF)) || 1, demo: false, ticker: 0, sent: 0, waiting: false };

/** A short silence of our own (blob:, which the page's rules allow), to wake the audio inside a tap on iPhones. */
function silence() {
  const rate = 8000;
  const samples = rate / 10;
  const buffer = new ArrayBuffer(44 + samples);
  const view = new DataView(buffer);
  const text = (at, value) => [...value].forEach((char, n) => view.setUint8(at + n, char.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate, true);
  view.setUint16(32, 1, true);
  view.setUint16(34, 8, true);
  text(36, "data");
  view.setUint32(40, samples, true);
  new Uint8Array(buffer, 44).fill(128);
  return URL.createObjectURL(new Blob([buffer], { type: "audio/wav" }));
}

function audio() {
  if (player.audio) return player.audio;
  const element = new Audio();
  element.preload = "auto";
  element.addEventListener("timeupdate", () => {
    if (!player.item || element.dataset.silence) return;
    player.at = element.currentTime;
    if (Number.isFinite(element.duration) && element.duration > 0) player.length = element.duration;
    changed();
  });
  element.addEventListener("play", () => {
    if (element.dataset.silence) return;
    player.playing = true;
    changed();
  });
  element.addEventListener("pause", () => {
    if (element.dataset.silence || !player.item) return;
    player.playing = false;
    report();
    changed();
  });
  element.addEventListener("ended", () => {
    if (element.dataset.silence || !player.item) return;
    player.playing = false;
    report(true);
    changed();
  });
  element.addEventListener("waiting", () => {
    player.waiting = true;
    changed();
  });
  element.addEventListener("playing", () => {
    player.waiting = false;
    changed();
  });
  player.audio = element;
  return element;
}

/** Called inside the tap: an iPhone lets this element play later, once the address has come. */
function wake() {
  const element = audio();
  if (element.src && !element.dataset.silence) return;
  element.dataset.silence = "1";
  element.src = silence();
  element.play().catch(() => {});
}

/** Tell the episodes where this one was left (and that it ended). */
function report(ended = false) {
  const item = player.item;
  if (!item) return;
  const at = Math.max(0, Math.round(player.at));
  if (!ended && at < 5) return;
  const length = Math.round(player.length || item.seconds || 0) || undefined;
  player.sent = Date.now();
  const kept = marks[item.id] || {};
  marks[item.id] = { ...kept, progress: { at, length: length || null, done: ended || (length && at >= length * DONE_SHARE) } };
  post("api/episodes/progress", { id: item.id, url: item.web || "https://podimo.com/es", at, length, ended, title: item.title, source: item.podcast }).catch(() => {});
  changed();
}

function mediaSession(item) {
  if (!("mediaSession" in navigator)) return;
  try {
    navigator.mediaSession.metadata = new MediaMetadata({ title: item.title, artist: item.podcast_title || "Podimo", artwork: item.cover ? [{ src: item.cover, sizes: "400x400" }] : [] });
    navigator.mediaSession.setActionHandler("play", () => togglePlay(true));
    navigator.mediaSession.setActionHandler("pause", () => togglePlay(false));
    navigator.mediaSession.setActionHandler("seekbackward", () => skip(-15));
    navigator.mediaSession.setActionHandler("seekforward", () => skip(30));
  } catch {
    /* an older browser */
  }
}

function tick() {
  clearInterval(player.ticker);
  player.ticker = setInterval(() => {
    if (!player.item || !player.playing) return;
    if (player.demo) {
      player.at = Math.min(player.length || Infinity, player.at + player.rate);
      changed();
    }
    if (Date.now() - player.sent >= REPORT_MS) report();
  }, 1000);
}

/** Listen to an episode on this device, from `at` (seconds). */
export async function listenHere(item, at = 0) {
  wake();
  let answer;
  try {
    answer = await post("api/podcasts/play", { id: item.id, where: "here", podcast: item.podcast });
  } catch (error) {
    toast(failure(error));
    return false;
  }
  const element = audio();
  if (!answer.demo && !element.canPlayType(HLS)) {
    toast(t("podcasts.episode.no_hls"));
    return false;
  }
  if (player.item && player.item.id !== item.id) report();
  const episode = { ...item, ...(answer.episode || {}) };
  Object.assign(player, { item: episode, demo: !!answer.demo || !answer.url, at, length: episode.seconds || 0, playing: false, sent: Date.now() });
  mediaSession(episode);
  tick();
  if (player.demo) {
    element.pause(); // still marked as the silence: its pause is not the episode's
    player.playing = true;
    changed();
    return true;
  }
  delete element.dataset.silence;
  element.src = answer.url;
  element.playbackRate = player.rate;
  const seek = () => {
    if (at > 0) element.currentTime = at;
    element.playbackRate = player.rate;
  };
  element.addEventListener("loadedmetadata", seek, { once: true });
  changed();
  try {
    await element.play();
  } catch {
    player.playing = false; // the play button under the thumb starts it
    changed();
  }
  return true;
}

export function togglePlay(on = !player.playing) {
  if (!player.item) return;
  if (player.demo) {
    player.playing = on;
    if (!on) report();
    changed();
    return;
  }
  const element = audio();
  if (on) element.play().catch(() => toast(failure({ message: "unavailable" })));
  else element.pause();
}

export function skip(seconds) {
  if (!player.item) return;
  const end = player.length || Infinity;
  player.at = Math.max(0, Math.min(end - 1, player.at + seconds));
  if (!player.demo) audio().currentTime = player.at;
  changed();
}

function nextSpeed() {
  player.rate = SPEEDS[(SPEEDS.indexOf(player.rate) + 1) % SPEEDS.length];
  writePref(SPEED_PREF, String(player.rate));
  if (!player.demo && player.audio) player.audio.playbackRate = player.rate;
  changed();
}

export function closePlayer() {
  if (!player.item) return;
  report();
  if (player.audio) {
    player.audio.pause();
    player.audio.removeAttribute("src");
    player.audio.load();
  }
  clearInterval(player.ticker);
  Object.assign(player, { item: null, playing: false, at: 0, length: 0, demo: false });
  changed();
}

/** Play an episode on a Music Assistant speaker (the music's, unless another is named), from `at`. */
export async function listenOnSpeakers(item, at = 0, speaker = null) {
  try {
    const answer = await post("api/podcasts/play", { id: item.id, where: "speakers", at, podcast: item.podcast, ...(speaker ? { player: speaker } : {}) });
    if (player.item?.id === item.id) closePlayer();
    if (shelf.data) shelf.data.playing = answer.playing;
    toast(t("podcasts.episode.on_speakers", { name: answer.playing?.name || "" }));
    changed();
    return true;
  } catch (error) {
    toast(failure(error));
    return false;
  }
}

async function speakerDo(action) {
  try {
    const answer = await post("api/podcasts/speaker", { action });
    if (shelf.data) shelf.data.playing = answer.playing;
  } catch (error) {
    if (shelf.data) shelf.data.playing = null;
    toast(failure(error));
  }
  changed();
}

// ---- pieces -----------------------------------------------------------------------------------------

/** A podcast's cover, square: Podimo's picture, or its initials on a colour of its own. */
function Cover({ src, title = "", seed = title, size = "m" }) {
  const [broken, setBroken] = useState(false);
  const initials = title.split(/\s+/).filter((word) => /\w/.test(word)).slice(0, 2).map((word) => word[0]).join("").toUpperCase() || "·";
  return html`<span class=${`pod-cover ${size}`} style=${{ "--face": seedColour(seed) }} aria-hidden="true">
    ${src && !broken ? html`<img src=${src} alt="" loading="lazy" draggable=${false} onError=${() => setBroken(true)} />` : html`<b>${initials}</b><${Icon} name="headphones" />`}
  </span>`;
}

function Stars({ value, onPick, disabled }) {
  return html`<div class="pod-stars" role="radiogroup" aria-label=${t("podcasts.sheet.stars")}>
    ${[1, 2, 3, 4, 5].map(
      (n) => html`<button type="button" key=${n} role="radio" aria-checked=${String(value === n)} aria-label=${t("podcasts.sheet.star", { n })} class=${n <= value ? "on" : ""} disabled=${disabled} onClick=${() => onPick(value === n ? 0 : n)}>
        <${Icon} name="star" />
      </button>`,
    )}
  </div>`;
}

function meta(item) {
  return [whenLabel(item.published), durationLabel(item.seconds)].filter(Boolean).join(" · ");
}

/** An episode as a card: cover, its podcast, title, date and length, how far along it is, ✓ once heard. */
export function EpisodeCard({ item, onOpen }) {
  const state = stateOf(item);
  return html`<button type="button" class=${`pod-episode${state.heard ? " heard" : ""}`} onClick=${() => onOpen(item)} aria-label=${[item.podcast_title, item.title, meta(item)].filter(Boolean).join(" · ")}>
    <span class="pod-episode-art">
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="l" />
      ${item.premium && html`<span class="pod-premium">${t("podcasts.premium")}</span>`}
      ${state.heard && html`<span class="pod-heard"><${Icon} name="check" />${t("podcasts.heard")}</span>`}
      ${state.fraction != null && html`<span class="pod-progress" aria-hidden="true"><i style=${{ width: `${Math.round(Math.max(0.03, state.fraction) * 100)}%` }}></i></span>`}
    </span>
    <span class="pod-episode-text">
      <small class="pod-podcast-name">${item.podcast_title}</small>
      <b>${item.title}</b>
      <small>${meta(item)}</small>
    </span>
  </button>`;
}

/** A half-heard episode: one tap goes on from where it was left. */
function ContinueRow({ item, onOpen }) {
  const state = stateOf(item);
  const left = Math.max(0, (state.length || 0) - state.at);
  const here = player.item?.id === item.id;
  return html`<div class="pod-continue">
    <button type="button" class="pod-continue-open" onClick=${() => onOpen(item)}>
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="s" />
      <span class="pod-continue-text">
        <b>${item.title}</b>
        <small>${[item.podcast_title, left > 60 ? t("podcasts.left", { time: durationLabel(left) }) : null].filter(Boolean).join(" · ")}</small>
        <span class="pod-progress inline" aria-hidden="true"><i style=${{ width: `${Math.round((state.fraction || 0) * 100)}%` }}></i></span>
      </span>
    </button>
    <button type="button" class="round pod-continue-play" aria-label=${t("podcasts.episode.continue", { time: clock(state.at) })}
      onClick=${() => (here ? togglePlay() : listenHere(item, state.at))}>
      <${Icon} name=${here && player.playing ? "pause" : "play"} />
    </button>
  </div>`;
}

function PodcastTile({ podcast, onOpen }) {
  const person = me();
  return html`<button type="button" class="pod-tile" onClick=${() => onOpen(podcast.id)} aria-label=${t("podcasts.open", { name: podcast.title })}>
    <${Cover} src=${podcast.cover} title=${podcast.title} seed=${podcast.id} size="xl" />
    <span class="pod-tile-text">
      <b>${podcast.title}</b>
      <small>${podcast.author || (podcast.count ? t("podcasts.episodes", { n: podcast.count }) : "")}</small>
    </span>
    <span class="pod-tile-who"><${AvatarStack} ids=${podcast.people.filter((id) => id === person)} house=${podcast.house} /></span>
  </button>`;
}

// ---- an episode -------------------------------------------------------------------------------------

export function EpisodeSheet({ item, onClose, onPodcast }) {
  useShared();
  const [busy, setBusy] = useState("");
  const state = stateOf(item);
  const speakers = shelf.data?.speakers || [];
  const speaker = speakers.find((one) => one.id === shelf.data?.speaker) || speakers[0];
  const resume = state.fraction != null ? state.at : 0;
  const run = async (what, job) => {
    setBusy(what);
    try {
      if (await job()) onClose();
    } finally {
      setBusy("");
    }
  };
  const mark = (body, path) =>
    post(`api/episodes/${path}`, { id: item.id, ...body })
      .then((answer) => {
        Object.assign(marks, answer.items || {});
        changed();
      })
      .catch((error) => toast(failure(error)));
  const rate = (rating) => mark({ rating: state.rating === rating ? 0 : rating, title: item.title, source: item.podcast }, "rate");
  return html`<${Sheet} className="lit pod-sheet" glow=${[rgbOf(seedColour(item.podcast))]} label=${item.title} title=${item.podcast_title || t("podcasts.title")} subtitle=${meta(item)} onClose=${onClose}>
    <div class="pod-ep-head">
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="xl" />
      <div class="grow">
        <h3>${item.title}</h3>
        <div class="chips">
          ${item.premium && html`<span class="tag warn">${t("podcasts.premium")}</span>`}
          ${state.heard && html`<span class="tag ok"><${Icon} name="check" />${t("podcasts.heard")}</span>`}
          ${state.fraction != null && html`<span class="tag accent">${t("podcasts.left", { time: durationLabel(state.length - state.at) || clock(state.length - state.at) })}</span>`}
        </div>
      </div>
    </div>
    ${state.fraction != null && html`<span class="pod-progress inline wide" aria-hidden="true"><i style=${{ width: `${Math.round(state.fraction * 100)}%` }}></i></span>`}

    ${item.premium
      ? html`<p class="hint pod-note"><${Icon} name="alert" />${t("podcasts.episode.premium")}</p>`
      : html`<div class="pod-actions">
          <button type="button" class="btn primary" disabled=${!!busy} onClick=${() => run("here", () => listenHere(item, resume))}>
            <${Icon} name="play" />${resume ? t("podcasts.episode.continue", { time: clock(resume) }) : t("podcasts.episode.listen")}
          </button>
          <button type="button" class="btn" disabled=${!!busy || !speaker} onClick=${() => run("speakers", () => listenOnSpeakers(item, resume, speaker?.id))}>
            <${Icon} name="speaker" />${speaker ? t("podcasts.episode.speakers", { name: speaker.name }) : t("podcasts.episode.speakers.none")}
          </button>
          ${resume > 0 && html`<button type="button" class="chip small quiet" disabled=${!!busy} onClick=${() => run("here", () => listenHere(item, 0))}><${Icon} name="rewind" />${t("podcasts.episode.again")}</button>`}
        </div>`}

    <div class="pod-judge">
      <button type="button" class="chip" aria-pressed=${String(state.heard)} onClick=${() => mark({ seen: !state.heard }, "seen")}>
        <${Icon} name="check" />${state.heard ? t("podcasts.episode.unseen") : t("podcasts.episode.seen")}
      </button>
      <span class="grow"></span>
      <button type="button" class="round pod-thumb" aria-pressed=${String(state.rating === 1)} aria-label=${t("podcasts.episode.like")} title=${t("podcasts.episode.like")} onClick=${() => rate(1)}>👍</button>
      <button type="button" class="round pod-thumb" aria-pressed=${String(state.rating === -1)} aria-label=${t("podcasts.episode.dislike")} title=${t("podcasts.episode.dislike")} onClick=${() => rate(-1)}>👎</button>
    </div>

    ${item.description && html`<p class="pod-description">${item.description}</p>`}
    ${onPodcast && html`<button type="button" class="pod-to-podcast" onClick=${() => onPodcast(item.podcast)}>
      <${Cover} src=${item.cover} title=${item.podcast_title || ""} seed=${item.podcast} size="s" />
      <span class="pod-to-text"><b>${item.podcast_title}</b><small>${t("podcasts.sheet.episodes")}</small></span>
      <${Icon} name="chevron" />
    </button>`}
  <//>`;
}

// ---- a podcast ----------------------------------------------------------------------------------------

export function PodcastSheet({ podcastId, onClose, onEpisode }) {
  useShared();
  const person = me();
  const [list, setList] = useState({ items: [], next: 0, podcast: null, loading: true, error: null });
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState(false);
  const followed = (shelf.data?.podcasts || []).find((one) => one.id === podcastId);
  const more = (offset) => {
    setList((now) => ({ ...now, loading: true }));
    getJson(`api/podcasts/${encodeURIComponent(podcastId)}/episodes?offset=${offset}`)
      .then((answer) => {
        setList((now) => ({ items: offset ? [...now.items, ...answer.items] : answer.items, next: answer.next, podcast: answer.podcast, loading: false, error: null }));
        loadMarks(answer.items.map((item) => item.id));
      })
      .catch((error) => setList((now) => ({ ...now, loading: false, error: failure(error) })));
  };
  useEffect(() => more(0), [podcastId]);
  const about = { ...(list.podcast || {}), ...(followed || {}) };
  const title = about.title || t("podcasts.title");
  const change = (job) => {
    setBusy(true);
    return job()
      .then((answer) => answer && keepShelf(answer))
      .catch((error) => toast(failure(error)))
      .finally(() => setBusy(false));
  };
  const follow = (house) => change(() => post("api/podcasts/follow", { id: podcastId, house }));
  const leave = (house) => change(() => post(`api/podcasts/${encodeURIComponent(podcastId)}${house ? "?from=house" : ""}`, undefined, "DELETE"));
  const give = (n) =>
    post("api/episodes/stars", { channel: podcastId, stars: n })
      .then((answer) => {
        stars = answer.stars || { ...stars, [podcastId]: n };
        changed();
      })
      .catch((error) => toast(failure(error)));
  const mine = !!person && !!followed?.people.includes(person);
  const shown = filter === "unheard" ? list.items.filter((item) => !stateOf(item).heard) : list.items;
  return html`<${Sheet} className="lit pod-sheet" glow=${[rgbOf(seedColour(podcastId))]} label=${title} title=${title} subtitle=${about.author || ""} onClose=${onClose}>
    <div class="pod-pod-head">
      <${Cover} src=${about.cover} title=${title} seed=${podcastId} size="xl" />
      <div class="grow">
        <${Stars} value=${stars[podcastId] || 0} onPick=${give} />
        ${about.web && html`<a class="cr-site" href=${about.web} target="_blank" rel="noopener noreferrer">${t("podcasts.sheet.open")}<${Icon} name="external" /></a>`}
      </div>
    </div>
    ${about.description && html`<p class="pod-description clamp">${about.description}</p>`}

    <div class="pod-follow">
      ${person && html`<div class="switch-row">
        <span class="grow">${t("podcasts.sheet.me")}<br /><small>${t("podcasts.sheet.me.hint")}</small></span>
        <${Toggle} on=${mine} disabled=${busy} label=${t("podcasts.sheet.me")} onChange=${(on) => (on ? follow(false) : leave(false))} />
      </div>`}
      <div class="switch-row">
        <span class="grow">${t("podcasts.sheet.house")}<br /><small>${t("podcasts.sheet.house.hint")}</small></span>
        <${Toggle} on=${!!followed?.house} disabled=${busy} label=${t("podcasts.sheet.house")} onChange=${(on) => (on ? follow(true) : leave(true))} />
      </div>
    </div>

    <div class="group-title">
      <span>${t("podcasts.sheet.episodes")}</span>
      <span class="grow"></span>
      <div class="seg pod-filter" role="group">
        <button type="button" aria-pressed=${String(filter === "all")} onClick=${() => setFilter("all")}>${t("podcasts.sheet.all")}</button>
        <button type="button" aria-pressed=${String(filter === "unheard")} onClick=${() => setFilter("unheard")}>${t("podcasts.sheet.unheard")}</button>
      </div>
    </div>
    ${list.error && html`<small class="es-error" role="alert">${list.error}</small>`}
    <div class="pod-list">
      ${shown.map((item) => {
        const state = stateOf(item);
        return html`<button type="button" key=${item.id} class=${`pod-row${state.heard ? " heard" : ""}`} onClick=${() => onEpisode(item)}>
          <span class="pod-row-text">
            <b>${item.title}</b>
            <small>${meta(item)}${item.premium ? html` · <span class="pod-premium inline">${t("podcasts.premium")}</span>` : ""}</small>
            ${state.fraction != null && html`<span class="pod-progress inline" aria-hidden="true"><i style=${{ width: `${Math.round(state.fraction * 100)}%` }}></i></span>`}
          </span>
          ${state.heard ? html`<span class="pod-row-mark"><${Icon} name="check" /></span>` : html`<span class="pod-row-mark play"><${Icon} name="play" /></span>`}
        </button>`;
      })}
      ${!list.loading && filter === "unheard" && list.items.length > 0 && shown.length === 0 && html`<small class="hint">${t("podcasts.sheet.none")}</small>`}
      ${list.loading && html`<div class="pod-row skeleton"></div><div class="pod-row skeleton"></div>`}
    </div>
    ${list.next != null && !list.loading && list.items.length > 0 && html`<button type="button" class="btn quiet pod-more" onClick=${() => more(list.next)}><${Icon} name="down" />${t("podcasts.sheet.more")}</button>`}
  <//>`;
}

// ---- finding one --------------------------------------------------------------------------------------

export function PodcastFinder({ onClose, onOpen }) {
  useShared();
  const person = me();
  const [text, setText] = useState("");
  const [found, setFound] = useState(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const query = text.trim();
  useEffect(() => {
    if (query.length < 2) {
      setFound(null);
      setError("");
      return;
    }
    let alive = true;
    const timer = setTimeout(() => {
      setAsking(true);
      getJson(`api/podcasts/search?q=${encodeURIComponent(query)}`)
        .then((answer) => alive && (setFound(answer.podcasts || []), setError("")))
        .catch((failed) => alive && setError(failure(failed)))
        .finally(() => alive && setAsking(false));
    }, 350);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [query]);
  const follow = (item, house) => {
    setBusy(item.id);
    post("api/podcasts/follow", { id: item.id, house })
      .then((answer) => {
        keepShelf(answer);
        setFound((all) => all.map((one) => (one.id === item.id ? { ...one, following: true, mine: one.mine || (!house && !!person), house: one.house || house || !person } : one)));
        toast(t(house || !person ? "podcasts.find.followed_house" : "podcasts.find.followed", { name: item.title }));
        loadFeed();
      })
      .catch((failed) => toast(failure(failed)))
      .finally(() => setBusy(""));
  };
  const ideas = [1, 2, 3, 4].map((n) => t(`podcasts.find.idea.${n}`));
  return html`<${Sheet} className="pod-finder-panel" title=${t("podcasts.find.title")} label=${t("podcasts.find.title")} onClose=${onClose}>
    <div class="pod-finder">
      <form onSubmit=${(event) => event.preventDefault()}>
        <label class="tv-field">
          <${Icon} name="search" />
          <input type="search" value=${text} maxlength="300" placeholder=${t("podcasts.find.hint")} aria-label=${t("podcasts.find.hint")} autocomplete="off" enterkeyhint="search" onInput=${(event) => setText(event.target.value)} />
          ${text && html`<button type="button" class="tv-field-clear" aria-label=${t("podcasts.find.clear")} onClick=${() => setText("")}><${Icon} name="x" /></button>`}
        </label>
      </form>
      ${!person && html`<small class="cr-nobody">${t("podcasts.nobody")}</small>`}
      ${!query && html`<div class="cr-ideas">
        <small>${t("podcasts.find.ideas")}</small>
        <div class="chips">${ideas.map((idea) => html`<button type="button" class="chip small" key=${idea} onClick=${() => setText(idea)}>${idea}</button>`)}</div>
      </div>`}
      ${asking && !found && html`<small class="hint" role="status">${t("podcasts.find.searching")}</small>`}
      ${error && html`<small class="es-error" role="alert">${error}</small>`}
      ${found && found.length === 0 && !asking && html`<small class="hint">${t("podcasts.find.none")}</small>`}
      ${found && found.length > 0 && html`<div class="pod-found">
        ${found.map(
          (item) => html`<article class="pod-hit" key=${item.id}>
            <button type="button" class="pod-hit-open" onClick=${() => onOpen(item.id)}>
              <${Cover} src=${item.cover} title=${item.title} seed=${item.id} size="m" />
              <span class="pod-hit-text"><b>${item.title}</b><small>${[item.author, item.count ? t("podcasts.episodes", { n: item.count }) : null].filter(Boolean).join(" · ")}</small></span>
            </button>
            <div class="pod-hit-actions">
              ${item.mine || (item.following && !person)
                ? html`<span class="tag ok"><${Icon} name="check" />${t("podcasts.find.following")}</span>`
                : person && html`<button type="button" class="btn small primary" disabled=${!!busy} onClick=${() => follow(item, false)}><${Icon} name="plus" />${t("podcasts.find.follow")}</button>`}
              ${item.house
                ? html`<span class="tag"><${Icon} name="home" />${t("podcasts.find.house")}</span>`
                : html`<button type="button" class="chip small" disabled=${!!busy} onClick=${() => follow(item, true)}><${Icon} name="home" />${t("podcasts.find.follow_house")}</button>`}
            </div>
          </article>`,
        )}
      </div>`}
    </div>
  <//>`;
}

// ---- the player at the foot ---------------------------------------------------------------------------

/** What plays here (with its controls), or on the speaker (pause, go on, stop). Nothing when nothing plays. */
export function PlayerBar() {
  useShared();
  const remote = shelf.data?.playing;
  if (player.item) {
    const item = player.item;
    const length = player.length || item.seconds || 0;
    const fraction = length ? Math.min(1, player.at / length) : 0;
    return html`<div class=${`pod-player${player.waiting ? " waiting" : ""}`} role="region" aria-label=${item.title}>
      <span class="pod-player-line" aria-hidden="true"><i style=${{ width: `${fraction * 100}%` }}></i></span>
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="s" />
      <span class="pod-player-text">
        <b>${item.title}</b>
        <small>${clock(player.at)}${length ? ` / ${clock(length)}` : ""}${player.demo ? ` · ${t("podcasts.player.demo")}` : ""}</small>
      </span>
      <button type="button" class="round small" aria-label=${t("podcasts.player.back")} onClick=${() => skip(-15)}><${Icon} name="rewind" /></button>
      <button type="button" class="round pod-player-main" aria-label=${t(player.playing ? "podcasts.player.pause" : "podcasts.player.play")} onClick=${() => togglePlay()}><${Icon} name=${player.playing ? "pause" : "play"} /></button>
      <button type="button" class="round small" aria-label=${t("podcasts.player.forward")} onClick=${() => skip(30)}><${Icon} name="forward" /></button>
      <button type="button" class="chip small pod-speed" aria-label=${t("podcasts.player.speed")} onClick=${nextSpeed}>${String(player.rate).replace(".", ",")}×</button>
      <button type="button" class="round small quiet" aria-label=${t("podcasts.player.close")} onClick=${closePlayer}><${Icon} name="x" /></button>
    </div>`;
  }
  if (!remote) return null;
  return html`<div class="pod-player remote" role="region" aria-label=${t("podcasts.episode.on_speakers", { name: remote.name })}>
    <${Cover} src=${remote.cover} title=${remote.podcast_title || remote.title} seed=${remote.podcast} size="s" />
    <span class="pod-player-text">
      <b>${remote.title}</b>
      <small><${Icon} name="speaker" />${t("podcasts.episode.on_speakers", { name: remote.name })}</small>
    </span>
    <button type="button" class="round pod-player-main" aria-label=${t(remote.paused ? "podcasts.player.play" : "podcasts.player.pause")} onClick=${() => speakerDo(remote.paused ? "play" : "pause")}><${Icon} name=${remote.paused ? "play" : "pause"} /></button>
    <button type="button" class="round small quiet" aria-label=${t("podcasts.player.stop")} onClick=${() => speakerDo("stop")}><${Icon} name="stop" /></button>
  </div>`;
}

// ---- the pane -------------------------------------------------------------------------------------------

function scopes(person) {
  if (!person) return [];
  return [
    { id: "all", label: t("podcasts.scope.all"), person },
    { id: "mine", label: t("podcasts.scope.mine"), icon: "user" },
    { id: "house", label: t("podcasts.scope.house"), icon: "home" },
  ];
}

function NoAccount() {
  return html`<section class="pod-account" role="note">
    <span class="pod-account-icon"><${Icon} name="headphones" /></span>
    <div>
      <b>${t("podcasts.no_account")}</b>
      <p>${t("podcasts.no_account.text")}</p>
      <small>${t("podcasts.no_account.after")}</small>
    </div>
  </section>`;
}

/**
 * «Podcasts»: what this person was half way through, the newest episodes of the podcasts they and the house
 * follow, the podcasts themselves, and the finder. `active`: whether it is shown (it asks for news only then).
 */
export function PodcastsPane({ active = true }) {
  useShared();
  const person = me();
  const [scope, setScope] = useState(() => readPref(SCOPE_PREF) || "all");
  const [sheet, setSheet] = useState(null); // { kind: "find" } | { kind: "podcast", id } | { kind: "episode", item, from }
  useEffect(() => {
    if (!active) return;
    loadShelf();
    if (!feed.data || Date.now() - feed.at > FEED_MS) loadFeed();
    const timer = setInterval(loadFeed, FEED_MS);
    return () => clearInterval(timer);
  }, [active, person]);
  useEffect(() => {
    if (!active || !shelf.data?.playing) return;
    const timer = setInterval(loadShelf, SPEAKER_MS);
    return () => clearInterval(timer);
  }, [active, !!shelf.data?.playing]);
  const data = shelf.data;
  if (!data) return shelf.error ? html`<small class="es-error">${failure({ message: shelf.error })}</small>` : html`<div class="pc"><div class="pod-skeleton skeleton"></div></div>`;
  const options = scopes(person);
  const chosen = options.some((option) => option.id === scope) ? scope : "all";
  const pick = (id) => {
    writePref(SCOPE_PREF, id);
    setScope(id);
  };
  const podcasts = data.podcasts.filter((one) => (chosen === "mine" ? one.people.includes(person) : chosen === "house" ? one.house : true));
  const ids = new Set(podcasts.map((one) => one.id));
  const items = (feed.data?.items || []).filter((item) => ids.has(item.podcast));
  const half = items.filter((item) => stateOf(item).fraction != null);
  const fresh = items.filter((item) => stateOf(item).fraction == null);
  const openEpisode = (item, from = null) => setSheet({ kind: "episode", item, from });
  const openPodcast = (id) => setSheet({ kind: "podcast", id });
  const feedError = feed.error && feed.error !== "no_account" ? failure({ message: feed.error }) : null;
  return html`<div class="pc">
    ${!data.account && html`<${NoAccount} />`}
    ${data.demo && html`<small class="hint pod-demo"><${Icon} name="info" />${t("podcasts.demo")}</small>`}
    <${WhoseChips} options=${options} chosen=${chosen} onPick=${pick} label=${t("podcasts.scope")} />

    ${data.podcasts.length === 0 &&
    html`<section class="pod-empty">
      <span class="pod-account-icon"><${Icon} name="headphones" /></span>
      <div><b>${t("podcasts.empty")}</b><p>${t("podcasts.empty.text")}</p></div>
      <button type="button" class="btn primary" onClick=${() => setSheet({ kind: "find" })}><${Icon} name="search" />${t("podcasts.add.hint")}</button>
    </section>`}

    ${half.length > 0 &&
    html`<div class="group-title"><span>${t("podcasts.continue")}</span><span class="count">${half.length}</span></div>
      <div class="pod-continues">${half.slice(0, 4).map((item) => html`<${ContinueRow} key=${item.id} item=${item} onOpen=${openEpisode} />`)}</div>`}

    ${(fresh.length > 0 || (feed.loading && !feed.data && podcasts.length > 0 && data.account)) && html`<div class="group-title"><span>${t("podcasts.new")}</span></div>`}
    ${fresh.length > 0
      ? html`<div class="pod-row-scroll" role="group" aria-label=${t("podcasts.new")}>${fresh.slice(0, 16).map((item) => html`<${EpisodeCard} key=${item.id} item=${item} onOpen=${openEpisode} />`)}</div>`
      : feed.loading && !feed.data && podcasts.length > 0 && data.account && html`<small class="hint es-note">${t("podcasts.loading")}</small>`}
    ${feedError && html`<small class="es-error" role="alert">${feedError}</small>`}
    ${feed.data?.failed?.some((id) => ids.has(id)) && html`<small class="hint es-note">${t("podcasts.partial")}</small>`}

    ${data.podcasts.length > 0 &&
    html`<div class="group-title">
        <span>${t("podcasts.mine")}</span><span class="count">${podcasts.length}</span>
        <span class="grow"></span>
        <button type="button" class="chip small" onClick=${() => setSheet({ kind: "find" })}><${Icon} name="plus" />${t("podcasts.add")}</button>
      </div>
      <div class="pod-grid">
        ${podcasts.map((podcast) => html`<${PodcastTile} key=${podcast.id} podcast=${podcast} onOpen=${openPodcast} />`)}
        <button type="button" class="pod-tile pod-add" onClick=${() => setSheet({ kind: "find" })}>
          <span class="pod-cover xl add"><${Icon} name="plus" /></span>
          <span class="pod-tile-text"><b>${t("podcasts.add")}</b><small>${t("podcasts.add.hint")}</small></span>
        </button>
      </div>`}

    ${sheet?.kind === "find" && html`<${PodcastFinder} onClose=${() => setSheet(null)} onOpen=${openPodcast} />`}
    ${sheet?.kind === "podcast" && html`<${PodcastSheet} key=${sheet.id} podcastId=${sheet.id} onClose=${() => setSheet(null)} onEpisode=${(item) => openEpisode(item, sheet.id)} />`}
    ${sheet?.kind === "episode" &&
    html`<${EpisodeSheet} key=${sheet.item.id} item=${sheet.item} onClose=${() => setSheet(sheet.from ? { kind: "podcast", id: sheet.from } : null)} onPodcast=${sheet.from ? null : openPodcast} />`}
  </div>`;
}
