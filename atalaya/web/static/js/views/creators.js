// The channels each person follows (creators.py): YouTube channels, Twitch streamers and Kick channels (a show
// like «La Casa de los Gemelos» streams there as well as on YouTube, and Kick keeps the nights before), what they have live
// now and what is new. It is the «Canales» side of the TV's «Esports» tab (esports.js), and its pieces stand
// on their own:
//
//   ForYou         this device's person's own card, in their colour: what is live and new for them, and on
//                  request the AI's few lines and its picks («Para ti»); «Tus gustos» opens what they like
//   CreatorCard    a channel, ringed in red while it is live, with what it is doing (live since, its next
//                  stream, its last one), how many of its videos are new to this person, their stars, and
//                  who follows it; a tap opens its sheet
//   ChannelSheet   its stars, what it is doing, its live streams, its last broadcast and the recap of it, its
//                  earlier episodes (seen or not, half watched), «Avísame», for the whole house or for
//                  somebody, a link to send, what it is about and its esports game, and leaving it
//   CreatorFinder  adding channels: what is followed already (no AI), a channel or a link checked as it is
//                  (no AI), and the AI's search of the web, every channel checked on its site first
//   SharedChannel  what a link sent from another device opens (#/canal/youtube/UC…): checked again, then asked
//
// Each browser is sent only the house's channels and its own person's (the server cuts them); «Míos» and «De
// la casa» narrow that down. What is played goes where Esports plays: on the TV through its PC, or here.
// The pane reads, top to bottom: what was left half watched («Seguir viendo»), what the house thinks this
// person will like most («Para ti», scored by episodes.py with the reason in words), what is live, what is
// new (not seen first), and the channels. A live stream plays at a tap; anything else opens its sheet
// (episode.js), where it is continued, marked, rated, jumped along and recapped.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post, streamed } from "../assistant.js";
import { cardAttrs, ChannelFace, LiveMark, MediaCard, compactNumber, shortDate, MediaRow, hourLabel, seedColour, useNow } from "../blocks.js";
import { channelStatus, continueItems, filterEpisodes, itemFromDetails, since, uniqueById, unseenCount, unseenFirst } from "../episodes-model.js";
import { mayspoil, mediaResults, scheduleIdeas, withRecent } from "../content-results.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Avatar, AvatarStack, WhoseChips, household, me, personColour, personName } from "../people.js";
import { ShareButton } from "../share.js";
import { Sheet } from "../sheet.js";
import { readPref, refresh, store, toast, writePref } from "../store.js";
import "../strings-creators.js";
import { Toggle } from "../ui.js";
import { EpisodeCard, EpisodeRow, EpisodeSheet, RecapCard, Stars, TastesSheet, agoWords, episodeState, nextWords, shieldFor, spanWords, starChannel, useEpisodes, useLooked, useRecap } from "./episode.js";
import { gameName } from "./esports-search.js";
import { seekHere } from "./player.js";
import { labelOn } from "../watch-target.js";

const FEED_MS = 90_000;
const FRESH_MS = 20_000; // another view asking within this reads what was just asked
const SCOPE_PREF = "creators.scope";
const LIVE_SHOWN = 6;
const NEW_SHOWN = 6;
const KNOWN_ERRORS = ["invalid_channel", "invalid_query", "expired", "too_many", "full", "no_person", "not_found", "busy", "limit_reached", "no_ai", "unavailable", "save_failed"];

export const failure = (error) => t(`creators.error.${KNOWN_ERRORS.includes(error?.message) ? error.message : "unavailable"}`);
const siteName = (platform) => t(`creators.platform.${platform}`);
const channelsSeen = () => store.creators?.channels || [];
const isMine = (channel, person) => !!person && channel.people.includes(person);
const rgbOf = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(" ");

/** What the server answered, kept as the store's: the channels this device sees. */
function keep(answer) {
  const { ok, id, ...creators } = answer;
  store.creators = creators;
  refresh();
  return id;
}

// ---- what they have on, shared by every view that shows it ---------------------------------------------

const feed = { data: null, error: null, loading: false, at: 0, for: null };
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener((n) => n + 1));

/** Ask the server what the channels this device sees have on now (one request for every view at once). */
export function loadFeed() {
  if (feed.loading) return feed.promise;
  feed.loading = true;
  changed();
  const asked = channelsSeen().map((channel) => channel.id).join("|");
  feed.promise = getJson("api/creators/feed")
    .then((data) => Object.assign(feed, { data, error: null, at: Date.now(), for: asked }))
    .catch((error) => Object.assign(feed, { error: error.message }))
    .finally(() => {
      feed.loading = false;
      changed();
    });
  return feed.promise;
}

/**
 * { data: { live, videos, on, failed }, loading, error }, asked again every minute and a half while shown
 * and `on` (Esports asks only when a channel goes with one of its games).
 */
export function useCreatorsFeed(on = true) {
  const [, bump] = useState(0);
  const asked = channelsSeen().map((channel) => channel.id).join("|");
  useEffect(() => {
    listeners.add(bump);
    return () => listeners.delete(bump);
  }, []);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(loadFeed, FEED_MS);
    return () => clearInterval(timer);
  }, [on]);
  useEffect(() => {
    if (!on || !store.creators || (!asked && !feed.data)) return;
    if (feed.for !== asked || Date.now() - feed.at > FRESH_MS) loadFeed(); // a channel followed or dropped
  }, [on, asked, !!store.creators]);
  return feed;
}

/** Whether a channel this device sees goes with one of these esports games. */
export const creatorsOfGames = (games) => channelsSeen().some((channel) => channel.game && games.includes(channel.game));

/** The live videos of channels that go with these esports games (a channel's own game), for that game's streams. */
export const creatorLives = (games) => (feed.data?.live || []).filter((item) => item.game && games.includes(item.game));

/** How many of the channels this device sees are live now. */
export const creatorsLiveCount = () => Object.values(feed.data?.on || {}).filter(Boolean).length;

// ---- «Para ti» ----------------------------------------------------------------------------------------

function counts(live, videos) {
  const parts = [];
  if (live) parts.push(live === 1 ? t("creators.for.live.one") : t("creators.for.live", { n: live }));
  if (videos) parts.push(videos === 1 ? t("creators.for.new.one") : t("creators.for.new", { n: videos }));
  return parts.join(" · ") || t("creators.for.quiet");
}

