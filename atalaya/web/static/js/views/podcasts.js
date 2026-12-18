// The podcasts of Podimo each person follows (podcasts.py): their newest episodes, each podcast's own list,
// and listening here or on the living room's speaker. It is the «Podcasts» side of the TV's «Esports» tab,
// and its pieces stand on their own:
//
//   PodcastsPane    what is half heard, what is new, the podcasts themselves, and the finder
//   EpisodeCard     an episode: its cover, how far along it is, ✓ once heard, «Premium» when it cannot play
//   PodcastSheet    a podcast: what it is about, the stars this person gives it, following it for them or for
//                   the house, and its episodes page by page (Todos · Sin escuchar)
//   EpisodeSheet    an episode: its description, «Escuchar» / «Continuar en 12:34» where this device last chose
//                   («Suena en: HomePods Salón ›»), heard or not, 👍 / 👎
//   OutputSheet     «¿Dónde suena?»: this device and each Music Assistant speaker, with what sounds on it and its
//                   volume; chosen before playing, or to move what plays (phone ⇄ speakers ⇄ another speaker)
//   PodcastFinder   Podimo's own search, or a pasted link to a podcast's page
//   PlayerBar       the small player at the foot while an episode plays here or on a speaker: −15 / ⏯ / +30,
//                   where it sounds (which opens the OutputSheet to move it) and the speed here
//
// Where an episode was left, heard, liked and the stars are the episodes' (/api/episodes, ids pd:… and pdp:…):
// the player here says where it is every 15 s and when it pauses or ends; the server does the same for the
// speaker. The audio is Podimo's HLS (Safari and iPhones play it themselves; other browsers are told so) or the
// publisher's MP3, which every browser plays.
// The player lives in this module, so it goes on playing while the pane is not shown.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { dayLabel, daysAway, durationLabel, seedColour, shortDate } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { AvatarStack, WhoseChips, me } from "../people.js";
import { Portal, Sheet } from "../sheet.js";
import { readPref, toast, writePref } from "../store.js";
import "../strings-podcasts.js";
import { Bar, Toggle } from "../ui.js";

const FEED_MS = 10 * 60_000;
const REPORT_MS = 15_000;
const SCOPE_PREF = "podcasts.scope";
const SPEED_PREF = "podcasts.speed";
const OUTPUT_PREF = "podcasts.output"; // where this device last chose to listen: "here" or a speaker's id
const HERE = "here";
const PICKER_MS = 4_000;
const SPEEDS = [1, 1.25, 1.5];
const DONE_SHARE = 0.92;
const STARTED_S = 20;
const HLS = "application/vnd.apple.mpegurl";
const KNOWN_ERRORS = ["no_account", "login_failed", "unavailable", "not_found", "premium", "no_speaker", "speaker_failed", "too_many", "full", "invalid_query", "not_playing", "guest", "empty_group"];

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
  const hls = /\.m3u8(\?|$)/i.test(new URL(answer.url || "https://x/", location.href).pathname + "?");
  if (!answer.demo && hls && !element.canPlayType(HLS)) {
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
    player.waiting = false;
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
    if (player.item) closePlayer();
    keepPlaying(answer.playing);
    writePref(OUTPUT_PREF, answer.playing?.player || speaker || "");
    toast(t("podcasts.episode.on_speakers", { name: answer.playing?.name || "" }));
    changed();
    return true;
  } catch (error) {
    toast(failure(error));
    return false;
  }
}

/** Listen where this device chose (here, or its speaker). */
export function listenWhereChosen(item, at = 0) {
  const output = chosenOutput();
  return output === HERE ? listenHere(item, at) : listenOnSpeakers(item, at, output);
}

async function speakerDo(action, extra = {}) {
  try {
    const answer = await post("api/podcasts/speaker", { action, ...extra });
    keepPlaying(answer.playing);
    return answer;
  } catch (error) {
    if (error?.message === "not_playing") keepPlaying(null);
    toast(failure(error));
  }
  changed();
  return null;
}

