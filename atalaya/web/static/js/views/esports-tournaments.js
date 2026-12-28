// Tournaments to explore, in the TV's «Esports» tab (views/esports.js; the server's esports_tournaments.py).
//
// The shelf: a poster per tournament, the ones on now first, then those coming, then those already played.
// Its search filters while it is typed; sent, it looks for championships of any year: the official editions of
// the games with a calendar (PandaScore) answer at once, and the AI looks on the web for the rest. What is
// looked for stays on the list. What was left half watched goes over it (LeftHalfway).
//
// One opened is a sheet of its own (views/esports-explorer.js). Here are the pieces it shares with the remotes
// of the TV, the Mac and the page's player (views/session-jumps.js): a session's chapters to jump along, the two
// sides of a match and where each one can be seen.
//
// Without spoilers (the house's «Sin spoilers») only the chapters that give nothing away, and the sides of a
// match that an earlier result decided covered until somebody taps them. Scores only with spoilers on.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { DaysBar, LiveMark, dayLabel, daysAway, localDay, shortDate } from "../blocks.js";
import { ORDERS, inOrder, streamChoices, tournamentMatches } from "../esports-streams.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { t } from "../i18n.js";
import { readPref, store, toast, writePref } from "../store.js";
import { Howto } from "./howto.js";
import { askForView } from "./made.js";
import "../strings-esports.js";

const CASTERS_PREF = "esports.casters"; // the casters' language this device prefers: "es", "en" or "all"
const ORDER_PREF = "esports.order"; // how this device sorts the championships
const SHELF_MS = 10 * 60_000;

// ---- small things --------------------------------------------------------------------------------