/**
 * This device's person's card, in their colour (the house's on a device nobody is recognised on): how
 * many of their channels are live and how many videos are new, and on request the AI's few lines with
 * its picks, each a tap away from playing.
 */
export function ForYou({ live, videos, channels, opening, onPlay, onFind, onTastes = null }) {
  const person = me();
  const smart = !!store.creators?.smart;
  const [digest, setDigest] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDigest(null), [person]);
  const ask = (again = false) => {
    setBusy(true);
    post("api/creators/digest", { again })
      .then((answer) => setDigest(answer))
      .catch((error) => toast(failure(error)))
      .finally(() => setBusy(false));
  };
  const empty = channels.length === 0;
  const title = empty ? t("creators.for.empty") : digest?.headline || counts(live.length, videos.length);
  const text = empty ? t("creators.for.empty_text") : digest?.text || (live.length || videos.length ? null : t("creators.for.quiet_text"));
  const faces = [...new Map([...live, ...videos].map((item) => [item.source, item])).values()].slice(0, 5);
  return html`<section ...${cardAttrs(digest?.design)} class=${`cr-foryou${busy ? " busy" : ""}${digest ? " written" : ""}${live.length ? " on" : ""}`} style=${{ "--who": person ? personColour(person) : "var(--accent)" }} aria-busy=${String(busy)}>
    <header>
      ${person ? html`<${Avatar} id=${person} size="m" />` : html`<span class="avatar m house"><${Icon} name="home" /></span>`}
      <div class="grow">
        <small>${person ? t("creators.for", { name: personName(person) }) : t("creators.for_house")}</small>
        <h3>${title}</h3>
      </div>
      ${smart && !empty && html`<button type="button" class="round cr-ai" disabled=${busy} aria-label=${t(digest ? "creators.for.again" : "creators.for.ask")} title=${t(digest ? "creators.for.again" : "creators.for.ask")} onClick=${() => ask(!!digest)}>
        <${Icon} name=${digest ? "refresh" : "sparkles"} />
      </button>`}
    </header>
    ${text && html`<p>${text}</p>`}
    ${!digest && faces.length > 0 && html`<div class="cr-faces" aria-hidden="true">
      ${faces.map((item) => html`<${ChannelFace} key=${item.source} picture=${item.avatar} name=${item.name} seed=${item.source} live=${live.some((one) => one.source === item.source)} size="s" />`)}
    </div>`}
    ${digest?.picks?.length > 0 && html`<div class="cr-picks">
      <small>${t("creators.for.picks")}</small>
      ${digest.picks.map(
        (pick) => html`<button type="button" key=${pick.id} class=${`cr-pick${opening === pick.url ? " busy" : ""}${!pick.live && episodeState(pick).seen ? " seen" : ""}`} disabled=${!!opening} onClick=${() => onPlay(pick)}>
          <${ChannelFace} picture=${pick.avatar} name=${pick.name} seed=${pick.source} live=${!!pick.live} size="s" />
          <span><b>${pick.title || pick.name}</b><small>${pick.live ? t("blocks.live") : !pick.live && episodeState(pick).seen ? `${pick.name} · ${t("creators.seen")}` : pick.name}</small></span>
          <${Icon} name=${pick.live ? "play" : "chevron"} />
        </button>`,
      )}
    </div>`}
    ${empty
      ? html`<button type="button" class="btn cr-start" onClick=${onFind}><${Icon} name="plus" />${t("creators.add")}</button>`
      : html`<div class="cr-for-actions">
          ${smart && !digest && html`<button type="button" class="chip cr-ask" disabled=${busy} onClick=${() => ask()}><${Icon} name="sparkles" />${t(busy ? "creators.for.writing" : "creators.for.ask")}</button>`}
          ${onTastes && html`<button type="button" class="chip cr-tastes" onClick=${onTastes}><${Icon} name="star" />${t("creators.taste")}</button>`}
        </div>`}
    ${!person && html`<small class="cr-nobody">${t("creators.for.nobody")}</small>`}
    ${digest && html`<footer><${Icon} name="sparkles" />${t("creators.for.made", { time: hourLabel(digest.at * 1000) })}</footer>`}
  </section>`;
}

// ---- what is on, what is new ------------------------------------------------------------------------------

/** Cards of `items`, `shown` at first and the rest a tap away: live ones play, the others open their sheet. */
function ItemRow({ items, shown, label, ...rest }) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  const visible = all ? items : items.slice(0, shown);
  return html`<${MediaRow} label=${label}>
      ${visible.map((item) => html`<${EpisodeCard} key=${item.id} item=${item} ...${rest} />`)}
    <//>
    ${items.length > visible.length && html`<button type="button" class="chip small quiet es-more" onClick=${() => setAll(true)}>${t("blocks.show_all", { n: items.length - visible.length })}</button>`}`;
}

// ---- a channel ------------------------------------------------------------------------------------------

/** What a channel is doing, in a few words: «En directo · 1 h 20», «Próximo: hoy 20:00», «Último directo: hace 2 días». */
export function statusWords(status, now = Date.now()) {
  if (!status) return "";
  if (status.kind === "live") {
    const uptime = since(status.started, now);
    return uptime ? t("creators.status.live", { time: spanWords(uptime) }) : t("creators.status.live_now");
  }
  if (status.kind === "next") return t("creators.status.next", { when: nextWords(status.start, now) });
  return t("creators.status.last", { when: agoWords(status.start, now) });
}

/**
 * A channel: its face, name, site and topic; what it is doing now; ringed in red while it is live; how many
 * of its videos are new to this person and the stars they gave it; who follows it in a corner.
 */
export function CreatorCard({ channel, on = 0, status = null, unseen = 0, stars = 0, onOpen, now = Date.now() }) {
  const person = me();
  const said = statusWords(status, now);
  return html`<button type="button" class=${`cr-card${on ? " live" : ""}`} style=${{ "--face": seedColour(channel.id) }} onClick=${() => onOpen(channel)}
    aria-label=${[channel.name, siteName(channel.platform), said, unseen ? t("creators.new_count", { n: unseen }) : null].filter(Boolean).join(" · ")}>
    <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} live=${on > 0} size="l" />
    <span class="cr-card-text">
      <b>${channel.name}</b>
      <small>${[siteName(channel.platform), channel.topic].filter(Boolean).join(" · ")}</small>
      ${stars > 0 && html`<${Stars} value=${stars} />`}
    </span>
    ${said && html`<span class=${`cr-status ${status.kind}`}>${status.kind === "live" ? html`<${LiveMark} label=${said} />` : said}</span>`}
    <span class="cr-card-foot">
      ${unseen > 0 ? html`<span class="cr-unseen">${unseen === 1 ? t("creators.new_count.one") : t("creators.new_count", { n: unseen })}</span>` : html`<span></span>`}
      <span class="cr-card-who">
        ${person && channel.alerts.includes(person) && html`<span class="cr-bell" title=${t("creators.alert_on")}><${Icon} name="bell" /></span>`}
        <${AvatarStack} ids=${channel.people} house=${channel.house} />
      </span>
    </span>
  </button>`;
}