// ---- where it sounds: this device or a speaker ----------------------------------------------------

/** What plays on a speaker, with when its position was read: the bar counts on from there between reads. */
const remote = { read: 0 };

function keepPlaying(playing) {
  if (shelf.data) shelf.data.playing = playing || null;
  remote.read = Date.now();
  changed();
}

/** Where the speaker is now: what it said, and the seconds since, while it plays. */
export function remoteAt(playing = shelf.data?.playing) {
  if (!playing) return 0;
  const since = playing.paused ? 0 : (Date.now() - remote.read) / 1000;
  return Math.min(playing.seconds || Infinity, (playing.at || 0) + since);
}

/** The speakers and what plays, read again (the picker does every few seconds while it is open). */
export function loadSpeakers() {
  return getJson("api/podcasts/speakers")
    .then((answer) => {
      if (!shelf.data) return;
      shelf.data.speakers = answer.speakers;
      shelf.data.speaker = answer.speaker;
      keepPlaying(answer.playing);
    })
    .catch(() => {});
}

const speakerList = () => shelf.data?.speakers || [];

/** Where this device listens unless told: what it last chose, while that speaker can play; else the house's. */
export function chosenOutput() {
  const kept = readPref(OUTPUT_PREF);
  if (kept === HERE) return HERE;
  const list = speakerList();
  if (kept && list.some((one) => one.id === kept && one.available)) return kept;
  const house = shelf.data?.speaker;
  return house && list.some((one) => one.id === house && one.available) ? house : HERE;
}

const SPEAKER_ICON = { group: "speaker", speaker: "speaker", tv: "tv", computer: "laptop" };
const touch = () => matchMedia("(pointer: coarse)").matches;

function outputName(id) {
  if (id === HERE) return t(touch() ? "podcasts.out.phone" : "podcasts.out.browser");
  return speakerList().find((one) => one.id === id)?.name || "";
}

function outputIcon(id) {
  if (id === HERE) return touch() ? "phone" : "laptop";
  return SPEAKER_ICON[speakerList().find((one) => one.id === id)?.kind] || "speaker";
}

/** What a speaker is doing, in a few words. */
function speakerState(one) {
  if (one.ours) return t(shelf.data?.playing?.paused ? "podcasts.out.ours_paused" : "podcasts.out.ours");
  if (one.now) return t(one.state === "paused" ? "podcasts.out.now_paused" : "podcasts.out.now", { title: one.now.title });
  return t(`podcasts.out.state.${one.state}`);
}

/** The episode that plays on a speaker, as the cards draw one (to move it, or to say what it is). */
const playingItem = (playing) => ({ id: playing.id, podcast: playing.podcast, title: playing.title, podcast_title: playing.podcast_title, cover: playing.cover, seconds: playing.seconds });

/** Take what plays (here or on a speaker) to `target`, from where it is now. */
export async function moveTo(target) {
  const playing = shelf.data?.playing;
  if (player.item) {
    if (target === HERE) return true;
    return listenOnSpeakers(player.item, player.at, target);
  }
  if (!playing) return false;
  if (target === playing.player) return true;
  const item = playingItem(playing);
  const at = remoteAt(playing);
  if (target === HERE) {
    const going = listenHere(item, at); // first, inside the tap: an iPhone lets it sound then
    speakerDo("stop").then(() => keepPlaying(null));
    const ok = await going;
    if (ok) writePref(OUTPUT_PREF, HERE);
    return ok;
  }
  return listenOnSpeakers(item, at, target);
}

async function setVolume(id, level) {
  const one = speakerList().find((item) => item.id === id);
  if (one) one.volume = level;
  changed();
  const answer = await speakerDo("volume", { level, player: id });
  if (answer?.volume && one) one.volume = answer.volume.level;
}

