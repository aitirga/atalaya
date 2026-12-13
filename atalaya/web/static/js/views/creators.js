// The channels each person follows (creators.py): YouTube channels and Twitch streamers, what they have live
// now and what is new. It is the «Canales» side of the TV's «Esports» tab (esports.js), and its pieces stand
// on their own:
//
//   ForYou         this device's person's own card, in their colour: what is live and new for them, and on
//                  request the AI's few lines and its picks («Para ti»)
//   CreatorCard    a channel, ringed in red while it is live, with who follows it; a tap opens its sheet
//   ChannelSheet   what it has on and its latest, «Avísame», for the whole house or for somebody, a link to
//                  send, what it is about and its esports game, and leaving it
//   CreatorFinder  adding channels: what is followed already (no AI), a channel or a link checked as it is
//                  (no AI), and the AI's search of the web, every channel checked on its site first
//   SharedChannel  what a link sent from another device opens (#/canal/youtube/UC…): checked again, then asked
//
// Each browser is sent only the house's channels and its own person's (the server cuts them); «Míos» and «De
// la casa» narrow that down. What is played goes where Esports plays: on the TV through its PC, or here.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { ChannelFace, LiveMark, MediaCard, MediaRow, compactNumber, dayLabel, daysAway, hourLabel, seedColour, shortDate } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Avatar, AvatarStack, WhoseChips, household, me, personColour, personName } from "../people.js";
import { ShareButton } from "../share.js";
import { Sheet } from "../sheet.js";
import { readPref, refresh, store, toast, writePref } from "../store.js";
import "../strings-creators.js";
import { Toggle } from "../ui.js";
import { gameName } from "./esports-search.js";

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
/** An esports channel opens with the site hidden while the house hides results; anything else, as it is. */
const shieldFor = (item) => !!item.game && !store.esports?.spoilers;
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
export function ForYou({ live, videos, channels, opening, onPlay, onFind }) {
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
  return html`<section class=${`cr-foryou${busy ? " busy" : ""}${digest ? " written" : ""}${live.length ? " on" : ""}`} style=${{ "--who": person ? personColour(person) : "var(--accent)" }} aria-busy=${String(busy)}>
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
        (pick) => html`<button type="button" key=${pick.id} class=${`cr-pick${opening === pick.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => onPlay(pick)}>
          <${ChannelFace} picture=${pick.avatar} name=${pick.name} seed=${pick.source} live=${!!pick.live} size="s" />
          <span><b>${pick.title || pick.name}</b><small>${pick.live ? t("blocks.live") : pick.name}</small></span>
          <${Icon} name="play" />
        </button>`,
      )}
    </div>`}
    ${empty
      ? html`<button type="button" class="btn cr-start" onClick=${onFind}><${Icon} name="plus" />${t("creators.add")}</button>`
      : smart && !digest && html`<button type="button" class="chip cr-ask" disabled=${busy} onClick=${() => ask()}><${Icon} name="sparkles" />${t(busy ? "creators.for.writing" : "creators.for.ask")}</button>`}
    ${!person && html`<small class="cr-nobody">${t("creators.for.nobody")}</small>`}
    ${digest && html`<footer><${Icon} name="sparkles" />${t("creators.for.made", { time: hourLabel(digest.at * 1000) })}</footer>`}
  </section>`;
}

// ---- what is on, what is new ------------------------------------------------------------------------------

/** A live video or a new one, as a card with its channel's face. */
function ItemCard({ item, live, opening, canWatch, onPlay }) {
  const now = Date.now();
  const when = !live && item.start && (daysAway(item.start * 1000, now) >= -1 ? dayLabel(item.start * 1000, now) : shortDate(item.start * 1000));
  return html`<${MediaCard}
    picture=${item.thumb}
    icon=${item.platform === "twitch" ? "gamepad" : "play"}
    badge=${live ? html`<${LiveMark} label=${item.viewers ? compactNumber(item.viewers) : undefined} />` : when}
    corner=${{ text: siteName(item.platform), tone: item.platform }}
    face=${{ picture: item.avatar, name: item.name, seed: item.source }}
    title=${live ? item.name : item.title}
    subtitle=${live ? item.title : item.name}
    wrap=${!live}
    busy=${opening === item.url}
    disabled=${!!opening && opening !== item.url}
    label=${t(canWatch ? "creators.watch_tv" : "creators.watch", { name: [item.name, item.title].filter(Boolean).join(" · ") })}
    onClick=${() => onPlay(item)}
  />`;
}