const FILTERS = ["all", "streams", "videos", "unseen"];
const PAST_SHOWN = 8;

/** A channel's earlier broadcasts and videos beyond the feed's few (GET /api/creators/{id}/episodes), page by page. */
function usePast(channelId) {
  const [state, setState] = useState({ items: [], more: true, cursor: null, busy: false, error: "" });
  const load = (from = state) => {
    if (from.busy || !from.more) return;
    setState({ ...from, busy: true, error: "" });
    const oldest = from.items.reduce((low, item) => Math.min(low, item.start || Infinity), Infinity);
    const query = new URLSearchParams();
    if (Number.isFinite(oldest)) query.set("before", String(oldest));
    if (from.cursor) query.set("cursor", from.cursor);
    getJson(`api/creators/${encodeURIComponent(channelId)}/episodes${String(query) ? `?${query}` : ""}`)
      .then((answer) => setState({ items: uniqueById(from.items, answer.items), more: !!answer.more, cursor: answer.cursor || null, busy: false, error: "" }))
      .catch((error) => setState({ ...from, busy: false, more: false, error: /HTTP 404/.test(error.message) ? "" : failure(error) }));
  };
  useEffect(() => load({ items: [], more: true, cursor: null, busy: false, error: "" }), [channelId]);
  return { ...state, load: () => load() };
}

/**
 * Everything about one channel: the stars this person gives it, what it is doing, what it has live, its
 * last broadcast with its recap («resumen anterior»), its earlier episodes to pick from, and what this
 * person can do with it.
 */