/** A row of the picker: this device or a speaker, its state, and the speaker's volume. */
function OutputRow({ id, icon, name, sub, chosen, busy, disabled, volume, onPick }) {
  return html`<div class=${`pod-out${chosen ? " chosen" : ""}${disabled ? " off" : ""}`}>
    <button type="button" class="pod-out-pick" role="radio" aria-checked=${String(chosen)} disabled=${disabled || busy} onClick=${() => onPick(id)}>
      <span class="pod-out-icon"><${Icon} name=${icon} /></span>
      <span class="pod-out-text"><b>${name}</b><small>${sub}</small></span>
      <span class="pod-out-mark">${busy ? html`<span class="spinner" aria-hidden="true"></span>` : chosen ? html`<${Icon} name="check" />` : null}</span>
    </button>
    ${volume != null &&
    html`<${Bar} className="pod-out-volume" value=${Math.round(volume * 100)} name=${html`<${Icon} name="volume" />`}
      label=${t("podcasts.out.volume", { name })} onCommit=${(level) => setVolume(id, level / 100)} />`}
  </div>`;
}

/** The head of the «now playing» sheet: the cover, the title, the line of time to drag, and big controls. */
function NowPlaying({ item }) {
  const [, tick] = useState(0);
  const here = !!player.item;
  useEffect(() => {
    const count = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(count);
  }, []);
  const at = here ? player.at : remoteAt(item);
  const length = (here ? player.length : 0) || item.seconds || 0;
  const on = here ? player.playing : !item.paused;
  const seek = (to) => (here ? skip(to - player.at) : speakerDo("seek", { at: to }));
  return html`<div class="pod-now">
    <div class="pod-now-head">
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="l" />
      <h3>${item.title}</h3>
    </div>
    ${length > 0 &&
    html`<${Bar} className="pod-now-time" value=${Math.floor(at)} max=${Math.floor(length)} step=${1} name=${clock(at)}
      format=${(value) => `−${clock(length - value)}`} label=${t("podcasts.player.position")} onCommit=${seek} />`}
    <div class="pod-now-controls">
      <button type="button" class="round" aria-label=${t("podcasts.player.back")} onClick=${() => (here ? skip(-15) : speakerDo("skip", { seconds: -15 }))}><${Icon} name="rewind" /><small>15</small></button>
      <button type="button" class="round pod-player-main big" aria-label=${t(on ? "podcasts.player.pause" : "podcasts.player.play")} onClick=${() => (here ? togglePlay() : speakerDo(on ? "pause" : "play"))}><${Icon} name=${on ? "pause" : "play"} /></button>
      <button type="button" class="round" aria-label=${t("podcasts.player.forward")} onClick=${() => (here ? skip(30) : speakerDo("skip", { seconds: 30 }))}><${Icon} name="forward" /><small>30</small></button>
    </div>
    ${here && html`<button type="button" class="chip small pod-speed pod-now-speed" aria-label=${t("podcasts.player.speed")} onClick=${nextSpeed}>${t("podcasts.player.speed")} · ${String(player.rate).replace(".", ",")}×</button>`}
  </div>`;
}

/**
 * «¿Dónde suena?»: this device, then each speaker of Music Assistant with what it is doing and its volume (the
 * ones switched off or gone folded away). `move`: what plays goes to the one picked, from where it is;
 * otherwise the one picked is where this device listens from now on.
 */