/** 1:02:30 or 12:05: a moment inside a video. */
export function clockLabel(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

/** A video's address that opens at a moment: YouTube's t=3723s, Twitch's t=1h2m3s. */
export function atLink(url, seconds) {
  try {
    const link = new URL(url);
    link.searchParams.delete("t");
    if (seconds > 0) {
      const s = Math.round(seconds);
      link.searchParams.set("t", /twitch\.tv$/.test(link.hostname) ? `${Math.floor(s / 3600)}h${Math.floor((s % 3600) / 60)}m${s % 60}s` : `${s}s`);
    }
    return link.toString();
  } catch {
    return url;
  }
}

/** «Castellano», «English», or the code of any other language. */
export const languageName = (code) => (["es", "en", "eu"].includes(code) ? t(`esports.lang.${code}`) : (code || "?").toUpperCase());

/** A small pill with the language's code: ES, EN. */
export const LangTag = ({ code, on = false }) => (code ? html`<span class=${`tn-lang${on ? " on" : ""}`}>${code.toUpperCase()}</span>` : null);

export const tierName = (tier) => t(`esports.tn.tier.${tier || "minor"}`);

/** «En directo», «Empieza en 3 días», «Terminó hace 5 días». */
export function statusLine(item, now) {
  if (item.status === "live") return t("esports.tn.live");
  if (item.status === "soon") return item.days === 1 ? t("esports.tn.tomorrow") : t("esports.tn.in", { n: item.days });
  const ago = -daysAway(localDay(item.end), now);
  if (ago >= 700) return t("esports.tn.ended.years", { n: Math.round(ago / 365) });
  if (ago >= 60) return t("esports.tn.ended.months", { n: Math.round(ago / 30.4) });
  return ago <= 0 ? t("esports.tn.ended.today") : ago === 1 ? t("esports.tn.ended.yesterday") : t("esports.tn.ended", { n: ago });
}

export const span = (item) => {
  const from = shortDate(localDay(item.start));
  const to = shortDate(localDay(item.end));
  return from === to ? from : `${from} – ${to}`;
};

/** The language the explorer starts with: this device's choice when the guide has it, else Spanish, else the first. */
export function startLanguage(languages) {
  const kept = readPref(CASTERS_PREF);
  if (kept === "all" || languages.includes(kept)) return kept;
  return languages.includes("es") ? "es" : languages[0] || "all";
}

export const writeLanguage = (code) => writePref(CASTERS_PREF, code);

/** The ones in `lang` first; all of them when none is, so nothing disappears for a language switch. */
export function inLanguage(items, lang) {
  if (lang === "all") return items;
  const mine = items.filter((item) => item.language === lang);
  return mine.length ? [...mine, ...items.filter((item) => item.language !== lang)] : items;
}

// ---- the shelf -----------------------------------------------------------------------------------

/** The tournaments of `keys`, asked again every few minutes; `find(game, query, web)` looks for more, of any year:
 * the official editions first, the AI on the web when there are none or with `web`. */
export function useTournaments(keys) {
  const [found, setFound] = useState({});
  const [finding, setFinding] = useState(null);
  const wanted = keys.join("|");
  const load = (key) =>
    getJson(`api/esports/tournaments?game=${encodeURIComponent(key)}`)
      .then((answer) => setFound((all) => ({ ...all, [key]: answer })))
      .catch(() => setFound((all) => ({ ...all, [key]: all[key] || { tournaments: [], failed: true } })));
  useEffect(() => {
    keys.forEach(load);
    const timer = setInterval(() => keys.forEach(load), SHELF_MS);
    return () => clearInterval(timer);
  }, [wanted]);
  const [result, setResult] = useState(null);
  const find = (key, query, web = false) => {
    if (finding) return;
    setFinding(web ? "web" : key);
    if (!web) setResult(null);
    post("api/esports/tournaments/find", { game: key, query, web })
      .then((answer) => {
        setFound((all) => ({ ...all, [key]: answer }));
        setResult((last) => ({ key, query, hits: web ? [...new Set([...(last?.hits || []), ...answer.hits])] : answer.hits, cached: answer.cached, official: !!answer.official }));
      })
      .catch((error) => toast(guideError(error.message)))
      .finally(() => setFinding(null));
  };
  return { found, finding, find, result, loading: keys.some((key) => !found[key]) };
}

function Poster({ item, gameName, now, onExplore }) {
  const meta = [item.stage, item.place, item.prize].filter(Boolean).join(" · ");
  const guide = item.guide;
  return html`<button type="button" class=${`tn-poster ${item.tier || "minor"} ${item.status}`} onClick=${() => onExplore(item)} aria-label=${t("esports.tn.open", { name: item.name })}>
    <span class="tn-art" aria-hidden="true">
      <span class="tn-game">${gameName(item.game)}</span>
      <span class="tn-ribbon">${tierName(item.tier)}</span>
    </span>
    <span class="tn-status">
      <small>${[statusLine(item, now), item.status !== "live" && span(item)].filter(Boolean).join(" · ")}</small>
    </span>
    <b class="tn-name">${item.name}</b>
    <small class="tn-meta">${meta}</small>
    ${item.status === "live" && html`<${DaysBar} start=${item.start} end=${item.end} status="live" progress=${item.progress} days=${item.days} tone="ok" />`}
    <span class="tn-foot">
      ${guide?.sessions
        ? html`<span class="tn-has"><${Icon} name="film" />${guide.days > 1 ? t("esports.tl.days_n", { n: guide.days }) : guide.sessions === 1 ? t("esports.tn.sessions.one") : t("esports.tn.sessions", { n: guide.sessions })}</span>
            ${guide.languages.slice(0, 3).map((code) => html`<${LangTag} key=${code} code=${code} />`)}`
        : html`<span class="tn-has quiet"><${Icon} name="sparkles" />${t("esports.tn.explore")}</span>`}
      <${Icon} name="chevron" />
    </span>
  </button>`;
}

/**
 * The tournaments of the games in `keys` as posters in a row that swipes. `onExplore(item)` opens one;
 * `smart` says whether the AI can look for more.
 */
export function TournamentShelf({ keys, gameName, now, onExplore, feeds, opening, onOpen }) {
  const { found, finding, find, result, loading } = useTournaments(keys);
  const [query, setQuery] = useState("");
  const [target, setTarget] = useState(keys[0]);
  const lookFor = keys.includes(target) ? target : keys[0];
  const last = result?.key === lookFor && result.query === query.trim() ? result : null;
  const [filter, setFilter] = useState("all");
  const several = keys.length > 1;
  const catalog = keys.flatMap((key) => found[key]?.tournaments || []);
  const [kept, setOrder] = useState(() => readPref(ORDER_PREF));
  const order = ORDERS.includes(kept) ? kept : "date";
  const sort = (next) => { setOrder(next); writePref(ORDER_PREF, next); };
  const items = inOrder(catalog.filter((item) => query.trim() && last?.hits?.length
    ? last.hits.includes(item.id)
    : tournamentMatches(item, query)), order, last?.hits);
  const round = Math.max(0, ...keys.map((key) => found[key]?.round || 0));
  const counts = { live: 0, soon: 0, over: 0 };
  for (const item of items) counts[item.status] += 1;
  const active = counts[filter] ? filter : "all";
  const shown = active === "all" ? items : items.filter((item) => item.status === active);
  const smart = found[lookFor]?.smart;
  const can = smart || found[lookFor]?.editions; // the official editions need no AI
  if (!catalog.length && loading) return html`<small class="hint es-note">${t("esports.loading")}</small>`;
  return html`<div class="tn-shelf">
    <div class="chips tn-seasons">
      ${(store.made || []).filter(p=>p.collection && keys.includes(p.collection.game)).map(page=>
        html`<a class="chip small" key=${page.id} href=${page.link}><${Icon} name="trophy" />${page.title}</a>`)}
      ${keys.includes("sc2") && !(store.made || []).some(p=>p.collection?.game==="sc2" && p.collection.year===2026)
        && html`<button type="button" class="chip small" onClick=${()=>askForView(t("made.sc2"))}><${Icon} name="plus" />${t("made.sc2_short")}</button>`}
    </div>
    <form class="tn-search" onSubmit=${(e) => { e.preventDefault(); if (can && !finding) { setFilter("all"); find(lookFor, query.trim()); } }}>
      <input type="search" maxlength="80" placeholder=${t("esports.tn.query")} aria-label=${t("esports.tn.query")}
        value=${query} onInput=${(e) => { setQuery(e.target.value); setFilter("all"); }} />
      ${can && several && html`<${Pills} className="tn-target" label=${t("esports.tn.target")} value=${lookFor} disabled=${!!finding}
        onChange=${setTarget} options=${keys.map((key) => ({ value: key, label: gameName(key) }))} />`}
      ${can && html`<button class="btn small" type="submit" disabled=${!!finding}>
        <${Icon} name="search" />${t(finding ? "esports.tn.finding" : "esports.tn.find")}
      </button>`}
    </form>
    <small class="hint" role="status">
      ${last?.hits ? t(last.official ? "esports.tn.official_hits" : last.cached ? "esports.tn.cached" : "esports.tn.hits", { n: last.hits.length, game: gameName(lookFor) })
        : !items.length && query ? t(can ? "esports.tn.press" : "esports.find.empty") : can && t("esports.tn.find.hint")}
    </small>
    ${last?.official && smart && html`<button type="button" class="chip small tn-web" disabled=${!!finding} onClick=${() => find(lookFor, query.trim(), true)}>
      <${Icon} name="sparkles" />${t(finding === "web" ? "esports.tn.finding" : "esports.tn.web")}</button>`}
    ${items.length > 0 &&
    html`<div class="chips tn-filter" role="group" aria-label=${t("esports.events")}>
      ${["all", "live", "soon", "over"]
        .filter((key) => key === "all" || counts[key] > 0)
        .map(
          (key) => html`<button type="button" key=${key} class="chip small" aria-pressed=${String(active === key)} onClick=${() => setFilter(key)}>
            ${key === "live" && html`<i class="es-dot" aria-hidden="true"></i>`}${t(`esports.tn.filter.${key}`)}${key !== "all" && html`<span class="tn-count">${counts[key]}</span>`}
          </button>`,
        )}
    </div>`}
    <${Howto} topic="esports" />
    ${items.length > 1 &&
    html`<div class="tn-order">
      <${Pills} label=${t("esports.tn.order")} value=${order} onChange=${sort} options=${ORDERS.map((value) => ({ value, label: t(`esports.tn.order.${value}`) }))} />
      ${store.assistant?.enabled && html`<button type="button" class="chip quiet" onClick=${() => askForView(t("made.from_esports", { game: keys.map((key) => gameName(key)).join(", ") }))}><${Icon} name="grid" />${t("made.make")}</button>`}
      ${round > 0 && html`<small class="hint">${t("esports.tn.round", { time: new Date(round * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) })}</small>`}
    </div>`}
    ${shown.length > 0 && html`<div class="tn-row" role="list" key=${active + order + query + (last?.key || "")}>
      ${shown.map((item) => {
        const channels = [...(item.guide?.broadcasts || [])];
        if (item.channel) channels.push({ url: item.channel });
        const choices = item.status === "live" ? streamChoices(channels, feeds[item.game]?.items || []).filter((s) => s.live) : [];
        return html`<div role="listitem" key=${item.id}>
          <${Poster} item=${item} gameName=${gameName} now=${now} onExplore=${onExplore} />
          ${choices.length > 0 && html`<button type="button" class="chip small tn-direct" disabled=${!!opening}
            onClick=${() => choices.length === 1 ? onOpen(choices[0].url) : onExplore(item)}><${Icon} name="play" />${t("esports.live")} · ${choices.length === 1 ? choices[0].name : choices.length}</button>`}
        </div>`;
      })}
    </div>`}
    ${!catalog.length && !smart && html`<small class="hint es-note">${t("esports.tn.none")}</small>`}
  </div>`;
}

// ---- the pieces the explorer and the remotes share ------------------------------------------------

const ERRORS = ["no_ai", "no_guide", "unavailable", "not_found"];
export const guideError = (code) => (ERRORS.includes(code) ? t(`esports.tn.error.${code}`) : /limit|budget|tomorrow/i.test(code || "") ? t("esports.tn.error.budget") : t("esports.tn.error.unavailable"));

/** The two sides, or covered ones with an eye: a pairing an earlier result decided. */
export function Sides({ a, b, aLogo, bLogo, covered, onReveal, score, winner }) {
  if (covered) {
    return html`<span class="tn-sides covered">
      <button type="button" class="tn-cover" onClick=${(event) => { event.stopPropagation(); onReveal(); }} aria-label=${t("esports.tn.reveal")} title=${t("esports.tn.reveal")}>
        <${Icon} name="eyeoff" />${t("esports.tn.who")}
      </button>
    </span>`;
  }
  const logo = (src) => (src ? html`<img class="es-logo" src=${src} alt="" loading="lazy" decoding="async" />` : null);
  return html`<span class="tn-sides">
    <b class=${winner === "a" ? "won" : winner === "b" ? "lost" : ""}>${a}${logo(aLogo)}</b>
    ${score ? html`<span class="tn-score">${score}</span>` : html`<i>vs</i>`}
    <b class=${winner === "b" ? "won" : winner === "a" ? "lost" : ""}>${logo(bLogo)}${b}</b>
  </span>`;
}

/**
 * A session's chapters as a timeline to jump along. Without spoilers only the ones that give nothing
 * away, a match once (not its later games), and the sides an earlier result decided covered.
 */
export function chaptersShown(chapters, hidden) {
  if (!hidden) return chapters;
  const shown = [];
  for (const chapter of chapters) {
    if (!chapter.safe) continue;
    const last = shown.at(-1);
    if (last && chapter.match && last.match === chapter.match) continue;
    shown.push(chapter);
  }
  return shown;
}

export function Chapters({ chapters, hidden, revealed, onReveal, current = null, busy = false, onJump }) {
  const shown = chaptersShown(chapters, hidden);
  if (!shown.length) return null;
  let n = 0;
  return html`<ol class="tn-chapters">
    ${shown.map((chapter) => {
      const paired = chapter.a && chapter.b;
      if (paired) n += 1;
      const covered = hidden && chapter.spoiler && !revealed.has(chapter.match);
      const here = current !== null && current === chapter.at;
      return html`<li key=${chapter.at} class=${`${paired ? "paired" : ""}${here ? " here" : ""}`}>
        <button type="button" class="tn-chapter" disabled=${busy} onClick=${() => onJump(chapter.at)} aria-label=${t("esports.tn.jump", { at: clockLabel(chapter.at) })}>
          <span class="tn-at">${clockLabel(chapter.at)}${!chapter.exact && html`<i title=${t("esports.tn.approx")}>≈</i>`}</span>
          ${paired
            ? html`<span class="tn-chapter-text">
                <small>${t("esports.tn.match_n", { n })}</small>
                <${Sides} a=${chapter.a} b=${chapter.b} covered=${covered} onReveal=${() => onReveal(chapter.match)} />
              </span>`
            : html`<span class="tn-chapter-text"><b>${chapter.title}</b></span>`}
          ${here ? html`<span class="tn-here"><${LiveMark} label=${t("esports.tn.here")} quiet /></span>` : html`<${Icon} name="play" />`}
        </button>
      </li>`;
    })}
  </ol>`;
}

/** The games of a match, each a jump to its start (esports-timeline.js, gamesShown). One with no moment looks like the
 * others: it may not have been played, and only tapping it says that it is not there. */
export function GameJumps({ games, busy, onGo }) {
  if (!games.length) return null;
  const go = (at, n) => (at === null ? toast(t("esports.tl.game.none", { n })) : onGo(at));
  return html`<div class="tl-games" role="group" aria-label=${t("esports.tl.games")}>
    ${games.map((at, i) => html`<button type="button" key=${i} disabled=${busy} onClick=${() => go(at, i + 1)} aria-label=${t("esports.tl.game.jump", { n: i + 1 })}>${t("esports.tl.game", { n: i + 1 })}</button>`)}
  </div>`;
}

/** Where a match can be seen, in the language wanted first: inside a session at its moment, or a video of its own. */
export function matchOptions(match, sessions, lang) {
  const options = [
    ...match.in.map((spot) => {
      const session = sessions.find((item) => item.id === spot.session);
      return session && { kind: "session", session: session.id, url: session.url, at: spot.at, language: session.language, label: session.channel };
    }),
    ...match.vods.map((vod) => ({ kind: "vod", url: vod.url, at: vod.at || 0, language: vod.language, label: vod.channel, games:vod.games })),
  ].filter(Boolean);
  return inLanguage(options, lang);
}

export function MatchRow({ match, sessions, lang, hidden, revealed, onReveal, opening, now, onOpen, onSeek }) {
  const options = matchOptions(match, sessions, lang);
  const covered = hidden && match.spoiler && !revealed.has(match.id);
  const first = options[0];
  const others = options.slice(1).filter((option, index, all) => option.language !== first?.language && all.findIndex((o) => o.language === option.language) === index);
  const go = (option) => (option.at ? onSeek(option.url, option.at) : onOpen(option.url));
  const pending = !match.score && match.date && daysAway(localDay(match.date), now) >= 0;
  return html`<li class=${`tn-match${match.followed ? " followed" : ""}${options.length ? "" : " quiet"}`}>
    <span class="tn-match-main">
      <${Sides} a=${match.a} b=${match.b} aLogo=${match.a_logo} bLogo=${match.b_logo} covered=${covered} onReveal=${() => onReveal(match.id)} score=${hidden ? null : match.score} winner=${hidden ? null : match.winner} />
      <small>${[match.date ? dayLabel(localDay(match.date), now) : null, match.format, pending ? t("esports.tn.to_come") : null].filter(Boolean).join(" · ")}</small>
    </span>
    ${first &&
    html`<span class="tn-match-go">
      <button type="button" class=${`round tn-play${opening === first.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => go(first)}
        aria-label=${t(first.kind === "session" ? "esports.tn.in_session" : "esports.tn.vod", { lang: languageName(first.language) })} title=${t(first.kind === "session" ? "esports.tn.in_session" : "esports.tn.vod", { lang: languageName(first.language) })}>
        <${Icon} name="play" />
      </button>
      <${LangTag} code=${first.language} on />
      ${others.map((option) => html`<button type="button" key=${option.url} class="tn-alt" disabled=${!!opening} onClick=${() => go(option)} title=${t("esports.tn.other_casters", { lang: languageName(option.language) })}><${LangTag} code=${option.language} /></button>`)}
    </span>`}
  </li>`;
}