export function ChannelSheet({ channelId, live, videos, info = {}, opening, canWatch, onPlay, onEpisode, onSeek, onClose }) {
  const person = me();
  const now = useNow(60_000);
  const channel = channelsSeen().find((item) => item.id === channelId);
  const [topic, setTopic] = useState(channel?.topic || "");
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState("all");
  const [shown, setShown] = useState(PAST_SHOWN);
  const past = usePast(channelId);
  const lives = live.filter((item) => item.source === channelId);
  const last = info.last ? { ...info.last, source: info.last.source || channelId, name: info.last.name || channel?.name, avatar: info.last.avatar || channel?.avatar } : null;
  const earlier = uniqueById(videos.filter((item) => item.source === channelId), last ? [last] : [], past.items.map((item) => ({ ...item, source: item.source || channelId, name: item.name || channel?.name })))
    .filter((item) => !item.live && item.kind !== "live")
    .sort((a, b) => (b.start || 0) - (a.start || 0));
  const known = useEpisodes(earlier.map((item) => item.id));
  const recap = useRecap(last?.id || "");
  useEffect(() => {
    if (!channel) onClose(); // dropped here or elsewhere: nothing left to show
  }, [!!channel]);
  if (!channel) return null;
  const mine = isMine(channel, person);
  const change = (body, method = "PATCH", query = "") => {
    setBusy(true);
    return post(`api/creators/${encodeURIComponent(channel.id)}${query}`, method === "PATCH" ? body : undefined, method)
      .then(keep)
      .catch((error) => toast(failure(error)))
      .finally(() => setBusy(false));
  };
  const leave = (house) => change(null, "DELETE", house ? "?from=house" : "").then(() => toast(t("creators.sheet.gone")));
  const others = household().filter((one) => one.id !== person && !channel.people.includes(one.id));
  const games = store.esports?.games || [];
  const status = channelStatus(info, lives, now);
  const colour = lives.length ? "#e5484d" : seedColour(channel.id);
  const sharePath = `canal/${channel.platform}/${channel.platform === "youtube" ? channel.channel_id : channel.handle}`;
  const before = earlier.filter((item) => item.id !== last?.id); // the last one has its own place above
  const filtered = filterEpisodes(before, filter, known.items);
  const stars = known.stars[channel.id] || 0;
  const said = statusWords(status, now);
  return html`<${Sheet} className="lit cr-sheet" glow=${[rgbOf(colour)]} label=${channel.name} title=${channel.name}
    subtitle=${[siteName(channel.platform), channel.handle].filter(Boolean).join(" · ")} onClose=${onClose}>
    <div class="cr-sheet-head">
      <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} live=${lives.length > 0} size="xl" />
      <div class="grow">
        ${said && html`<span class=${`cr-status big ${status.kind}`}>${status.kind === "live" ? html`<${LiveMark} label=${said} />` : said}</span>`}
        ${status?.kind === "next" && status.title && html`<small class="cr-next">${status.title}</small>`}
        <div class="cr-rate">
          <small>${t(stars ? "creators.stars.yours" : "creators.stars.ask")}</small>
          <${Stars} value=${stars} label=${t("creators.stars.ask")} onPick=${(n) => starChannel(channel.id, n)} />
        </div>
      </div>
    </div>
    <div class="cr-about">
      ${channel.topic && html`<span class="tag">${channel.topic}</span>`}
      ${channel.note ? html`<p class="cr-note"><${Icon} name="sparkles" />${channel.note}</p>` : channel.about && html`<p>${channel.about}</p>`}
      <a class="cr-site" href=${channel.url} target="_blank" rel="noopener noreferrer">${t("creators.sheet.open", { site: siteName(channel.platform) })}<${Icon} name="external" /></a>
    </div>

    ${lives.length > 0 && html`<div class="group-title"><span>${t("creators.sheet.live")}</span><span class="count">${lives.length}</span></div>
      <${ItemRow} items=${lives} shown=${4} label=${t("creators.sheet.live")} opening=${opening} canWatch=${canWatch} onPlay=${onPlay} onOpen=${onEpisode} now=${now} />`}

    ${last && html`<div class="group-title"><span>${t("creators.sheet.last")}</span></div>
      <div class="cr-last">
        <${EpisodeRow} item=${last} onOpen=${onEpisode} now=${now} />
        ${!recap.answer && !recap.busy && store.creators?.smart && html`<button type="button" class="chip cr-ask cr-recap-ask" onClick=${recap.ask}><${Icon} name="sparkles" />${t("creators.sheet.recap")}</button>`}
        ${recap.error && html`<button type="button" class="chip small" onClick=${recap.ask}><${Icon} name="refresh" />${t("creators.recap.again")}</button>`}
      </div>
      <${RecapCard} recap=${recap.answer} busy=${recap.busy} error=${recap.error} onSeek=${(at) => onSeek(last, at)} />`}

    <div class="group-title"><span>${t("creators.sheet.past")}</span>${before.length > 0 && html`<span class="count">${before.length}${past.more ? "+" : ""}</span>`}</div>
    ${before.length > 0 && html`<div class="chips cr-filter" role="group" aria-label=${t("creators.sheet.past")}>
      ${FILTERS.map((key) => html`<button type="button" class="chip small" key=${key} aria-pressed=${String(filter === key)} onClick=${() => setFilter(key)}>${t(`creators.filter.${key}`)}</button>`)}
    </div>`}
    ${filtered.length > 0
      ? html`<div class="cr-episodes">${filtered.slice(0, shown).map((item) => html`<${EpisodeRow} key=${item.id} item=${item} onOpen=${onEpisode} now=${now} />`)}</div>`
      : past.busy
        ? html`<small class="hint es-note" role="status">${t("creators.sheet.loading")}</small>`
        : html`<small class="hint es-note">${t(before.length ? "creators.filter.none" : "creators.sheet.no_videos")}</small>`}
    ${past.error && html`<small class="es-error" role="alert">${past.error}</small>`}
    ${(filtered.length > shown || past.more) && before.length > 0 && html`<button type="button" class="chip small quiet es-more" disabled=${past.busy}
      onClick=${() => (filtered.length > shown ? setShown(shown + PAST_SHOWN) : past.load())}>${t(past.busy ? "creators.sheet.loading" : "creators.sheet.more")}</button>`}

    <div class="cr-sheet-controls">
      <div class="switch-row">
        <span class="grow">${t("creators.sheet.alert")}<br /><small>${t(person ? "creators.sheet.alert.hint" : "creators.sheet.alert.nobody")}</small></span>
        <${Toggle} on=${!!person && channel.alerts.includes(person)} disabled=${!person || busy} label=${t("creators.sheet.alert")} onChange=${(on) => change({ alert: on })} />
      </div>
      <div class="switch-row">
        <span class="grow">${t("creators.sheet.house")}<br /><small>${t("creators.sheet.house.hint")}</small></span>
        <${Toggle} on=${channel.house} disabled=${busy} label=${t("creators.sheet.house")} onChange=${(on) => (on ? change({ share: "house" }) : leave(true))} />
      </div>
      <div class="cr-people">
        <small>${channel.people.length ? t("creators.sheet.followers") : t("creators.sheet.only_house")}</small>
        <div class="chips">
          ${channel.people.map((id) => html`<span class="chip small cr-who" key=${id}><${Avatar} id=${id} />${id === person ? personName(id) : t("creators.sheet.shared", { name: personName(id) })}</span>`)}
        </div>
      </div>
      ${others.length > 0 && html`<div class="cr-people">
        <small>${t("creators.sheet.share")}</small>
        <div class="chips">
          ${others.map((one) => html`<button type="button" class="chip small" key=${one.id} disabled=${busy} onClick=${() => change({ share: one.id })}><${Avatar} id=${one.id} name=${one.name} />${t("creators.sheet.share_with", { name: one.name })}</button>`)}
          <${ShareButton} className="chip small" title=${channel.name} text=${t("creators.shared.text")} path=${sharePath} />
        </div>
      </div>`}
      ${others.length === 0 && html`<div class="chips"><${ShareButton} className="chip small" title=${channel.name} text=${t("creators.shared.text")} path=${sharePath} /></div>`}
      <form class="es-link" onSubmit=${(event) => { event.preventDefault(); change({ topic: topic.trim() }); }}>
        <label class="tv-field">
          <${Icon} name="pen" />
          <input type="text" value=${topic} maxlength="32" placeholder=${t("creators.sheet.topic.hint")} aria-label=${t("creators.sheet.topic")} autocomplete="off" disabled=${busy} onInput=${(event) => setTopic(event.target.value)} />
        </label>
        <button type="submit" class="btn small" disabled=${busy || topic.trim() === (channel.topic || "")}>${t("creators.sheet.save")}</button>
      </form>
      ${games.length > 0 && html`<div class="cr-people">
        <small>${t("creators.sheet.game")}</small>
        <div class="chips">
          <button type="button" class="chip small" aria-pressed=${String(!channel.game)} disabled=${busy} onClick=${() => change({ game: "" })}>${t("creators.sheet.game.none")}</button>
          ${games.map((game) => html`<button type="button" class="chip small" key=${game.key} aria-pressed=${String(channel.game === game.key)} disabled=${busy} onClick=${() => change({ game: game.key })}>${gameName(game.key)}</button>`)}
        </div>
      </div>`}
      <div class="cr-leave">
        ${mine && html`<button type="button" class="btn quiet" disabled=${busy} onClick=${() => leave(false)}><${Icon} name="x" />${t("creators.sheet.unfollow")}</button>`}
        ${channel.house && html`<button type="button" class="btn quiet" disabled=${busy} onClick=${() => leave(true)}><${Icon} name="home" />${t("creators.sheet.unfollow_house")}</button>`}
      </div>
    </div>
  <//>`;
}

// ---- adding channels --------------------------------------------------------------------------------------