export function OutputSheet({ onClose, move = false }) {
  useShared();
  const [busy, setBusy] = useState("");
  const [folded, setFolded] = useState(true);
  useEffect(() => {
    loadSpeakers();
    const timer = setInterval(loadSpeakers, PICKER_MS);
    return () => clearInterval(timer);
  }, []);
  const playing = shelf.data?.playing;
  const current = move ? (player.item ? HERE : playing?.player) : chosenOutput();
  const list = speakerList();
  const on = list.filter((one) => one.available);
  const off = list.filter((one) => !one.available);
  const pick = async (id) => {
    if (!move) {
      writePref(OUTPUT_PREF, id);
      changed();
      onClose();
      return;
    }
    setBusy(id);
    const ok = await moveTo(id);
    setBusy("");
    if (ok) onClose();
  };
  const row = (one) => html`<${OutputRow} key=${one.id} id=${one.id} icon=${SPEAKER_ICON[one.kind] || "speaker"} name=${one.name}
    sub=${[one.kind === "group" ? t("podcasts.out.group") : one.model, speakerState(one)].filter(Boolean).join(" · ")} chosen=${current === one.id} busy=${busy === one.id}
    disabled=${!one.available} volume=${one.available ? one.volume : null} onPick=${pick} />`;
  const here = player.item ? t(player.playing ? "podcasts.out.ours" : "podcasts.out.ours_paused") : t(touch() ? "podcasts.out.phone.hint" : "podcasts.out.browser.hint");
  const item = move ? player.item || playing : null;
  if (move && !item) {
    onClose();
    return null;
  }
  return html`<${Portal}><${Sheet} className="pod-out-sheet" label=${move ? item.title : t("podcasts.out.title")} title=${move ? item.podcast_title || t("podcasts.title") : t("podcasts.out.title")}
    subtitle=${move ? t("podcasts.out.now_title") : t("podcasts.out.subtitle")} onClose=${onClose}>
    ${move && html`<${NowPlaying} item=${item} />`}
    ${move && html`<div class="pod-outs-title">${t("podcasts.out.move")}</div>`}
    <div class="pod-outs" role="radiogroup" aria-label=${t("podcasts.out.title")}>
      <${OutputRow} id=${HERE} icon=${outputIcon(HERE)} name=${outputName(HERE)} sub=${here} chosen=${current === HERE} busy=${busy === HERE} onPick=${pick} />
      ${on.length > 0 && html`<div class="pod-outs-title">${t("podcasts.out.speakers")}</div>`}
      ${on.map(row)}
      ${on.length === 0 && html`<small class="hint pod-outs-none"><${Icon} name="info" />${t("podcasts.out.none")}</small>`}
      ${off.length > 0 &&
      html`<button type="button" class="pod-outs-fold" aria-expanded=${String(!folded)} onClick=${() => setFolded(!folded)}>
          ${t("podcasts.out.off", { n: off.length })}<${Icon} name=${folded ? "down" : "up"} />
        </button>
        ${!folded && off.map(row)}`}
    </div>
    <small class="hint pod-outs-note">${t("podcasts.out.note")}</small>
  <//><//>`;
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
      onClick=${() => (here ? togglePlay() : listenWhereChosen(item, state.at))}>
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
  const [picking, setPicking] = useState(false);
  const state = stateOf(item);
  const output = chosenOutput();
  const speaker = speakerList().find((one) => one.id === output) || null;
  const resume = state.fraction != null ? state.at : 0;
  const run = async (what, job) => {
    setBusy(what);
    try {
      if (await job()) onClose();
    } finally {
      setBusy("");
    }
  };
  const listen = (at) => run("listen", () => listenWhereChosen(item, at));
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
          <button type="button" class="btn primary" disabled=${!!busy} onClick=${() => listen(resume)}>
            ${busy === "listen" ? html`<span class="spinner" aria-hidden="true"></span>` : html`<${Icon} name="play" />`}
            ${resume ? t("podcasts.episode.continue", { time: clock(resume) }) : t("podcasts.episode.play")}
          </button>
          <button type="button" class="pod-output" aria-haspopup="dialog" onClick=${() => setPicking(true)}>
            <span class="pod-out-icon"><${Icon} name=${outputIcon(output)} /></span>
            <span class="pod-output-text"><small>${t("podcasts.out.where")}</small><b>${outputName(output)}</b></span>
            <${Icon} name="chevron" />
          </button>
          ${speaker?.now && html`<small class="hint pod-output-busy"><${Icon} name="info" />${t("podcasts.out.takes", { name: speaker.name, title: speaker.now.title })}</small>`}
          ${resume > 0 && html`<button type="button" class="chip small quiet" disabled=${!!busy} onClick=${() => listen(0)}><${Icon} name="rewind" />${t("podcasts.episode.again")}</button>`}
        </div>`}
    ${picking && html`<${OutputSheet} onClose=${() => setPicking(false)} />`}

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

export function playingPodcast() {
  const remote = shelf.data?.playing;
  return player.playing ? player.item : remote && !remote.paused ? remote : null;
}

/**
 * What plays, here or on a speaker, with the same controls for both: −15 s, play/pause, +30 s, where it sounds
 * (a tap opens the picker to take it elsewhere: the phone, another speaker) and close (here) or stop (there).
 * Here also the speed. On a speaker its position is read every 10 s and counted on between reads.
 */
export function PlayerBar() {
  useShared();
  const [moving, setMoving] = useState(false);
  const [, tick] = useState(0);
  const playing = shelf.data?.playing;
  const live = !player.item && !!playing;
  useEffect(() => {
    if (!live) return;
    const read = setInterval(loadSpeakers, 10_000);
    const count = setInterval(() => tick((n) => n + 1), 1000);
    return () => {
      clearInterval(read);
      clearInterval(count);
    };
  }, [live]);
  if (!player.item && !playing) return null;
  const here = !!player.item;
  const item = here ? player.item : playing;
  const at = here ? player.at : remoteAt(playing);
  const length = (here ? player.length : 0) || item.seconds || 0;
  const fraction = length ? Math.min(1, at / length) : 0;
  const on = here ? player.playing : !playing.paused;
  const where = here ? HERE : playing.player;
  const back = () => (here ? skip(-15) : speakerDo("skip", { seconds: -15 }));
  const forward = () => (here ? skip(30) : speakerDo("skip", { seconds: 30 }));
  const toggle = () => (here ? togglePlay() : speakerDo(on ? "pause" : "play"));
  return html`<div class=${`pod-player${here ? "" : " remote"}${here && player.waiting ? " waiting" : ""}`} role="region" aria-label=${item.title}>
    <span class="pod-player-line" aria-hidden="true"><i style=${{ width: `${fraction * 100}%` }}></i></span>
    <button type="button" class="pod-player-open" aria-haspopup="dialog" aria-label=${t("podcasts.player.open", { title: item.title })} onClick=${() => setMoving(true)}>
      <${Cover} src=${item.cover} title=${item.podcast_title || item.title} seed=${item.podcast} size="s" />
      <span class="pod-player-text">
        <b>${item.title}</b>
        <small>${clock(at)}${length ? ` / ${clock(length)}` : ""}${here && player.demo ? ` · ${t("podcasts.player.demo")}` : ""}${here ? "" : ` · ${playing.name}`}</small>
      </span>
    </button>
    <button type="button" class="round small pod-skip" aria-label=${t("podcasts.player.back")} onClick=${back}><${Icon} name="rewind" /></button>
    <button type="button" class="round pod-player-main" aria-label=${t(on ? "podcasts.player.pause" : "podcasts.player.play")} onClick=${toggle}><${Icon} name=${on ? "pause" : "play"} /></button>
    <button type="button" class="round small pod-skip" aria-label=${t("podcasts.player.forward")} onClick=${forward}><${Icon} name="forward" /></button>
    ${here && html`<button type="button" class="chip small pod-speed pod-skip" aria-label=${t("podcasts.player.speed")} onClick=${nextSpeed}>${String(player.rate).replace(".", ",")}×</button>`}
    <button type="button" class=${`pod-where${here ? "" : " away"}`} aria-haspopup="dialog" aria-label=${t("podcasts.out.move.label", { name: here ? outputName(HERE) : playing.name })} title=${here ? outputName(HERE) : playing.name} onClick=${() => setMoving(true)}>
      <${Icon} name=${outputIcon(where)} /><span>${here ? t("podcasts.out.short.here") : playing.name}</span>
    </button>
    <button type="button" class="round small quiet" aria-label=${t(here ? "podcasts.player.close" : "podcasts.player.stop")} onClick=${() => (here ? closePlayer() : speakerDo("stop").then(() => keepPlaying(null)))}><${Icon} name=${here ? "x" : "stop"} /></button>
    ${moving && html`<${OutputSheet} move onClose=${() => setMoving(false)} />`}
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
