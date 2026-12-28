// The TV's «Esports» tab: the games and channels the house follows. Search lives in esports-search.js.
// At the top, the briefing the assistant writes each morning from the web
// (esports_brief.py); then what is being played now, the streams live (esports.py), the agenda of
// the coming days, the tournaments to explore (esports-tournaments.js, and esports-explorer.js day by day:
// their whole broadcasts in Spanish or English, and a jump to each match), the last results, what was already broadcast and the news. A
// tap on anything that is broadcast, now or before, puts it on the TV through its PC (views/pc.js), or
// plays it on this device inside the page (views/player.js) when this device chose «En el móvil» or the
// TV has no PC.
// No spoilers unless the house asks for them: the briefing is written without results, and the
// scores, what happened and the news that give one away stay hidden until somebody taps them
// («Sin spoilers» turns that off for the whole house). A result with a replay has its play button.
// «Qué sigo» chooses the games and, in each, the teams and players whose matches are marked. The games, and the
// order of their tabs, are chosen in one list (esports-games.js), also open from the «Editar» at the end of the tabs.
// Drawn with the blocks of blocks.js.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Agenda, Brief, BriefGhost, LiveMark, MediaCard, MediaRow, Notes, compactNumber, dayLabel, daysAway, durationLabel, hourLabel, localDay, shortDate, useNow } from "../blocks.js";
import { channelOf, isOn, matchLine, matchesNow, versus } from "../esports-model.js";
import { Sheet } from "../sheet.js";
import { agendaStream, streamChoices, youtubeChannel } from "../esports-streams.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { longDate, t } from "../i18n.js";
import { readPref, store, toast, writePref } from "../store.js";
import "../strings-creators.js";
import "../strings-esports.js";
import { ContentResults, CreatorsPane, SearchIdeas, SharedChannel, creatorLives, creatorsLiveCount, creatorsOfGames, takeShared, useCreatorsFeed } from "./creators.js";
import { GamesSheet, followedKeys } from "./esports-games.js";
import { EsportsSearch, gameName } from "./esports-search.js";
import { LeftHalfway, TournamentExplorer } from "./esports-explorer.js";
import { TournamentShelf, atLink } from "./esports-tournaments.js";
import { leftOpen } from "../esports-timeline.js";
import { labelOn } from "../watch-target.js";
import { videoMac } from "../mac-play.js";
import { MacVideo, seekOnMac, watchOnMac } from "./mac-video.js";
import { pcsOf, seekOnPc, watchOnPc } from "./pc.js";
import { PodcastsPane } from "./podcasts.js";
import { hereName, playHere, seekHere, useWatchTarget } from "./player.js";
import { RemindSheet, reminderLine, reminderOf } from "./reminders.js";

const GAME_PREF = "esports.game"; // the game this device last looked at, or "all"
const VIEW_PREF = "esports.view"; // "games", "channels" or "podcasts": the side of the tab this device last looked at
const ALL = "all";
const REFRESH_MS = 90_000;
const PAST_MS = 15 * 60_000;
const STREAMS_SHOWN = 4;
const PAST_SHOWN = 4;
const DAY = 86400;
const LATE = DAY / 2; // seconds past its renewal (a game with nothing on is not renewed every day)


/** A recent day by its name («Ayer»), an older one by its date («10 dic»). */
const pastDay = (date, now) => (daysAway(date, now) >= -1 ? dayLabel(date, now) : shortDate(date));

/**
 * What each game has of `what` ("live": on now; "past": already broadcast), asked again every `ms`
 * while the tab is open.
 */