/** A channel offered to follow: who it is as its site says, live or not, the AI's word on it, and the ways to follow it. */
export function ProposalCard({ design, item, busy, done, onFollow }) {
  const person = me();
  const following = item.following || done === "me" || (!person && done === "house");
  let where = "";
  try {
    where = `${new URL(item.url).hostname.replace(/^www\./, "")}/${item.handle || ""}`.replace(/\/$/, "");
  } catch {
    where = item.url;
  }
  return html`<article ...${cardAttrs(design)} class=${`cr-proposal${item.live ? " live" : ""}`} style=${{ "--face": seedColour(item.id) }}>
    <${ChannelFace} picture=${item.avatar} name=${item.name} seed=${item.id} live=${item.live > 0} size="m" />
    <div class="cr-proposal-text">
      <b>${item.name}</b>
      <small>${[siteName(item.platform), item.topic].filter(Boolean).join(" · ")}</small>
      ${item.live > 0 && html`<${LiveMark} label=${item.live > 1 ? t("creators.find.lives", { n: item.live }) : t("creators.find.live")} />`}
      ${item.note ? html`<p class="cr-note"><${Icon} name="sparkles" />${item.note}</p>` : item.about && html`<p>${item.about}</p>`}
      <a href=${item.url} target="_blank" rel="noopener noreferrer">${where}<${Icon} name="external" /></a>
    </div>
    <div class="cr-proposal-actions">
      ${following
        ? html`<span class="tag ok"><${Icon} name="check" />${t("creators.find.following")}</span>`
        : person && html`<button type="button" class="btn small primary" disabled=${!!busy} onClick=${() => onFollow(item, false)}><${Icon} name="plus" />${t("creators.find.follow")}</button>`}
      ${done === "house"
        ? html`<span class="tag"><${Icon} name="home" />${t("creators.house")}</span>`
        : !following || person ? html`<button type="button" class="chip small" disabled=${!!busy || done === "house"} onClick=${() => onFollow(item, true)}><${Icon} name="home" />${t("creators.find.follow_house")}</button>` : null}
    </div>
  </article>`;
}

/** Follow a proposal, for this person or for the house; resolves to how ("me", "house") or null. */
function useFollow() {
  const [busy, setBusy] = useState("");
  const [done, setDone] = useState({});
  const follow = (item, house) => {
    setBusy(item.proposal);
    return post("api/creators/follow", { proposal: item.proposal, house })
      .then((answer) => {
        keep(answer);
        setDone((all) => ({ ...all, [item.proposal]: house || !me() ? "house" : "me" }));
        toast(t(house || !me() ? "creators.find.followed_house" : "creators.find.followed", { name: item.name }));
        loadFeed();
      })
      .catch((error) => toast(failure(error)))
      .finally(() => setBusy(""));
  };
  return { busy, done, follow };
}

const findLabel = (key) => t("creators.find." + key);

function SearchCards({ design, items, esports, onPlay, canWatch }) {
  const [site, setSite] = useState("");
  const [kind, setKind] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [reveal, setReveal] = useState(false);
  const platforms = [...new Set(items.map((item) => item.platform).filter(Boolean))];
  const selected = platforms.includes(site) ? site : "";
  const matches = items.filter((item) => !selected || item.platform === selected);
  const live = matches.filter((item) => item.live).length;
  const mixed = live > 0 && live < matches.length;
  const shown = !mixed || !kind ? matches : matches.filter((item) => !!item.live === (kind === "live"));
  if (!items.length) return null;
  const shield = !store.esports?.spoilers && items.some((item) => mayspoil(item, esports));
  const canReveal = shield && shown.some((item) => mayspoil(item, esports) && (item.thumb || item.title !== item.name || item.seconds));
  const lead = shown[0]?.live && !shown[1]?.live ? shown[0] : null;
  const grid = lead ? shown.slice(1) : shown;
  const pick = (value) => { setSite(value); setKind(""); setExpanded(false); };
  return html`<section class="cr-results" ...${cardAttrs(design)}>
    <div class="group-title"><span>${findLabel("watch")} · ${shown.length}</span><small>${findLabel(canWatch || "here")}</small></div>
    ${platforms.length > 1 && html`<div class="chips">
      ${["", ...platforms].map((id) => html`<button type="button" class="chip small" key=${id} aria-pressed=${String(selected === id)} onClick=${() => pick(id)}>${id ? siteName(id) : findLabel("all")}</button>`)}
    </div>`}
    ${mixed && html`<div class="chips">
      ${["live", "videos"].map((id) => html`<button type="button" class="chip small" aria-pressed=${String(kind === id)} onClick=${() => { setKind(kind === id ? "" : id); setExpanded(false); }}>
        ${findLabel(id)} · ${id === "live" ? live : matches.length - live}
      </button>`)}
    </div>`}
    ${canReveal && html`<button class="chip small" type="button" aria-pressed=${String(reveal)} onClick=${() => setReveal(!reveal)}>
      <${Icon} name=${reveal ? "eyeoff" : "eye"} />${findLabel(reveal ? "hide" : "reveal")}
    </button>`}
    ${lead && html`<button class="cr-lead" type="button" onClick=${() => onPlay(lead)}>
      <${ChannelFace} picture=${lead.avatar} name=${lead.name} seed=${lead.name} size="m" />
      <span>
        <${LiveMark} label=${[t("creators.live_caps"), lead.viewers && compactNumber(lead.viewers)].filter(Boolean).join(" · ")} />
        <b>${shield && !reveal && mayspoil(lead, esports) ? lead.say || lead.name : lead.title || lead.name}</b>
        <small>${[lead.platform && siteName(lead.platform), lead.name].filter(Boolean).join(" · ")}</small>
      </span>
      <${Icon} name="play" />
    </button>`}
    <div class="cr-media-grid">
      ${grid.slice(0, expanded ? grid.length : 4).map((item) => {
        const hidden = shield && !reveal && mayspoil(item, esports);
        // The AI's few words name it without giving it away; without them, only whose it is.
        const title = hidden || !item.title ? item.say || item.name : item.title;
        const date = item.published || (item.start && shortDate(item.start * 1000));
        const said = item.say !== title && item.say;
        const subtitle = [said, item.name !== title && item.name, date, !hidden && !said && item.audience].filter(Boolean).join(" · ");
        const badge = item.live ? html`<${LiveMark} label=${t("creators.live_caps")} />` : null;
        return html`<${MediaCard} key=${item.url} picture=${!hidden && item.thumb} badge=${badge}
          corner=${item.platform && { text: siteName(item.platform), tone: item.platform }}
          title=${title} subtitle=${subtitle} wrap
          meta=${item.live && item.viewers ? compactNumber(item.viewers) : !hidden && (item.duration || (item.seconds && spanWords(item.seconds)))}
          label=${t(labelOn("creators.watch", canWatch), { name: title })}
          onClick=${() => onPlay(item)} />`;
      })}
    </div>
    ${grid.length > 4 && html`<button type="button" class="chip small" onClick=${() => setExpanded(!expanded)}>${findLabel(expanded ? "less" : "more")}</button>`}
  </section>`;
}