/** Cards of `items`, `shown` at first and the rest a tap away. */
function ItemRow({ items, live, shown, label, ...rest }) {
  const [all, setAll] = useState(false);
  if (!items.length) return null;
  const visible = all ? items : items.slice(0, shown);
  return html`<${MediaRow} label=${label}>
      ${visible.map((item) => html`<${ItemCard} key=${item.id} item=${item} live=${live} ...${rest} />`)}
    <//>
    ${items.length > visible.length && html`<button type="button" class="chip small quiet es-more" onClick=${() => setAll(true)}>${t("blocks.show_all", { n: items.length - visible.length })}</button>`}`;
}

// ---- a channel ------------------------------------------------------------------------------------------

/** A channel: its face, name, site and topic; ringed in red while it is live; who follows it in a corner. */
export function CreatorCard({ channel, on = 0, onOpen }) {
  const person = me();
  return html`<button type="button" class=${`cr-card${on ? " live" : ""}`} style=${{ "--face": seedColour(channel.id) }} onClick=${() => onOpen(channel)}
    aria-label=${[channel.name, siteName(channel.platform), on ? t("blocks.live") : null].filter(Boolean).join(" · ")}>
    <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} live=${on > 0} size="l" />
    <span class="cr-card-text">
      <b>${channel.name}</b>
      <small>${[siteName(channel.platform), channel.topic].filter(Boolean).join(" · ")}</small>
    </span>
    <span class="cr-card-foot">
      ${on > 0 ? html`<${LiveMark} label=${on > 1 ? t("creators.on", { n: on }) : t("creators.on.one")} />` : html`<span></span>`}
      <span class="cr-card-who">
        ${person && channel.alerts.includes(person) && html`<span class="cr-bell" title=${t("creators.alert_on")}><${Icon} name="bell" /></span>`}
        <${AvatarStack} ids=${channel.people} house=${channel.house} />
      </span>
    </span>
  </button>`;
}