function useAsked(what, keys, ms, on = true) {
  const [found, setFound] = useState({});
  const wanted = keys.join("|");
  useEffect(() => {
    if (!on) return; // the tab shows the channels: nothing of the games is asked meanwhile
    let alive = true;
    const load = () =>
      keys.forEach((key) =>
        getJson(`api/esports/${what}?game=${key}`)
          .then((answer) => alive && setFound((all) => ({ ...all, [key]: answer })))
          .catch((error) => alive && setFound((all) => ({ ...all, [key]: { items: all[key]?.items || [], error: error.message } }))),
      );
    load();
    const timer = setInterval(load, ms);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [wanted, on]);
  return found;
}

// ---- the briefing ---------------------------------------------------------------------------------

const hasSchedule = (esports, game) => esports.games.some(({ key }) =>
  (game === ALL || key === game) && esports.all_games.find((g) => g.key === key)?.schedule);
const relevant = (keys, game) => keys?.some((key) => game === ALL || key === game);

function RefreshButton({ esports, game }) {
  const running = relevant(esports.running, game);
  if (esports.demo || (!esports.smart && !hasSchedule(esports, game))) return null;
  const ask = () =>
    post("api/esports/refresh", { game: game === ALL ? null : game })
      .then((answer) => {
        store.esports = answer;
        toast(t("esports.refreshing"));
      })
      .catch((error) => toast(/wait/.test(error.message) ? t("esports.just_made") : error.message));
  return html`<button type="button" class="round" aria-label=${t("esports.refresh")} title=${t("esports.refresh")} disabled=${running} onClick=${ask}>
    <${Icon} name="refresh" />
  </button>`;
}

/** «Resumen de las 08:02», or of the day it was made when it is not today's. */
function madeLine(at, now) {
  if (!at) return null;
  const made = at * 1000;
  const when = daysAway(made, now) === 0 ? hourLabel(made) : `${dayLabel(made, now).toLowerCase()}, ${hourLabel(made)}`;
  return t("esports.made", { when });
}

/** What was decided these days: the one part of the briefing that gives results away, shown when asked. */
function Recap({ text, hidden }) {
  const [shown, setShown] = useState(false);
  useEffect(() => setShown(false), [text]);
  if (!text) return null;
  if (hidden && !shown) {
    return html`<button type="button" class="es-reveal" onClick=${() => setShown(true)}><${Icon} name="eye" />${t("esports.recap.show")}</button>`;
  }
  return html`<p class="es-recap"><b>${t("esports.recap")}</b> ${text}</p>`;
}

function TheBrief({ esports, game, games, now, onGame }) {
  const briefs = esports.briefs || {};
  const running = relevant(esports.running, game);
  const actions = html`<${RefreshButton} esports=${esports} game=${game} />`;
  const day = longDate(new Date(now));
  const shown = game === ALL ? games.filter((key) => briefs[key]) : briefs[game] ? [game] : [];
  if (!shown.length) {
    if (running) return html`<${BriefGhost} eyebrow=${t("esports.writing")} />`;
    const reason = relevant(esports.failures, game) ? "failed" : esports.demo ? "find.demo" : esports.smart ? "none.smart" : hasSchedule(esports, game) ? "find.schedule" : "none.plain";
    return html`<${Brief} tone=${esports.smart ? "ai" : "accent"} icon=${esports.smart ? "sparkles" : "gamepad"} eyebrow=${day} title=${t("esports.none.title")} text=${t(`esports.${reason}`, { time: esports.time })} actions=${actions} />`;
  }
  const at = Math.min(...shown.map((key) => briefs[key].at || 0));
  const stale = shown.some((key) => now / 1000 > (briefs[key].next || (briefs[key].at || 0) + DAY) + LATE);
  const meta = html`${esports.demo ? html`<span>${t("esports.demo")}</span>` : html`<span>${madeLine(at, now)}</span>`}
    ${esports.auto && !esports.demo && html`<span>${t("esports.daily", { time: esports.time })}</span>`}
    ${stale && html`<span class="tag warn">${t("esports.stale")}</span>`}
    ${game !== ALL && briefs[game].source && html`<span>${briefs[game].source === "pandascore" ? "PandaScore" : "Web"}${briefs[game].ai ? " · " + t("esports.find.model") : ""}</span>`}
    ${relevant(esports.failures, game) && !running && html`<span class="tag warn">${t("esports.failed")}</span>`}`;
  if (game !== ALL) {
    const brief = briefs[game];
    return html`<${Brief} design=${brief.design} eyebrow=${`${gameName(game)} · ${dayLabel(now, now)}`} title=${brief.headline} text=${brief.summary} meta=${meta} actions=${actions} busy=${running}>
      <${Recap} text=${brief.recap} hidden=${!esports.spoilers} />
    <//>`;
  }
  // Every game at once: one headline each, a tap away from its own page.
  const today = shown.reduce((n, key) => n + (briefs[key].matches || []).filter((match) => daysAway(match.start * 1000, now) === 0 && match.until * 1000 > now).length, 0);
  const title = today === 0 ? t("esports.today.none") : today === 1 ? t("esports.today.one") : t("esports.today.many", { n: today });
  return html`<${Brief} design=${briefs[shown[0]]?.design} eyebrow=${day} title=${title} meta=${meta} actions=${actions} busy=${running}>
    <ul class="es-headlines">
      ${shown.map(
        (key) => html`<li key=${key}>
          <button type="button" onClick=${() => onGame(key)}>
            <span class="tag">${gameName(key)}</span>
            <span>${briefs[key].headline}</span>
            <${Icon} name="chevron" />
          </button>
        </li>`,
      )}
    </ul>
  <//>`;
}

// ---- what is on ---------------------------------------------------------------------------------

/** A side's name with its logo next to the «vs» (the official schedule's), when there is one. */
function Side({ name, logo, first, className }) {
  const picture = logo && html`<img class="es-logo" src=${logo} alt="" loading="lazy" decoding="async" />`;
  return html`<b class=${className || ""}>${first ? [name, picture] : [picture, name]}</b>`;
}

/** A missing link is looked up only on request. Closing this sheet cancels automatic playback. */
function FindBroadcast({ game, match, smart, onFound, onClose }) {
  const [status, setStatus] = useState(smart ? "agenda.searching" : "agenda.missing");
  const title = versus(match);
  const query = encodeURIComponent([gameName(game), match.event, match.stage, title, shortDate(match.start * 1000)].filter(Boolean).join(" "));
  useEffect(() => {
    if (!smart) return;
    let active = true;
    post("api/esports/broadcast", { game, id: match.id })
      .then(({ match: found }) => {
        if (!active) return;
        if (found.channel) onFound(found);
        else setStatus("agenda.missing");
      })
      .catch((error) => {
        if (active) setStatus(error.message === "budget" ? "agenda.budget" : "tn.error.unavailable");
      });
    return () => { active = false; };
  }, [game, match.id, smart]);
  return html`<${Sheet} title=${title} label=${title} onClose=${onClose}>
    <div class="es">
      <small class="hint" role="status">${t("esports." + status)}</small>
      <a class="btn" target="_blank" rel="noopener noreferrer" href=${"https://www.youtube.com/results?search_query=" + query} onClick=${onClose}>${t("esports.agenda.youtube")} <${Icon} name="external" /></a>
      <a class="btn" target="_blank" rel="noopener noreferrer" href=${"https://www.twitch.tv/search?term=" + query} onClick=${onClose}>${t("esports.agenda.twitch")} <${Icon} name="external" /></a>
    </div>
  <//>`;
}

/** The match being played now, big: its two sides, where it stands and the way to watch it. */
function NowCard({ game, match, streams, showGame, opening, canWatch, onOpen, onFind }) {
  const choices = streamChoices(match.streams?.length ? match.streams : match.channel ? [{ url: match.channel }] : [], streams);
  const [picked, setPicked] = useState(null);
  const selected = choices.find((s) => s.url === picked) || choices[0];
  const sides = match.a && match.b;
  return html`<article class=${`es-now${match.followed ? " followed" : ""}`}>
    <header>
      <${LiveMark} />
      <small>${matchLine(match, showGame ? gameName(game) : null)}</small>
      ${match.followed && html`<${Icon} name="star" />`}
    </header>
    ${sides ? html`<div class="es-versus"><${Side} name=${match.a} logo=${match.a_logo} first /><i>vs</i><${Side} name=${match.b} logo=${match.b_logo} /></div>` : html`<div class="es-versus"><b>${match.title}</b></div>`}
    ${choices.length > 1 && html`<${Pills} wrap className="es-channels" label=${t("esports.channel")} value=${selected.url} onChange=${setPicked}
      options=${choices.map((s) => ({
        value: s.url,
        icon: s.live ? "antenna" : null,
        label: [s.language?.toUpperCase(), s.platform === "youtube" ? "YouTube" : "Twitch", s.name !== "YouTube" && s.name].filter(Boolean).join(" · "),
        hint: [store.esports?.spoilers ? s.variant : s.variantNumber, s.official && t("esports.tn.official")].filter(Boolean).join(" · ") || null,
      }))} />`}
    ${!selected && html`<button type="button" class="btn" disabled=${!!opening} onClick=${onFind}>
      <${Icon} name="search" />${t("esports.agenda.find")}
    </button>`}
    ${selected && html`<button type="button" class=${`btn es-watch${opening === selected.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => onOpen(selected.url)}>
      <${Icon} name="play" /><span>${t(labelOn("esports.watch", canWatch))} · ${selected.name}</span>
    </button>`}
  </article>`;
}

function Streams({ items, onAir, opening, canWatch, onOpen }) {
  const [all, setAll] = useState(false);
  const [platform, setPlatform] = useState("all");
  const [onlyLive, setOnlyLive] = useState(false);
  const filtered = items.filter((s) => (platform === "all" || s.platform === platform) && (!onlyLive || s.live));
  const shown = all ? filtered : filtered.slice(0, STREAMS_SHOWN);
  const broadcasts = new Set(onAir.flatMap(({ match }) =>
    [match.channel, ...(match.streams || []).map((s) => s.url)].filter(Boolean).map(channelOf)));
  return html`<div class="chips tn-filter" role="group" aria-label=${t("esports.live")}>
    ${["all", "twitch", "youtube"].map((key) => html`<button type="button" class="chip small" key=${key}
      aria-pressed=${String(platform === key)} onClick=${() => { setPlatform(key); setAll(false); }}>
      ${key === "all" ? t("esports.tn.filter.all") : key === "youtube" ? "YouTube" : "Twitch"}
    </button>`)}
    <button class="chip small" type="button" aria-pressed=${String(onlyLive)} onClick=${() => setOnlyLive(!onlyLive)}>${t("esports.onlyLive")}</button>
  </div>
  ${!shown.length && html`<small class="hint es-note">${t("esports.find.empty")}</small>`}
  <${MediaRow} label=${t("esports.live")}>
      ${shown.map(
        (item) => html`<${MediaCard}
          key=${item.id}
          picture=${item.thumb}
          icon=${item.platform === "youtube" ? "play" : "gamepad"}
          badge=${item.live ? html`<${LiveMark} label=${item.viewers ? compactNumber(item.viewers) : undefined} />` : t("esports.channel")}
          corner=${{ text: item.platform === "youtube" ? "YouTube" : "Twitch", tone: item.platform }}
          face=${item.source ? { picture: item.avatar, name: item.name, seed: item.source } : null}
          title=${item.name}
          subtitle=${item.title}
          featured=${broadcasts.has(channelOf(item.url)) || broadcasts.has(item.channel?.toLowerCase())}
          busy=${opening === item.url}
          disabled=${!!opening && opening !== item.url}
          label=${t(labelOn("esports.watch_this", canWatch), { name: item.name })}
          onClick=${() => onOpen(item.url)}
        />`,
      )}
    <//>
    ${filtered.length > shown.length && html`<button type="button" class="chip small quiet es-more" onClick=${() => setAll(true)}>${t("blocks.show_all", { n: filtered.length - shown.length })}</button>`}`;
}

// ---- the results ----------------------------------------------------------------------------------

/**
 * What was played. Without spoilers a result is its two sides and a covered score: a tap uncovers
 * that one. With its broadcast known, the play button puts the replay on.
 */
function Results({ rows, showGame, now, hidden, opening, canWatch, onOpen }) {
  const [seen, setSeen] = useState(() => new Set());
  useEffect(() => setSeen(new Set()), [hidden]);
  return html`<ul class="es-results">
    ${rows.map(({ game, result }) => {
      const key = `${game}${result.date}${result.a}${result.b}`;
      const covered = hidden && !seen.has(key);
      const side = (mine) => (covered || !result.winner || result.winner === "draw" ? "" : result.winner === mine ? "won" : "lost");
      return html`<li class=${`${result.followed ? "followed" : ""}${result.vod ? " replay" : ""}`} key=${key}>
        <span class="es-score">
          <${Side} className=${side("a")} name=${result.a} logo=${result.a_logo} first />
          ${covered
            ? html`<button type="button" class="es-covered" aria-label=${t("esports.score.show", { a: result.a, b: result.b })} title=${t("esports.score.show", { a: result.a, b: result.b })} onClick=${() => setSeen(new Set(seen).add(key))}><${Icon} name="eyeoff" /></button>`
            : html`<span>${result.score || "–"}</span>`}
          <${Side} className=${side("b")} name=${result.b} logo=${result.b_logo} />
        </span>
        <small>${[showGame ? gameName(game) : null, result.event, result.stage, pastDay(localDay(result.date), now)].filter(Boolean).join(" · ")}</small>
        ${result.vod &&
        html`<button type="button" class=${`round es-replay${opening === result.vod ? " busy" : ""}`} aria-label=${t(labelOn("esports.replay", canWatch))} title=${t(labelOn("esports.replay", canWatch))} disabled=${!!opening} onClick=${() => onOpen(result.vod)}>
          <${Icon} name="play" />
        </button>`}
      </li>`;
    })}
  </ul>`;
}

/** A title or a thumbnail can give the result away even when the duration is covered. */
function Past({ items, now, hidden, opening, canWatch, onOpen }) {
  const [all, setAll] = useState(false);
  const [details, setDetails] = useState(false);
  const covered = hidden && !details;
  if (!items.length) return null;
  const shown = all ? items : items.slice(0, PAST_SHOWN);
  return html`${hidden && html`<button type="button" class="es-reveal" aria-expanded=${String(details)} onClick=${() => setDetails(!details)}><${Icon} name=${details ? "eyeoff" : "eye"} />${t(details ? "esports.past.hide" : "esports.past.reveal")}</button>`}
    <${MediaRow} label=${t("esports.past")}>
      ${shown.map(
        (item) => html`<${MediaCard}
          key=${item.id}
          picture=${covered ? null : item.thumb}
          icon="rewind"
          badge=${pastDay(item.start * 1000, now)}
          corner=${{ text: item.platform === "youtube" ? "YouTube" : "Twitch", tone: item.platform }}
          title=${covered ? item.name : item.title}
          subtitle=${covered ? hourLabel(item.start * 1000) : [item.name, hidden ? null : durationLabel(item.seconds)].filter(Boolean).join(" · ")}
          wrap
          busy=${opening === item.url}
          disabled=${!!opening && opening !== item.url}
          label=${t(labelOn("esports.watch_this", canWatch), { name: covered ? [item.name, pastDay(item.start * 1000, now), hourLabel(item.start * 1000)].join(" · ") : item.title })}
          onClick=${() => onOpen(item.url)}
        />`,
      )}
    <//>
    ${items.length > shown.length && html`<button type="button" class="chip small quiet es-more" onClick=${() => setAll(true)}>${t("blocks.show_all", { n: items.length - shown.length })}</button>`}`;
}

/** The news; the ones that give a result away wait behind a line until somebody asks. */
function News({ items, hidden }) {
  const [shown, setShown] = useState(false);
  const kept = items.filter((item) => !item.spoiler);
  const covered = hidden && !shown ? items.length - kept.length : 0;
  return html`<${Notes} items=${covered ? kept : items} />
    ${covered > 0 &&
    html`<button type="button" class="es-reveal" onClick=${() => setShown(true)}>
      <${Icon} name="eye" />${covered === 1 ? t("esports.news.hidden.one") : t("esports.news.hidden", { n: covered })}
    </button>`}`;
}

// ---- what the house follows ---------------------------------------------------------------------

function Following({ esports, game, games, onGames, onSearch }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const keys = game === ALL ? games : [game];
  const [at, setAt] = useState(keys[0]);
  const key = keys.includes(at) ? at : keys[0];
  const save = (body) => {
    setBusy(true);
    return post("api/esports/prefs", body, "PUT")
      .then((answer) => {
        store.esports = answer;
        return answer;
      })
      .catch(() => { toast(t("esports.find.unavailable")); })
      .finally(() => setBusy(false));
  };
  const names = esports.follows?.[key] || [];
  const add = (event) => {
    event.preventDefault();
    const name = text.trim();
    if (!name || busy) return;
    if (names.length >= esports.limits.follows) return toast(t("esports.find.limit"));
    save({ follows: { [key]: [...names, name] } }).then((answer) => {
      if (!answer) return;
      if (answer.follows[key].length === names.length) toast(t("esports.find.duplicate"));
      else setText("");
    });
  };
  return html`<details class="es-follow">
    <summary><${Icon} name="star" />${t("esports.follow")}</summary>
    <div class="group-title"><span>${t("esports.follow.games")}</span></div>
    <button type="button" class="cr-check es-add" onClick=${onGames}>
      <${Icon} name="gamepad" /><span><b>${t("esports.games.edit")}</b><small>${games.map(gameName).join(" · ")}</small></span><${Icon} name="chevron" />
    </button>
    <button type="button" class="chip es-follow-find" onClick=${onSearch}><${Icon} name="search" />${t("esports.find.title")}</button>
    <div class="group-title"><span>${t("esports.follow.who")}</span></div>
    ${keys.length > 1 &&
    html`<div class="chips es-follow-game" role="group">
      ${keys.map((item) => html`<button type="button" class="chip small" aria-pressed=${String(item === key)} onClick=${() => setAt(item)}>${gameName(item)}</button>`)}
    </div>`}
    <div class="chips es-follow-names">
      ${names.map(
        (name) => html`<span class="chip es-name" key=${name}>
          <${Icon} name="star" />${name}
          <button type="button" aria-label=${t("esports.follow.drop", { name })} title=${t("esports.follow.drop", { name })} disabled=${busy} onClick=${() => save({ follows: { [key]: names.filter((known) => known !== name) } })}><${Icon} name="x" /></button>
        </span>`,
      )}
      ${names.length === 0 && html`<small class="hint">${t("esports.follow.none")}</small>`}
    </div>
    <form class="es-link" onSubmit=${add}>
      <label class="tv-field">
        <${Icon} name="plus" />
        <input type="text" value=${text} disabled=${busy} maxlength="40" placeholder=${t("esports.follow.add", { game: gameName(key) })} aria-label=${t("esports.follow.add", { game: gameName(key) })} autocomplete="off" onInput=${(event) => setText(event.target.value)} />
      </label>
      <button type="submit" class="btn small" disabled=${!text.trim() || busy}>${t("esports.follow.save")}</button>
    </form>
    <small class="hint">${t(esports.auto ? "esports.follow.hint" : "esports.follow.hint_off", { time: esports.time })}</small>
  </details>`;
}

// ---- the tab ------------------------------------------------------------------------------------

/**
 * «En la tele · En el Mac · En el móvil»: where this device plays what Esports opens. The TV when it has a PC, and
 * the Mac when one is paired (`mac`: not for the apps of the library, which it does not open); choosing a Mac
 * that is not there says what is missing.
 */
export function WhereToWatch({ where, onChange, tv = true, mac = false }) {
  const its = mac && !store.guest ? videoMac(store.pc) : { why: "none" };
  const toMac = () => {
    if (!its.why) return onChange("mac");
    return toast(t(its.why === "offline" ? "mac.video.asleep" : "mac.video.no_chrome", { name: its.mac.name }));
  };
  return html`<div class=${`es-where${its.mac && tv ? " three" : ""}`}>
    <span>${t("player.where")}</span>
    <span class="seg" role="group" aria-label=${t("player.where")}>
      ${tv && html`<button type="button" aria-pressed=${String(where === "tv")} onClick=${() => onChange("tv")}><${Icon} name="tv" />${t("player.where.tv")}</button>`}
      ${its.mac && html`<button type="button" class=${its.why ? "away" : ""} aria-pressed=${String(where === "mac")} aria-disabled=${String(!!its.why)} title=${its.mac.name} onClick=${toMac}><${Icon} name="laptop" />${t("player.where.mac")}</button>`}
      <button type="button" aria-pressed=${String(where === "here")} onClick=${() => onChange("here")}><${Icon} name="phone" />${hereName()}</button>
    </span>
  </div>`;
}

// A season opened from chat or MCP plays through the same targets, shields and seek commands as the TV tab.
function useEsportsPlayer(pc, where, onOpened) {
  const [opening, setOpening] = useState(null);
  const [channel, setChannel] = useState(null);
  const mac = where === "mac" ? videoMac(store.pc).mac : null;
  const canWatch = mac ? "mac" : pc && where !== "here" ? "tv" : false; // another screen; else here
  // What Esports opens goes on the TV without spoilers (the video alone); a pasted link, as it is.
  const play = (url, shield) => {
    if (!canWatch) {
      playHere(url, { shield });
      return;
    }
    setOpening(url);
    if (mac) {
      watchOnMac(mac, url, { shield }).catch((error) => toast(error.message)).finally(() => setOpening(null));
      return;
    }
    watchOnPc(pc, url, { shield })
      .then((answer) => { if (!shield || answer.opened?.fullscreen !== false) onOpened?.(); })
      .catch((error) => toast(error.message))
      .finally(() => setOpening(null));
  };
  const open = async (url, shield = true) => {
    if (opening) return;
    const handle = youtubeChannel(url);
    if (!handle) return play(url, shield);
    setOpening(url);
    let videos;
    try {
      videos = (await post("api/esports/channel-videos", { handle })).items;
    } catch {
      videos = null;
    }
    setOpening(null);
    if (videos?.length === 1) return play(videos[0].url, shield);
    setChannel({ handle, videos, shield, url });
  };
  // A moment inside a whole broadcast: the match it begins with. On the PC the video moves there when it is
  // the one on (no reload), else it is opened there; here, the same in the page's player.
  const seek = (url, at, shield = true) => {
    if (opening) return;
    if (!canWatch) {
      seekHere(url, at, { shield: true, link: atLink(url, at) });
      return;
    }
    setOpening(url);
    if (mac) {
      seekOnMac(mac, url, at, shield).catch((error) => toast(error.message)).finally(() => setOpening(null));
      return;
    }
    seekOnPc(pc, url, at)
      .then((answer) => answer?.opened !== null && onOpened?.())
      .catch((error) => toast(error.message))
      .finally(() => setOpening(null));
  };
  return { mac, canWatch, opening, play, open, seek, channel, setChannel };
}

function channelSheet(channel, setChannel, play, hidden, past = {}) {
  const replays = channel && Object.values(past).flatMap((feed) => feed.items || []).filter((row) =>
    row.platform === "youtube" && row.channel?.toLowerCase() === channel.handle.toLowerCase() && !youtubeChannel(row.url));
  return channel && html`<${Sheet} title=${channel.handle} label=${channel.handle} onClose=${() => setChannel(null)}>
    <div class="es">
      <small class="hint">${t(!channel.videos ? "esports.find.partial" : channel.videos.length ? "esports.live" : "esports.channel.offline")}</small>
      ${(channel.videos?.length ? channel.videos : replays).map((row, i) => html`<button class="btn" type="button" key=${row.id}
        onClick=${() => { setChannel(null); play(row.url, channel.shield); }}>
        <${Icon} name="play" />${!hidden && row.title ? row.title : row.start ? [t("esports.replay"), shortDate(row.start * 1000), hourLabel(row.start * 1000)].join(" · ") : row.name + " #" + (i + 1)}
      </button>`)}
      <a class="chip" href=${channel.url} target="_blank" rel="noopener noreferrer">YouTube · ${channel.handle} <${Icon} name="external" /></a>
    </div>
  <//>`;
}

export function LinkedTournament({ selected, onClose }) {
  const [choice, setChoice] = useState(selected);
  const [where, chooseWhere] = useWatchTarget();
  const pc = pcsOf().find(one => one.tv && one.online) || pcsOf().find(one => one.tv);
  const { mac, canWatch, opening, play, open, seek, channel, setChannel } = useEsportsPlayer(pc, where);
  const target = (pc || (!store.guest && videoMac(store.pc).mac)) && html`<${WhereToWatch}
    where=${canWatch || "here"} onChange=${chooseWhere} tv=${!!pc} mac />`;
  return html`<${TournamentExplorer} key=${choice.item.id} item=${choice.item} day=${choice.day} focus=${choice.match} target=${target}
    streams=${[]} gameName=${gameName} pc=${mac ? { state: { page: mac.state?.video } } : canWatch ? pc : null}
    opening=${opening} onOpen=${open} onSeek=${seek} onExplore=${(item,day)=>setChoice({item,day})} onClose=${onClose} />
    ${channelSheet(channel, setChannel, play, !store.esports?.spoilers)}`;
}

/**
 * Everything about the day's esports. `pc` is the PC on this TV (or null: links play here);
 * `onOpened` is told when something was put on the TV, so the remote can come up.
 */
/**
 * The tab: «Esports» (the games the house follows) or «Canales» (the YouTube and Twitch channels each person
 * follows, views/creators.js), side by side when there are channels to follow. A link to a channel that was
 * sent (#/canal/…, main.js) opens that channel's offer over it.
 */
export function EsportsPane({ pc, onOpened, where, chooseWhere, initialQuery = "" }) {
  const esports = store.esports;
  const games = followedKeys(esports); // in the order of the tabs, with a change being saved already in
  const [view, setView] = useState(() => {
    const kept = readPref(VIEW_PREF);
    return kept === "podcasts" || (kept === "channels" && store.creators) ? kept : "games";
  });
  const [askChannels, setAskChannels] = useState(null); // { q }: a search handed over to the channels
  const [shared, setShared] = useState(takeShared);
  useEffect(() => {
    const onShared = () => {
      const asked = takeShared();
      if (!asked) return;
      setShared(asked);
      setView("channels");
    };
    addEventListener("atalaya:channel", onShared);
    return () => removeEventListener("atalaya:channel", onShared);
  }, []);
  const channels = view === "channels" && !!store.creators;
  useCreatorsFeed(channels || creatorsOfGames(games));
  const [search, setSearch] = useState(initialQuery || null);
  const [picking, setPicking] = useState(false); // the list of games (esports-games.js) is open
  const [chosen, setChosen] = useState(() => readPref(GAME_PREF) || ALL);
  const { mac, canWatch, opening, play, open, seek, channel, setChannel } = useEsportsPlayer(pc, where, onOpened);
  const [link, setLink] = useState("");
  // The championship open: left without closing it, this device opens it again for a while.
  const [exploring, setExploring] = useState(() => leftOpen(readPref));
  const [exploringDay, setExploringDay] = useState(null);
  const explore = (item, day = null) => { setExploringDay(day); setExploring(item); };
  const [looking, setLooking] = useState(null);
  const [reminding, setReminding] = useState(null); // the match a hold asked to be reminded of (reminders.js)
  const now = useNow();
  const live = useAsked("live", games, REFRESH_MS, !channels);
  const past = useAsked("past", games, PAST_MS, !channels);
  if (!esports) return null;
  const game = games.includes(chosen) ? chosen : ALL;
  const keys = game === ALL ? games : [game];
  const several = keys.length > 1;
  const briefs = esports.briefs || {};
  const choose = (key) => {
    writePref(GAME_PREF, key);
    setChosen(key);
  };
  const submit = (event) => {
    event.preventDefault();
    if (!link.trim()) return;
    open(link.trim(), false);
    setLink("");
  };

  const onAir = matchesNow(now, game === ALL ? null : game);
  const each = (pick) => keys.flatMap((key) => pick(briefs[key] || {}).map((row) => ({ game: key, row })));
  const matches = each((brief) => brief.matches || []);
  // The favourites and the most watched of each game, in turn, so no game hides the others.
  const lists = keys.map((key) => live[key]?.items || []);
  const streams = [];
  for (let i = 0; i < Math.max(0, ...lists.map((list) => list.length)); i++) for (const list of lists) if (list[i]) streams.push(list[i]);
  // A channel somebody follows for one of these games: its live videos with the game's, first (it is theirs),
  // and one the game already shows wears its face.
  const theirs = new Map(creatorLives(keys).map((item) => [item.url, item]));
  streams.forEach((item, i) => {
    const same = theirs.get(item.url);
    if (!same) return;
    streams[i] = { ...item, source: same.source, avatar: same.avatar };
    theirs.delete(item.url);
  });
  streams.unshift(...theirs.values());
  // Channels without a live video are still available through the same platform filter.
  const handles = new Set(streams.map((s) => s.channel?.toLowerCase()));
  for (const g of esports.all_games) {
    if (!keys.includes(g.key) || !live[g.key]) continue;
    for (const handle of g.youtube) {
      if (handles.has(handle.toLowerCase())) continue;
      handles.add(handle.toLowerCase());
      streams.push({ id: "yt-channel:" + handle, platform: "youtube", channel: handle, name: handle, url: "https://www.youtube.com/" + handle });
    }
  }
  streams.sort((a, b) => Number(!!b.live) - Number(!!a.live));
  const loadingLive = keys.some((key) => !live[key]);
  const results = each((brief) => brief.results || [])
    .sort((a, b) => (a.row.date < b.row.date ? 1 : a.row.date > b.row.date ? -1 : 0))
    .slice(0, several ? 6 : 8);
  const news = each((brief) => brief.news || []).map(({ row }) => row);
  // What was already broadcast, the newest first; a game alone shows more of its own.
  const before = keys
    .flatMap((key) => past[key]?.items || [])
    .sort((a, b) => b.start - a.start)
    .slice(0, several ? 8 : 12);
  const hidden = !esports.spoilers;
  const setSpoilers = (shown) =>
    post("api/esports/prefs", { spoilers: shown }, "PUT")
      .then((answer) => {
        store.esports = answer;
      })
      .catch((error) => toast(error.message));
  const remindable = (match, key) => ({
    key: match.id,
    title: versus(match),
    line: matchLine(match, several ? gameName(key) : null),
    start: match.start * 1000,
    end: match.until * 1000,
    url: match.channel || null,
    kind: "match",
  });
  const streamFor = (key, match) => agendaStream(match, live[key]?.items || [], isOn(match, Date.now()));
  const watchMatch = (key, match) => {
    const stream = streamFor(key, match);
    if (!stream) return setLooking({ game: key, match });
    if (stream.listing) {
      // A lookup can outlast the browser's permission to open a new tab.
      if (!canWatch && !navigator.userActivation?.isActive) return location.assign(stream.url);
      return play(stream.url, false);
    }
    open(stream.url);
  };
  const agenda = matches.map(({ game: key, row: match }) => {
    const stream = streamFor(key, match);
    const platform = stream?.platform === "twitch" ? "Twitch" : "YouTube";
    const source = stream && stream.name !== platform ? stream.name : "";
    const label = stream ? [platform, source, stream.language?.toUpperCase()].filter(Boolean).join(" · ") : t("esports.agenda.find");
    return {
      bell: reminderOf(match.id) ? reminderLine(reminderOf(match.id)) : null,
      onHold: match.until * 1000 > now ? () => setReminding(remindable(match, key)) : null,
      key: match.id,
      start: match.start * 1000,
      end: match.until * 1000,
      title: versus(match),
      subtitle: matchLine(match, several ? gameName(key) : null),
      tags: [{ text: label, tone: stream ? "" : "accent" }],
      starred: match.followed,
      big: match.big,
      action: {
        icon: stream ? "play" : "search",
        label: stream ? t(labelOn("esports.watch_this", canWatch), { name: versus(match) }) : label,
        onClick: () => watchMatch(key, match),
        disabled: !!opening,
        busy: !!opening && opening === stream?.url,
      },
    };
  });
  const noTwitch = esports.all_games.some((g) => keys.includes(g.key) && g.twitch.length && live[g.key]?.twitch === false);

  const pickView = (value) => {
    writePref(VIEW_PREF, value);
    setView(value);
  };
  const toChannels = (q) => {
    setSearch(null);
    pickView("channels");
    setAskChannels({ q });
  };
  const closeShared = () => setShared(null);
  const onNow = creatorsLiveCount();
  const podcasts = view === "podcasts";
  const switcher = html`
    ${(pc || (!store.guest && videoMac(store.pc).mac)) && html`<${WhereToWatch} where=${canWatch || "here"} onChange=${chooseWhere} tv=${!!pc} mac />`}
    <${MacVideo} />
    <div class=${`seg es-view${store.creators ? " three" : ""}`} role="group" aria-label=${t("esports.view")}>
      <button type="button" aria-pressed=${String(!channels && !podcasts)} onClick=${() => pickView("games")}><${Icon} name="trophy" />${t("esports.view.games")}</button>
      ${store.creators && html`<button type="button" aria-pressed=${String(channels)} onClick=${() => pickView("channels")}>
        <${Icon} name="user" />${t("esports.view.channels")}${onNow > 0 && html`<i class="es-dot" role="status" aria-label=${t("creators.on", { n: onNow })}></i>`}
      </button>`}
      <button type="button" aria-pressed=${String(podcasts)} onClick=${() => pickView("podcasts")}><${Icon} name="headphones" />${t("esports.view.podcasts")}</button>
    </div>`;
  const sharedSheet = shared && store.creators && html`<${SharedChannel} platform=${shared.platform} id=${shared.id} onClose=${closeShared} />`;
  const options = channelSheet(channel, setChannel, play, hidden, past);
  if (podcasts) {
    return html`<div class="es">
      ${switcher}
      <${PodcastsPane} active />
      ${sharedSheet}
      ${options}
    </div>`;
  }
  if (channels) {
    return html`<div class="es">
      ${switcher}
      <${CreatorsPane} open=${open} seek=${seek} opening=${opening} canWatch=${canWatch} ask=${askChannels} />
      ${canWatch === "tv" && !pc.online && html`<small class="hint es-note">${t(pc.wakes ? "esports.pc_off_wakes" : "esports.pc_off")}</small>`}
      ${sharedSheet}
      ${options}
    </div>`;
  }

  return html`<div class="es">
    ${switcher}
    <button type="button" class="tv-field es-find" onClick=${() => setSearch("")}><${Icon} name="search" />${t("esports.find.title")}<${Icon} name="plus" /></button>
    ${picking && html`<${GamesSheet} esports=${esports} live=${live} now=${now} onClose=${() => setPicking(false)} onOpen=${choose}
      onDiscover=${(q) => { setPicking(false); setSearch(q); }} />`}
    ${search !== null && html`<${EsportsSearch} ContentResults=${ContentResults} SearchIdeas=${SearchIdeas} canWatch=${canWatch} initialQuery=${search} esports=${esports} onClose=${() => setSearch(null)} onChannels=${store.creators ? toChannels : null}
      onMatch=${(key, match) => { setSearch(null); watchMatch(key, match); }}
      onSelect=${(key) => { choose(key); setSearch(null); }} onOpen=${(url) => { open(url); setSearch(null); }} />`}
    ${sharedSheet}
    ${options}
    <${TheBrief} esports=${esports} game=${game} games=${games} now=${now} onGame=${choose} />
    <div class="chips es-games" role="group" aria-label=${t("esports.games")}>
      ${games.length > 1 && html`<button type="button" class="chip" aria-pressed=${String(game === ALL)} onClick=${() => choose(ALL)}>${t("esports.all")}</button>`}
      ${games.map(
        (key) => html`<button type="button" class="chip" key=${key} aria-pressed=${String(game === key)} onClick=${() => choose(key)}>
          ${gameName(key)}${matchesNow(now, key).length > 0 && html`<i class="es-dot" role="status" aria-label=${t("blocks.live")}></i>`}
        </button>`,
      )}
      <button type="button" class="chip quiet es-edit" aria-label=${t("esports.games.edit")} title=${t("esports.games.edit")} onClick=${() => setPicking(true)}>
        <${Icon} name="pen" />${t("esports.games.edit_short")}
      </button>
    </div>

    ${onAir.slice(0, 2).map(
      ({ game: key, match }) => html`<${NowCard} key=${match.id} game=${key} match=${match} streams=${live[key]?.items || []} showGame=${several} opening=${opening} canWatch=${canWatch} onOpen=${open} onFind=${() => watchMatch(key, match)} />`,
    )}

    ${(streams.length > 0 || loadingLive) &&
    html`<div class="group-title"><span>${t("esports.live")}</span>${streams.some((item) => item.live) && html`<span class="count">${streams.filter((item) => item.live).length}</span>`}</div>`}
    ${streams.length > 0
      ? html`<${Streams} key=${game} items=${streams} onAir=${onAir} opening=${opening} canWatch=${canWatch} onOpen=${open} />`
      : loadingLive
        ? html`<small class="hint es-note">${t("esports.loading")}</small>`
        : null}
    ${keys.some((key) => [live[key], past[key]].some((feed) => feed?.error || feed?.errors?.length)) && html`<small class="hint es-note">${t("esports.find.partial")}</small>`}
    ${!loadingLive && !streams.some((item) => item.live) && html`<small class="hint es-note">${t("esports.find.offline")}</small>`}
    ${noTwitch && html`<small class="hint es-note">${t("esports.no_twitch")}</small>`}

    ${matches.length > 0 &&
    html`<div class="group-title"><span>${t("esports.agenda")}</span></div>
      <${Agenda} key=${game} items=${agenda} now=${now} limit=${several ? 6 : 5} empty=${html`<small class="hint es-note">${t("esports.agenda.none")}</small>`} />
      ${agenda.some((item) => item.onHold) && html`<small class="hint es-note"><${Icon} name="bell" /> ${t("remind.hint")}</small>`}`}
    ${looking && html`<${FindBroadcast} ...${looking} smart=${esports.smart} onClose=${() => setLooking(null)}
      onFound=${(found) => { setLooking(null); watchMatch(looking.game, found); }} />`}
    ${reminding && html`<${RemindSheet} event=${reminding} onClose=${() => setReminding(null)} />`}

    <div class="group-title"><span>${t("esports.events")}</span></div>
    <${LeftHalfway} game=${game === ALL ? null : game} gameName=${gameName} opening=${opening} onSeek=${seek} onOpen=${open} onExplore=${explore} />
    <${TournamentShelf} key=${game} keys=${keys} gameName=${gameName} now=${now} onExplore=${explore} feeds=${live} opening=${opening} onOpen=${open} />
    ${exploring &&
    html`<${TournamentExplorer} key=${exploring.id} item=${exploring} day=${exploringDay} streams=${live[exploring.game]?.items || []} gameName=${gameName} pc=${mac ? { state: { page: mac.state?.video } } : canWatch ? pc : null} opening=${opening} onOpen=${open} onSeek=${seek} onExplore=${explore} onClose=${() => setExploring(null)} />`}

    ${results.length > 0 &&
    html`<div class="group-title">
        <span>${t("esports.results")}</span><span class="grow"></span>
        <button type="button" class="chip small es-spoilers" aria-pressed=${String(hidden)} title=${t(hidden ? "esports.spoilers.off.hint" : "esports.spoilers.on.hint")} onClick=${() => setSpoilers(hidden)}>
          <${Icon} name=${hidden ? "eyeoff" : "eye"} />${t("esports.spoilers.off")}
        </button>
      </div>
      <${Results} key=${game} rows=${results.map(({ game: key, row }) => ({ game: key, result: row }))} showGame=${several} now=${now} hidden=${hidden} opening=${opening} canWatch=${canWatch} onOpen=${open} />`}

    ${before.length > 0 &&
    html`<div class="group-title"><span>${t("esports.past")}</span></div>
      <${Past} key=${game + hidden} items=${before} now=${now} hidden=${hidden} opening=${opening} canWatch=${canWatch} onOpen=${open} />
      <small class="hint es-note">${t("esports.past.hint")}</small>`}

    ${news.length > 0 && html`<div class="group-title"><span>${t("esports.news")}</span></div><${News} key=${game} items=${news} hidden=${hidden} />`}

    <div class="group-title"><span>${t(labelOn("esports.link.title", canWatch))}</span></div>
    <form class="es-link" onSubmit=${submit}>
      <label class="tv-field">
        <${Icon} name="globe" />
        <input type="url" inputmode="url" value=${link} placeholder=${t("esports.link")} aria-label=${t("esports.link")} autocomplete="off" onInput=${(event) => setLink(event.target.value)} />
      </label>
      <button type="submit" class="btn small" disabled=${!link.trim() || !!opening}><${Icon} name="play" />${t("esports.open")}</button>
    </form>
    ${canWatch === "tv" && !pc.online && html`<small class="hint es-note">${t(pc.wakes ? "esports.pc_off_wakes" : "esports.pc_off")}</small>`}
    <${Following} esports=${esports} game=${game} games=${games} onGames=${() => setPicking(true)} onSearch=${() => setSearch("")} />
  </div>`;
}