const RECENT_PREF = "creators.recent"; // what this device searched last, a JSON list
function recentSearches() {
  try {
    return withRecent(JSON.parse(readPref(RECENT_PREF) || "[]"), "");
  } catch {
    return [];
  }
}

/** Before anything is typed: what was searched last here, and what is on these days. `onPick(text)`. */
export function SearchIdeas({ more = [], onPick }) {
  const [recent, setRecent] = useState(recentSearches);
  const ideas = [...new Set([...scheduleIdeas(store.esports?.briefs), ...more])].filter((idea) => !recent.includes(idea));
  const chips = (list, icon) => html`<div class="chips">
    ${list.map((idea) => html`<button type="button" class="chip small" key=${idea} onClick=${() => onPick(idea)}>${icon && html`<${Icon} name=${icon} />`}${idea}</button>`)}
  </div>`;
  return html`<div class="cr-ideas">
    ${recent.length > 0 && html`<div class="cr-ideas-head"><small>${findLabel("recent")}</small>
        <button type="button" class="chip small quiet" onClick=${() => { writePref(RECENT_PREF, null); setRecent([]); }}>${findLabel("clear")}</button></div>
      ${chips(recent, "clock")}`}
    ${ideas.length > 0 && html`<small>${findLabel("ideas")}</small>${chips(ideas)}`}
  </div>`;
}

/** What the AI says of the request, and what to ask next, a tap away. */
function Answer({ text, followUps, onAsk }) {
  if (!text && !(followUps.length && onAsk)) return null;
  return html`<section class="cr-answer" aria-label=${findLabel("answer")}>
    ${text && html`<p role="status"><${Icon} name="sparkles" /><span>${text}</span></p>`}
    ${onAsk && followUps.length > 0 && html`<div class="chips" role="group" aria-label=${findLabel("next")}>
      ${followUps.map((one) => html`<button type="button" class="chip small" key=${one} onClick=${() => onAsk(one)}>${one}</button>`)}
    </div>`}
  </section>`;
}

/**
 * Shared by the game and creator sheets. Typing only reads this viewer's local snapshot. «Buscar con IA» shows
 * what it has as it comes: first what the house knows and the platforms give, then what the web adds (`more`).
 * `onAsk(text)` takes a follow-up; with `auto` the AI is asked as soon as this opens.
 */
export function ContentResults({ query, esports = false, media = [], onPlay, onOpenChannel, onAsk = null, auto = false, canWatch }) {
  const [local, setLocal] = useState(null);
  const [found, setFound] = useState(null);
  const [asking, setAsking] = useState("");
  const [error, setError] = useState("");
  const leave = useRef(null);
  const { busy, done, follow } = useFollow();
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      getJson(`api/creators/search?q=${encodeURIComponent(query)}`)
        .then((answer) => alive && setLocal(answer))
        .catch(() => alive && setLocal({ failed: true }));
    }, 180);
    return () => { alive = false; clearTimeout(timer); };
  }, [query]);
  const run = async (how) => {
    if (asking) return;
    setError("");
    setAsking(how);
    writePref(RECENT_PREF, JSON.stringify(withRecent(recentSearches(), query)));
    try {
      if (how === "find") setFound({ ...(await post("api/creators/find", { query })), how });
      else {
        leave.current = new AbortController();
        await streamed("api/creators/discover", { query, stream: true }, ({ type, ok, ...said }) => {
          if (type === "error") throw new Error(said.error);
          setFound({ ...said, how });
        }, leave.current.signal);
      }
    } catch (e) {
      if (e.name === "AbortError") return;
      setFound((now) => now && { ...now, more: false }); // what had come stays
      setError(failure(e));
    } finally { setAsking(""); }
  };
  useEffect(() => () => leave.current?.abort(), []); // closed or typing something else: the search stops there
  useEffect(() => {
    if (auto && store.creators?.smart) run("discover");
  }, []);
  const hits = local?.channels || [];
  const proposals = found?.proposals || [];
  const items = mediaResults(found?.items || proposals.flatMap((p) => p.streams || []), media, local?.items || []);
  // While the web is searched it waits where the news will come: at the top for the answer, or after what is
  // already there. So what can be tapped barely moves when it goes.
  const below = !!found?.more && !!found.answer;
  const thinking = asking && html`<div class="cr-thinking" role="status"><${Icon} name=${asking === "find" ? "search" : "sparkles"} /><b>${findLabel(asking === "find" ? "checking" : found?.more ? "asking" : "sorting")}</b><i></i><i></i></div>`;
  return html`<div class="cr-found">
    <form class="cr-actions" id="content-search" onSubmit=${(e) => { e.preventDefault(); run("find"); }}>
      <button type="submit" class="cr-check" disabled=${!!asking}><${Icon} name="search" /><span><b>${findLabel("platforms")}</b><small>YouTube · Twitch · Kick</small></span></button>
      ${store.creators?.smart && !query.includes("/") && !query.startsWith("@") && html`<button class="cr-ai-go" type="button" disabled=${!!asking} onClick=${() => run("discover")}>
        <${Icon} name="sparkles" /><span><b>${findLabel("ai")}</b><small>${findLabel("ai.hint")}</small></span>
      </button>`}
    </form>
    ${!below && thinking}
    ${found?.how === "discover" && html`<${Answer} text=${found.answer} followUps=${found.follow_ups || []} onAsk=${onAsk} />`}
    ${error && html`<small class="es-error" role="alert">${error}</small>`}
    ${local?.failed && html`<small class="hint">${t("esports.find.unavailable")}</small>`}
    ${found?.failed?.length > 0 && html`<small class="hint" role="status">${findLabel("partial")} · ${found.failed.map(siteName).join(", ")}</small>`}
    ${found && !asking && !proposals.length && !found.items?.length && !found.answer && html`<small class="hint" role="status">${findLabel("none")}</small>`}
    <${SearchCards} design=${found?.design} key=${found?.how || "local"} items=${items} esports=${esports} onPlay=${onPlay} canWatch=${canWatch} />
    ${below && thinking}
    ${proposals.length > 0 && html`<div class="group-title"><span>${t("esports.view.channels")} · ${proposals.length}</span></div>`}
    ${proposals.map((item, index) => html`<${ProposalCard} design=${!items.length && index === 0 && found.design} key=${item.proposal} item=${item} busy=${busy} done=${done[item.proposal]} onFollow=${follow} />`)}
    ${hits.length > 0 && onOpenChannel && html`<div class="cr-hits">
      <small>${findLabel("yours")}</small>
      ${hits.map((channel) => html`<button type="button" class="cr-hit" key=${channel.id} onClick=${() => onOpenChannel(channel.id)}>
        <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} size="s" />
        <span><b>${channel.name}</b><small>${[siteName(channel.platform), channel.topic].filter(Boolean).join(" · ")}</small></span>
        <${Icon} name="chevron" />
      </button>`)}
    </div>`}
  </div>`;
}