/** Everything about one channel: what it has on, its latest, and what this person can do with it. */
export function ChannelSheet({ channelId, live, videos, opening, canWatch, onPlay, onClose }) {
  const person = me();
  const channel = channelsSeen().find((item) => item.id === channelId);
  const [topic, setTopic] = useState(channel?.topic || "");
  const [busy, setBusy] = useState(false);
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
  const lives = live.filter((item) => item.source === channel.id);
  const latest = videos.filter((item) => item.source === channel.id);
  const colour = lives.length ? "#e5484d" : seedColour(channel.id);
  const sharePath = `canal/${channel.platform}/${channel.platform === "youtube" ? channel.channel_id : channel.handle}`;
  return html`<${Sheet} className="lit cr-sheet" glow=${[rgbOf(colour)]} label=${channel.name} title=${channel.name}
    subtitle=${[siteName(channel.platform), channel.handle].filter(Boolean).join(" · ")} onClose=${onClose}>
    <div class="cr-sheet-head">
      <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} live=${lives.length > 0} size="xl" />
      <div class="grow">
        ${channel.topic && html`<span class="tag">${channel.topic}</span>`}
        ${channel.note ? html`<p class="cr-note"><${Icon} name="sparkles" />${channel.note}</p>` : channel.about && html`<p>${channel.about}</p>`}
        <a class="cr-site" href=${channel.url} target="_blank" rel="noopener noreferrer">${t("creators.sheet.open", { site: siteName(channel.platform) })}<${Icon} name="external" /></a>
      </div>
    </div>

    <div class="group-title"><span>${t("creators.sheet.live")}</span>${lives.length > 0 && html`<span class="count">${lives.length}</span>`}</div>
    ${lives.length
      ? html`<${ItemRow} items=${lives} live shown=${4} label=${t("creators.sheet.live")} opening=${opening} canWatch=${canWatch} onPlay=${onPlay} />`
      : html`<small class="hint es-note">${t("creators.sheet.offline")}</small>`}
    <div class="group-title"><span>${t("creators.sheet.videos")}</span></div>
    ${latest.length
      ? html`<${ItemRow} items=${latest} shown=${4} label=${t("creators.sheet.videos")} opening=${opening} canWatch=${canWatch} onPlay=${onPlay} />`
      : html`<small class="hint es-note">${t("creators.sheet.no_videos")}</small>`}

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
export function ProposalCard({ item, busy, done, onFollow }) {
  const person = me();
  const following = item.following || done === "me" || (!person && done === "house");
  let where = "";
  try {
    where = `${new URL(item.url).hostname.replace(/^www\./, "")}/${item.handle || ""}`.replace(/\/$/, "");
  } catch {
    where = item.url;
  }
  return html`<article class=${`cr-proposal${item.live ? " live" : ""}`} style=${{ "--face": seedColour(item.id) }}>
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

/**
 * Adding channels, three ways: what is followed already (no AI), a channel or a link checked as it is on
 * YouTube and Twitch (no AI), and the AI's search of the web for channels that fit, each checked on its
 * site before it is offered (one request of the assistant's budget).
 */
export function CreatorFinder({ initialQuery = "", onClose, onOpenChannel }) {
  const [text, setText] = useState(initialQuery.slice(0, 120));
  const [local, setLocal] = useState(null);
  const [found, setFound] = useState(null); // { proposals, how, query }
  const [asking, setAsking] = useState(""); // "check" | "ai"
  const [step, setStep] = useState(0);
  const [error, setError] = useState("");
  const { busy, done, follow } = useFollow();
  const query = text.trim();
  const smart = !!store.creators?.smart;
  const person = me();
  useEffect(() => {
    if (!query) return setLocal(null);
    let alive = true;
    const timer = setTimeout(() => {
      getJson(`api/creators/search?q=${encodeURIComponent(query)}`)
        .then((answer) => alive && setLocal({ ...answer, query }))
        .catch(() => alive && setLocal({ channels: [], items: [], query }));
    }, 180);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [query]);
  useEffect(() => {
    if (asking !== "ai") return;
    setStep(0);
    const timer = setTimeout(() => setStep(1), 12_000);
    return () => clearTimeout(timer);
  }, [asking]);
  const run = (how, asked = query) => {
    if (!asked || asking) return;
    setError("");
    setFound(null);
    setAsking(how);
    post(how === "ai" ? "api/creators/discover" : "api/creators/check", how === "ai" ? { query: asked } : { channel: asked })
      .then((answer) => setFound({ proposals: answer.proposals || [], how, query: asked }))
      .catch((failed) => setError(failure(failed)))
      .finally(() => setAsking(""));
  };
  const edit = (value) => {
    setText(value);
    setFound(null);
    setError("");
  };
  const ideas = [1, 2, 3, 4].map((n) => t(`creators.find.idea.${n}`));
  const hits = local?.query === query ? local.channels : [];
  return html`<${Sheet} className="cr-finder-panel" title=${t("creators.find.title")} label=${t("creators.find.title")} onClose=${onClose}>
    <div class="cr-finder">
      <form class="cr-field" onSubmit=${(event) => { event.preventDefault(); run(smart ? "ai" : "check"); }}>
        <label class="tv-field">
          <${Icon} name="search" />
          <input type="search" value=${text} maxlength="120" placeholder=${t("creators.find.hint")} aria-label=${t("creators.find.hint")} autocomplete="off" enterkeyhint="search" disabled=${!!asking} onInput=${(event) => edit(event.target.value)} />
          ${text && html`<button type="button" class="tv-field-clear" aria-label=${t("creators.find.clear")} disabled=${!!asking} onClick=${() => edit("")}><${Icon} name="x" /></button>`}
        </label>
      </form>
      ${!person && html`<small class="cr-nobody">${t("creators.for.nobody")}</small>`}
      ${!query && html`<div class="cr-ideas">
        <small>${t("creators.find.ideas")}</small>
        <div class="chips">
          ${ideas.map((idea) => html`<button type="button" class="chip small" key=${idea} disabled=${!!asking} onClick=${() => { edit(idea); if (smart) run("ai", idea); }}>
            ${smart && html`<${Icon} name="sparkles" />`}${idea}
          </button>`)}
        </div>
      </div>`}
      ${hits.length > 0 && html`<div class="cr-hits">
        <small>${t("creators.find.yours")}</small>
        ${hits.map((channel) => html`<button type="button" class="cr-hit" key=${channel.id} onClick=${() => onOpenChannel?.(channel.id)}>
          <${ChannelFace} picture=${channel.avatar} name=${channel.name} seed=${channel.id} size="s" />
          <span><b>${channel.name}</b><small>${[siteName(channel.platform), channel.topic].filter(Boolean).join(" · ")}</small></span>
          <${Icon} name="chevron" />
        </button>`)}
      </div>`}
      ${query.length >= 2 && html`<section class="cr-ask-box">
        ${smart
          ? html`<button type="button" class="cr-ai-go" disabled=${!!asking} onClick=${() => run("ai")}>
              <span class="cr-ai-icon"><${Icon} name="sparkles" /></span>
              <span><b>${t("creators.find.ai")}</b><small>${t("creators.find.ai.hint")}</small></span>
              <${Icon} name="chevron" />
            </button>`
          : html`<small class="hint">${t("creators.find.ai.off")}</small>`}
        <button type="button" class="cr-check" disabled=${!!asking} onClick=${() => run("check")}>
          <${Icon} name="search" />
          <span><b>${t("creators.find.check", { q: query })}</b><small>${t("creators.find.check.hint")}</small></span>
        </button>
      </section>`}
      ${asking === "ai" && html`<section class="cr-thinking" role="status">
        <span class="cr-ai-icon"><${Icon} name="sparkles" /></span>
        <b>${t(step ? "creators.find.asking.2" : "creators.find.asking")}</b>
        <i></i><i></i><i></i>
      </section>`}
      ${asking === "check" && html`<small class="hint" role="status">${t("creators.find.checking")}</small>`}
      ${error && html`<small class="es-error" role="alert">${error}</small>`}
      ${found && html`<div class="cr-found">
        <div class="group-title"><span>${t("creators.find.found")}</span>${found.how === "ai" && html`<span class="tag ai"><${Icon} name="sparkles" />${t("creators.find.ai_tag")}</span>`}</div>
        ${found.proposals.length
          ? found.proposals.map((item) => html`<${ProposalCard} key=${item.proposal} item=${item} busy=${busy} done=${done[item.proposal]} onFollow=${follow} />`)
          : html`<small class="hint">${t("creators.find.none")}</small>`}
      </div>`}
    </div>
  <//>`;
}

// ---- a channel somebody sent ----------------------------------------------------------------------------

/** The channel a link names (#/canal/youtube/UC…, #/canal/twitch/login), or null. */
export function sharedFromHash(hash = location.hash) {
  const found = hash.match(/^#\/canal\/(youtube|twitch)\/([\w@.-]{3,40})$/);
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
    const source = platform === "youtube" ? (id.startsWith("@") ? id : `youtube.com/channel/${id}`) : `twitch.tv/${id}`;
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
 * «Canales»: this person's card, what their channels and the house's have live and new, and the channels
 * themselves. `open(url, shield)` plays as Esports does (the TV through its PC, or here); `ask` ({ q }) opens
 * the finder with that text (Esports' search hands it over).
 */
export function CreatorsPane({ open, opening, canWatch, ask = null }) {
  const found = useCreatorsFeed();
  const person = me();
  const [scope, setScope] = useState(() => readPref(SCOPE_PREF) || "all");
  const [finding, setFinding] = useState(ask ? ask.q : null);
  const [sheet, setSheet] = useState(null);
  useEffect(() => {
    if (ask) setFinding(ask.q);
  }, [ask]);
  if (!store.creators) return null;
  const options = scopes(person);
  const chosen = options.some((option) => option.id === scope) ? scope : "all";
  const pick = (id) => {
    writePref(SCOPE_PREF, id);
    setScope(id);
  };
  const channels = channelsSeen().filter((channel) => inScope(channel, chosen, person));
  const ids = new Set(channels.map((channel) => channel.id));
  const live = (found.data?.live || []).filter((item) => ids.has(item.source));
  const videos = (found.data?.videos || []).filter((item) => ids.has(item.source));
  const on = found.data?.on || {};
  const play = (item) => open(item.url, shieldFor(item));
  // Live ones first, then one's own, then the newest followed.
  const ordered = [...channels].sort((a, b) => Number(!!on[b.id]) - Number(!!on[a.id]) || Number(isMine(b, person)) - Number(isMine(a, person)));
  const rest = { opening, canWatch, onPlay: play };
  return html`<div class="cr">
    <${ForYou} live=${live} videos=${videos} channels=${channels} opening=${opening} onPlay=${play} onFind=${() => setFinding("")} />
    <${WhoseChips} options=${options} chosen=${chosen} onPick=${pick} label=${t("creators.scope")} />

    ${(live.length > 0 || (found.loading && !found.data && channels.length > 0)) &&
    html`<div class="group-title"><span>${t("creators.live")}</span>${live.length > 0 && html`<span class="count">${live.length}</span>`}</div>`}
    ${live.length > 0
      ? html`<${ItemRow} key=${chosen} items=${live} live shown=${LIVE_SHOWN} label=${t("creators.live")} ...${rest} />`
      : found.loading && !found.data && channels.length > 0 && html`<small class="hint es-note">${t("creators.loading")}</small>`}
    ${found.data?.failed?.some((id) => ids.has(id)) && html`<small class="hint es-note">${t("creators.partial")}</small>`}

    ${videos.length > 0 &&
    html`<div class="group-title"><span>${t("creators.new")}</span></div>
      <${ItemRow} key=${chosen} items=${videos} shown=${NEW_SHOWN} label=${t("creators.new")} ...${rest} />`}

    <div class="group-title">
      <span>${t("creators.channels")}</span>${channels.length > 0 && html`<span class="count">${channels.length}</span>`}
      <span class="grow"></span>
      <button type="button" class="chip small" onClick=${() => setFinding("")}><${Icon} name="plus" />${t("creators.add")}</button>
    </div>
    <div class="cr-grid">
      ${ordered.map((channel) => html`<${CreatorCard} key=${channel.id} channel=${channel} on=${on[channel.id] || 0} onOpen=${(item) => setSheet(item.id)} />`)}
      <button type="button" class="cr-card cr-add" onClick=${() => setFinding("")}>
        <span class="cr-add-icon"><${Icon} name="plus" /></span>
        <span class="cr-card-text"><b>${t("creators.add")}</b><small>${t("creators.add.hint")}</small></span>
      </button>
    </div>

    ${finding !== null && html`<${CreatorFinder} initialQuery=${finding} onClose=${() => setFinding(null)} onOpenChannel=${(id) => { setFinding(null); setSheet(id); }} />`}
    ${sheet && html`<${ChannelSheet} channelId=${sheet} live=${found.data?.live || []} videos=${found.data?.videos || []} ...${rest} onClose=${() => setSheet(null)} />`}
  </div>`;
}