export function CreatorFinder({ initialQuery = "", onClose, onOpenChannel, onPlay, canWatch }) {
  const [text, setText] = useState(initialQuery.slice(0, 120));
  const [asked, setAsked] = useState(""); // a follow-up tapped: the AI is asked at once
  const query = text.trim();
  const ask = (next) => { setAsked(next); setText(next); };
  return html`<${Sheet} className="cr-finder-panel" title=${findLabel("title")} label=${findLabel("title")} onClose=${onClose}>
    <div class="cr-finder">
      <label class="tv-field">
        <${Icon} name="search" />
        <input type="search" form="content-search" value=${text} maxlength="120" placeholder=${findLabel("hint")} aria-label=${findLabel("hint")} autocomplete="off" enterkeyhint="search" onInput=${(e) => setText(e.target.value)} />
        ${text && html`<button type="button" class="tv-field-clear" aria-label=${findLabel("clear")} onClick=${() => setText("")}><${Icon} name="x" /></button>`}
      </label>
      ${!me() && html`<small class="cr-nobody">${t("creators.for.nobody")}</small>`}
      ${!query && html`<${SearchIdeas} more=${["La Casa de los Gemelos VIP", ...[1, 2, 3, 4].map((n) => findLabel("idea." + n))]} onPick=${setText} />`}
      ${query.length >= 2 && html`<${ContentResults} key=${query} query=${query} onAsk=${ask} auto=${asked === query} onOpenChannel=${onOpenChannel} onPlay=${onPlay} canWatch=${canWatch} />`}
    </div>
  <//>`;
}

// ---- a channel somebody sent ----------------------------------------------------------------------------

/** The channel a link names (#/canal/youtube/UC…, #/canal/twitch/login, #/canal/kick/slug), or null. */
export function sharedFromHash(hash = location.hash) {
  const found = hash.match(/^#\/canal\/(youtube|twitch|kick)\/([\w@.-]{3,40})$/);
  return found ? { platform: found[1], id: found[2] } : null;
}

// A channel a link asked for (main.js), kept until the Esports tab takes it: an «atalaya:channel» event
// tells a tab that is already open.
let sharedAsked = null;
export const askShared = (shared) => {
  sharedAsked = shared;
  dispatchEvent(new Event("atalaya:channel"));
};
export const takeShared = () => {
  const shared = sharedAsked;
  sharedAsked = null;
  return shared;
};

/** What a link sent from another device opens: the channel checked again on its site, then asked. */
export function SharedChannel({ platform, id, onClose }) {
  const [state, setState] = useState({ busy: true });
  const { busy, done, follow } = useFollow();
  useEffect(() => {
    const source = platform === "youtube" ? (id.startsWith("@") ? id : `youtube.com/channel/${id}`) : platform === "kick" ? `kick.com/${id}` : `twitch.tv/${id}`;
    post("api/creators/check", { channel: source })
      .then((answer) => setState({ item: answer.proposals?.[0] || null }))
      .catch((error) => setState({ error: failure(error) }));
  }, [platform, id]);
  return html`<${Sheet} className="cr-finder-panel" title=${t("creators.shared.title")} label=${t("creators.shared.title")} onClose=${onClose}>
    <div class="cr-finder">
      ${state.busy && html`<small class="hint" role="status">${t("creators.shared.checking")}</small>`}
      ${state.error && html`<small class="es-error" role="alert">${state.error}</small>`}
      ${!state.busy && !state.error && !state.item && html`<small class="hint">${t("creators.shared.gone")}</small>`}
      ${state.item && html`<${ProposalCard} item=${state.item} busy=${busy} done=${done[state.item.proposal]} onFollow=${follow} />`}
      ${!me() && html`<small class="cr-nobody">${t("creators.for.nobody")}</small>`}
    </div>
  <//>`;
}

// ---- the pane -----------------------------------------------------------------------------------------

function scopes(person) {
  if (!person) return [];
  return [
    { id: "all", label: t("creators.scope.all"), person },
    { id: "mine", label: t("creators.scope.mine"), icon: "user" },
    { id: "house", label: t("creators.scope.house"), icon: "home" },
  ];
}
const inScope = (channel, scope, person) => (scope === "mine" ? isMine(channel, person) : scope === "house" ? channel.house : true);

/**
 * «Canales»: this person's card, what they left half watched, what the house thinks they will like most, what
 * their channels and the house's have live and new, and the channels themselves. `open(url, shield)` plays
 * as Esports does (the TV through its PC, or here) and `seek(url, at)` at a moment; `ask` ({ q }) opens the
 * finder with that text (Esports' search hands it over).
 */
export function CreatorsPane({ open, seek = null, opening, canWatch, ask = null }) {
  const found = useCreatorsFeed();
  const person = me();
  const now = useNow(60_000);
  const [scope, setScope] = useState(() => readPref(SCOPE_PREF) || "all");
  const [finding, setFinding] = useState(ask ? ask.q : null);
  const [sheet, setSheet] = useState(null);
  const [episode, setEpisode] = useState(null);
  const [tastes, setTastes] = useState(false);
  useEffect(() => {
    if (ask) setFinding(ask.q);
  }, [ask]);
  const options = scopes(person);
  const chosen = options.some((option) => option.id === scope) ? scope : "all";
  const channels = channelsSeen().filter((channel) => inScope(channel, chosen, person));
  const ids = new Set(channels.map((channel) => channel.id));
  const data = found.data || {};
  const info = data.channels || {};
  const live = (data.live || []).filter((item) => ids.has(item.source));
  const videos = (data.videos || []).filter((item) => ids.has(item.source));
  const forYou = (data.for_you || []).filter((item) => ids.has(item.source));
  const lasts = Object.entries(info).filter(([id, one]) => ids.has(id) && one?.last).map(([id, one]) => ({ ...one.last, source: one.last.source || id }));
  const held = uniqueById(forYou, videos, lasts).filter((item) => !item.live);
  const known = useEpisodes(held.map((item) => item.id));
  const heldIds = new Set(held.map((item) => item.id));
  const away = Object.entries(known.progress).filter(([id, one]) => one && !one.done && !heldIds.has(id)).map(([id]) => id);
  const looked = useLooked(away).map((found) => itemFromDetails(found, known.progress[found.id]));
  if (!store.creators) return null;
  const pick = (id) => {
    writePref(SCOPE_PREF, id);
    setScope(id);
  };
  const on = data.on || {};
  const play = (item) => open(item.url, shieldFor(item));
  // A moment inside it: where Esports jumps (the TV's PC, or here without the site's bar for an esports
  // channel); anything else here keeps the site's own bar.
  const seekTo = (item, at) => {
    const shield = shieldFor(item);
    if (seek && (canWatch || shield)) return seek(item.url, at, shield);
    if (!canWatch) return seekHere(item.url, at, { shield });
    return open(item.url, shield);
  };
  const going = continueItems(known.progress, uniqueById(held, looked.filter(Boolean))).filter((item) => ids.has(item.source) || !item.source);
  const goingIds = new Set(going.map((item) => item.id));
  const picks = forYou.filter((item) => !goingIds.has(item.id) && (item.live || !episodeState(item).seen));
  const fresh = unseenFirst(videos.filter((item) => !goingIds.has(item.id)), known.items);
  const itemsOf = (channel) => uniqueById(data.videos || [], lasts).filter((item) => item.source === channel.id);
  // Live ones first, then one's own, then the newest followed.
  const ordered = [...channels].sort((a, b) => Number(!!on[b.id]) - Number(!!on[a.id]) || Number(isMine(b, person)) - Number(isMine(a, person)));
  const rest = { opening, canWatch, onPlay: play, onOpen: setEpisode, now };
  return html`<div class="cr">
    <button type="button" class="tv-field es-find" onClick=${() => setFinding("")}><${Icon} name="search" />${findLabel("title")}<${Icon} name="chevron" /></button>
    <${ForYou} live=${live} videos=${videos} channels=${channels} opening=${opening} onPlay=${(item) => (item.live ? play(item) : setEpisode(item))}
      onFind=${() => setFinding("")} onTastes=${channels.length ? () => setTastes(true) : null} />
    <${WhoseChips} options=${options} chosen=${chosen} onPick=${pick} label=${t("creators.scope")} />

    ${going.length > 0 && html`<div class="group-title"><span>${t("creators.continue")}</span><span class="count">${going.length}</span></div>
      <${ItemRow} key=${`c${chosen}`} items=${going} shown=${6} label=${t("creators.continue")} ...${rest} />`}

    ${picks.length > 0 && html`<div class="group-title"><span>${t("creators.picks")}</span><small class="cr-picks-hint">${t("creators.picks.hint")}</small></div>
      <${ItemRow} key=${`p${chosen}`} items=${picks} shown=${8} label=${t("creators.picks")} score reason ...${rest} />`}

    ${(live.length > 0 || (found.loading && !found.data && channels.length > 0)) &&
    html`<div class="group-title"><span>${t("creators.live")}</span>${live.length > 0 && html`<span class="count">${live.length}</span>`}</div>`}
    ${live.length > 0
      ? html`<${ItemRow} key=${chosen} items=${live} shown=${LIVE_SHOWN} label=${t("creators.live")} score ...${rest} />`
      : found.loading && !found.data && channels.length > 0 && html`<small class="hint es-note">${t("creators.loading")}</small>`}
    ${data.failed?.some((id) => ids.has(id)) && html`<small class="hint es-note">${t("creators.partial")}</small>`}

    ${fresh.length > 0 &&
    html`<div class="group-title"><span>${t("creators.new")}</span>${fresh.some((item) => !episodeState(item).seen) && html`<span class="count">${fresh.filter((item) => !episodeState(item).seen).length}</span>`}</div>
      <${ItemRow} key=${`n${chosen}`} items=${fresh} shown=${NEW_SHOWN} label=${t("creators.new")} ...${rest} />`}

    <div class="group-title">
      <span>${t("creators.channels")}</span>${channels.length > 0 && html`<span class="count">${channels.length}</span>`}
      <span class="grow"></span>
      <button type="button" class="chip small" onClick=${() => setFinding("")}><${Icon} name="plus" />${t("creators.add")}</button>
    </div>
    <div class="cr-grid">
      ${ordered.map((channel) => {
        const lives = live.filter((item) => item.source === channel.id);
        return html`<${CreatorCard} key=${channel.id} channel=${channel} on=${on[channel.id] || 0} now=${now}
          status=${channelStatus(info[channel.id], lives, now)} unseen=${unseenCount(itemsOf(channel), info[channel.id], known.items)}
          stars=${known.stars[channel.id] || 0} onOpen=${(item) => setSheet(item.id)} />`;
      })}
      <button type="button" class="cr-card cr-add" onClick=${() => setFinding("")}>
        <span class="cr-add-icon"><${Icon} name="plus" /></span>
        <span class="cr-card-text"><b>${t("creators.add")}</b><small>${t("creators.add.hint")}</small></span>
      </button>
    </div>

    ${finding !== null && html`<${CreatorFinder} canWatch=${canWatch} onPlay=${(item) => { setFinding(null); play(item); }} initialQuery=${finding} onClose=${() => setFinding(null)} onOpenChannel=${(id) => { setFinding(null); setSheet(id); }} />`}
    ${sheet && html`<${ChannelSheet} channelId=${sheet} live=${data.live || []} videos=${data.videos || []} info=${info[sheet] || {}} ...${rest}
      onEpisode=${setEpisode} onSeek=${seekTo} onClose=${() => setSheet(null)} />`}
    ${tastes && html`<${TastesSheet} channels=${channelsSeen()} onClose=${() => setTastes(false)} onOpenChannel=${(id) => { setTastes(false); setSheet(id); }} />`}
    ${episode && html`<${EpisodeSheet} key=${episode.id} item=${episode} opening=${opening} canWatch=${canWatch} now=${now} onPlay=${play} onSeek=${seekTo}
      onChannel=${sheet === episode.source ? null : () => { setEpisode(null); setSheet(episode.source); }} onClose=${() => setEpisode(null)} />`}
  </div>`;
}
