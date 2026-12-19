// Tournaments to explore, in the TV's «Esports» tab (views/esports.js; the server's esports_tournaments.py).
//
// The shelf: a poster per tournament, the ones on now first, then those coming, then those already
// played (the list keeps them for months). «Buscar torneos» asks the AI for more of them.
//
// The explorer: a tournament opened in a sheet. The AI finds where it can be watched and the server
// checks every video with its site; then the explorer shows the broadcasts live by language, the whole
// sessions already broadcast (a day or a block, with their casters) and, inside each, the moment every
// match begins, to jump from one to the next; and the matches by stage, each with where to see it. A
// switch picks the casters' language (Castellano, English) wherever there is a choice.
//
// Without spoilers (the house's «Sin spoilers»): no lengths, no pictures, no titles of the sites' own,
// only the chapters that give nothing away, and the sides of a match that an earlier result decided
// covered until somebody taps them. Scores only with spoilers on.
//
// A tournament kept by hand that is not a videogame (the bertsolari championship) brings more of its own:
// its phases and its final, and sessions whose chapters are phases with verses (views/esports-bertso.js).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { cardAttrs, DaysBar, LiveMark, compactNumber, dayLabel, daysAway, durationLabel, hourLabel, localDay, shortDate, useNow } from "../blocks.js";
import { streamChoices, tournamentMatches } from "../esports-streams.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { BertsoChampionship, BertsoStandings, PhaseList, Points } from "./esports-bertso.js";
import { effectiveLang, readPref, store, toast, writePref } from "../store.js";
import "../strings-esports.js";

const CASTERS_PREF = "esports.casters"; // the casters' language this device prefers: "es", "en" or "all"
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

const tierName = (tier) => t(`esports.tn.tier.${tier || "minor"}`);

/** «En directo», «Empieza en 3 días», «Terminó hace 5 días». */
function statusLine(item, now) {
  if (item.status === "live") return t("esports.tn.live");
  if (item.status === "soon") return item.days === 1 ? t("esports.tn.tomorrow") : t("esports.tn.in", { n: item.days });
  const ago = -daysAway(localDay(item.end), now);
  return ago <= 0 ? t("esports.tn.ended.today") : ago === 1 ? t("esports.tn.ended.yesterday") : t("esports.tn.ended", { n: ago });
}

const span = (item) => {
  const from = shortDate(localDay(item.start));
  const to = shortDate(localDay(item.end));
  return from === to ? from : `${from} – ${to}`;
};

/** The language the explorer starts with: this device's choice when the guide has it, else Spanish, else the first. */
function startLanguage(languages) {
  const kept = readPref(CASTERS_PREF);
  if (kept === "all" || languages.includes(kept)) return kept;
  return languages.includes("es") ? "es" : languages[0] || "all";
}

/** The ones in `lang` first; all of them when none is, so nothing disappears for a language switch. */
function inLanguage(items, lang) {
  if (lang === "all") return items;
  const mine = items.filter((item) => item.language === lang);
  return mine.length ? [...mine, ...items.filter((item) => item.language !== lang)] : items;
}

// ---- the shelf -----------------------------------------------------------------------------------

/** The tournaments of `keys`, asked again every few minutes; `find(game)` asks the AI for more. */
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
  const find = (key, query) => {
    if (finding) return;
    setFinding(key);
    setResult(null);
    post("api/esports/tournaments/find", { game: key, query })
      .then((answer) => {
        setFound((all) => ({ ...all, [key]: answer }));
        setResult({ key, query, hits: answer.hits, cached: answer.cached });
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
      ${guide
        ? html`<span class="tn-has"><${Icon} name="film" />${guide.sessions === 1 ? t("esports.tn.sessions.one") : t("esports.tn.sessions", { n: guide.sessions })}</span>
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
  const items = catalog.filter((item) => query.trim() && last?.hits?.length
    ? last.hits.includes(item.id)
    : tournamentMatches(item, query));
  const order = { live: 0, soon: 1, over: 2 };
  items.sort((a, b) => Number(!!last?.hits?.includes(b.id)) - Number(!!last?.hits?.includes(a.id)) ||
    order[a.status] - order[b.status] || (a.status === "over" ? b.end.localeCompare(a.end) : a.status === "soon" ? a.start.localeCompare(b.start) : 0));
  const counts = { live: 0, soon: 0, over: 0 };
  for (const item of items) counts[item.status] += 1;
  const active = counts[filter] ? filter : "all";
  const shown = active === "all" ? items : items.filter((item) => item.status === active);
  const smart = found[lookFor]?.smart;
  if (!catalog.length && loading) return html`<small class="hint es-note">${t("esports.loading")}</small>`;
  return html`<div class="tn-shelf">
    <form class="tn-search" onSubmit=${(e) => { e.preventDefault(); if (smart && !finding) { setFilter("all"); find(lookFor, query.trim()); } }}>
      <input type="search" maxlength="80" placeholder=${t("esports.tn.query")} aria-label=${t("esports.tn.query")}
        value=${query} onInput=${(e) => { setQuery(e.target.value); setFilter("all"); }} />
      ${smart && several && html`<${Pills} className="tn-target" label=${t("esports.tn.target")} value=${lookFor} disabled=${!!finding}
        onChange=${setTarget} options=${keys.map((key) => ({ value: key, label: gameName(key) }))} />`}
      ${smart && html`<button class="btn small" type="submit" disabled=${!!finding}>
        <${Icon} name="sparkles" />${t(finding ? "esports.tn.finding" : "esports.tn.find")}
      </button>`}
    </form>
    <small class="hint" role="status">
      ${last?.hits ? t(last.cached ? "esports.tn.cached" : "esports.tn.hits", { n: last.hits.length, game: gameName(lookFor) })
        : !items.length && query ? t("esports.find.empty") : smart && t("esports.tn.find.hint")}
    </small>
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
    ${shown.length > 0 && html`<div class="tn-row" role="list" key=${active + query + (last?.key || "")}>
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

// ---- the explorer --------------------------------------------------------------------------------

const ERRORS = ["no_ai", "no_guide", "unavailable", "not_found"];
export const guideError = (code) => (ERRORS.includes(code) ? t(`esports.tn.error.${code}`) : /limit|budget|tomorrow/i.test(code || "") ? t("esports.tn.error.budget") : t("esports.tn.error.unavailable"));

function useGuide(id, demoWithoutGuide) {
  const [state, setState] = useState({ guide: null, busy: true, error: null });
  const ask = (fresh = false) => {
    setState((now) => ({ ...now, busy: true, error: null }));
    return post("api/esports/tournament", { id, fresh })
      .then((answer) => {
        setState({ guide: answer.guide, busy: false, error: null });
        if (answer.stale) toast(guideError(answer.reason || "budget"));
      })
      .catch((error) => setState((now) => ({ ...now, busy: false, error: error.message })));
  };
  useEffect(() => {
    if (demoWithoutGuide) setState({ guide: null, busy: false, error: "no_guide" });
    else ask(false);
  }, [id, demoWithoutGuide]);
  return { ...state, ask };
}

/** The steps the AI goes through, one after another while it works: something to look at for a minute. */
function GuideWaiting() {
  const [step, setStep] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setStep((n) => Math.min(n + 1, 3)), 9000);
    return () => clearInterval(timer);
  }, []);
  return html`<div class="tn-waiting" role="status">
    <span class="tn-orbit" aria-hidden="true"><${Icon} name="sparkles" /></span>
    <ol>
      ${[0, 1, 2, 3].map((n) => html`<li key=${n} class=${n < step ? "done" : n === step ? "now" : ""}><${Icon} name=${n < step ? "check" : "sparkles"} />${t(`esports.tn.step.${n}`)}</li>`)}
    </ol>
    <small class="hint">${t("esports.tn.wait")}</small>
  </div>`;
}

/** The two sides, or covered ones with an eye: a pairing an earlier result decided. */
function Sides({ a, b, aLogo, bLogo, covered, onReveal, score, winner }) {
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

/** One day of sessions: its versions by language (a switch when there are several), the chosen one's chapters. */
function SessionDay({ day, versions, lang, hidden, revealed, onReveal, playing, opening, now, onOpen, onSeek }) {
  const ordered = inLanguage(versions, lang);
  const [picked, setPicked] = useState(ordered[0].id);
  useEffect(() => setPicked(inLanguage(versions, lang)[0].id), [lang]);
  const session = versions.find((item) => item.id === picked) || ordered[0];
  const onTv = playing && playing === session.video;
  const title = session.title || (day ? shortDate(localDay(day)) : t("esports.tn.session"));
  return html`<article class=${`tn-session${onTv ? " on-tv" : ""}`}>
    <header>
      <span class="tn-day">
        ${day ? html`<b>${new Date(localDay(day)).toLocaleDateString(effectiveLang(), { day: "numeric" })}</b><small>${new Date(localDay(day)).toLocaleDateString(effectiveLang(), { month: "short" })}</small>` : html`<${Icon} name="film" />`}
      </span>
      <span class="tn-session-text">
        <b>${title}</b>
        <small>${[day ? dayLabel(localDay(day), now) : null, !hidden && session.seconds ? durationLabel(session.seconds) : null, !hidden ? session.named : null].filter(Boolean).join(" · ")}</small>
      </span>
      ${onTv && html`<span class="tag accent">${t("esports.tn.on_tv")}</span>`}
    </header>
    ${versions.length > 1 &&
    html`<div class="chips tn-versions" role="group" aria-label=${t("esports.tn.casters")}>
      ${ordered.map(
        (item) => html`<button type="button" key=${item.id} class="chip small" aria-pressed=${String(item.id === session.id)} onClick=${() => setPicked(item.id)}>
          ${!item.version && html`<${LangTag} code=${item.language} on=${item.id === session.id} />`}${item.version || item.channel || languageName(item.language)}
        </button>`,
      )}
    </div>`}
    ${session.singers
      ? html`<div class="tn-who">
          <${Icon} name="users" />
          <span>${session.singers.join(", ")}</span>
          <small>${[session.gai_jartzailea ? t("bertso.gai", { name: session.gai_jartzailea }) : null, session.platform === "bertsoa" ? t("bertso.clips", { n: session.clips }) : session.channel].filter(Boolean).join(" · ")}</small>
        </div>`
      : html`<div class="tn-who">
          <${Icon} name="mic" />
          <span>${session.casters.length ? session.casters.join(", ") : t("esports.tn.casters.unknown")}</span>
          <small>${[languageName(session.language), session.channel, session.platform === "twitch" ? "Twitch" : "YouTube"].filter(Boolean).join(" · ")}</small>
        </div>`}
    ${!hidden && session.thumb && html`<img class="tn-thumb" src=${session.thumb} alt="" loading="lazy" />`}
    <button type="button" class=${`btn tn-watch${opening === session.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => onOpen(session.url)}>
      <${Icon} name="play" />${t(session.platform === "bertsoa" ? "bertso.watch" : "esports.tn.watch_all")}
    </button>
    ${session.phases
      ? session.phases.length
        ? html`<${PhaseList} session=${session} hidden=${hidden} busy=${!!opening} onJump=${(at) => onSeek(session.url, at)} />`
        : html`<small class="hint">${t("bertso.no_phases")}</small>`
      : html`<${Chapters} chapters=${session.chapters} hidden=${hidden} revealed=${revealed} onReveal=${onReveal} busy=${!!opening} onJump=${(at) => onSeek(session.url, at)} />
        ${session.chapters.length === 0 && html`<small class="hint">${t("esports.tn.no_chapters")}</small>`}`}
    ${!hidden && session.results && html`<${Points} title=${t("bertso.results")} rows=${session.results.rows} />`}
  </article>`;
}

/** Where a match can be seen, in the language wanted first: inside a session at its moment, or a video of its own. */
function matchOptions(match, sessions, lang) {
  const options = [
    ...match.in.map((spot) => {
      const session = sessions.find((item) => item.id === spot.session);
      return session && { kind: "session", url: session.url, at: spot.at, language: session.language, label: session.channel };
    }),
    ...match.vods.map((vod) => ({ kind: "vod", url: vod.url, at: vod.at || 0, language: vod.language, label: vod.channel })),
  ].filter(Boolean);
  return inLanguage(options, lang);
}

function MatchRow({ match, sessions, lang, hidden, revealed, onReveal, opening, now, onOpen, onSeek }) {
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

function Broadcasts({ items, lang, opening, onOpen }) {
  if (!items.length) return null;
  return html`<div class="tn-broadcasts">
    ${inLanguage(items, lang).sort((a, b) => Number(b.live) - Number(a.live)).map(
      (item) => html`<button type="button" key=${item.id} class=${`tn-broadcast ${item.platform}${item.live ? " live" : ""}${opening === item.url ? " busy" : ""}`} disabled=${!!opening} onClick=${() => onOpen(item.url)}>
        <span class="tn-broadcast-top">
          <${LangTag} code=${item.language} on />
          <small>${item.platform === "twitch" ? "Twitch" : "YouTube"}</small>
          ${item.live && html`<${LiveMark} label=${item.viewers ? compactNumber(item.viewers) : undefined} />`}
          ${item.official && html`<span class="tn-official" title=${t("esports.tn.official")}><${Icon} name="check" /></span>`}
        </span>
        <b>${item.name}</b>
        ${item.variant && html`<small>${store.esports?.spoilers ? item.variant : item.variantNumber}</small>`}
        ${item.language && html`<small><${Icon} name="mic" />${item.casters?.length ? item.casters.join(", ") : languageName(item.language)}</small>`}
      </button>`,
    )}
  </div>`;
}

/**
 * A tournament opened: `item` is the shelf's poster. `onOpen(url)` puts a video or a channel on (the TV
 * through its PC, or this device), `onSeek(url, at)` a video from a moment.
 */
export function TournamentExplorer({ item, streams, gameName, pc, opening, onOpen, onSeek, onClose }) {
  const { guide, busy, error, ask } = useGuide(item.id, store.esports?.demo && !item.guide);
  const now = useNow();
  const hidden = !store.esports?.spoilers;
  const [tab, setTab] = useState("sessions");
  const [revealed, setRevealed] = useState(() => new Set());
  const languages = guide?.languages || [];
  const [lang, setLang] = useState(null);
  const current = lang || startLanguage(languages);
  const pick = (code) => {
    writePref(CASTERS_PREF, code);
    setLang(code);
  };
  const reveal = (id) => setRevealed((all) => new Set(all).add(id));
  const info = guide?.tournament || item;
  // The video on the TV: YouTube's, Twitch's, or a bertso session on Atalaya's own player page.
  const playing = pc?.state?.page?.url && /[?&]v=([\w-]{11})|videos\/(\d+)|bertso\.html\?s=([\w-]+)/.exec(pc.state.page.url);
  const playingVideo = playing ? playing[1] || playing[2] || playing[3] : null;

  const days = [];
  for (const session of guide?.sessions || []) {
    const day = days.find((entry) => entry.day === session.date);
    if (day) day.versions.push(session);
    else days.push({ day: session.date, versions: [session] });
  }
  const stages = [];
  for (const match of guide?.matches || []) {
    const name = match.stage || t("esports.tn.matches");
    const stage = stages.find((entry) => entry.name === name);
    if (stage) stage.matches.push(match);
    else stages.push({ name, matches: [match] });
  }
  const live = info.status === "live" || info.status === "soon";
  const options = [...(guide?.broadcasts || item.guide?.broadcasts || [])];
  if (info.channel || item.channel) options.push({ url: info.channel || item.channel });
  const broadcasts = streamChoices(options, streams);
  const hasSessions = days.length > 0;
  const hasMatches = stages.length > 0;
  const shownTab = tab === "sessions" && !hasSessions && hasMatches ? "matches" : tab;
  const refresh = html`<button type="button" class="round" aria-label=${t("esports.tn.refresh")} title=${t("esports.tn.refresh")} disabled=${busy} onClick=${() => ask(true)}><${Icon} name="refresh" /></button>`;

  return html`<${Sheet} className=${`tn-panel ${info.tier || "minor"}`} title=${info.name} subtitle=${[gameName(info.game), span(info), info.place].filter(Boolean).join(" · ")} label=${info.name} actions=${!store.esports?.demo && refresh} onClose=${onClose}>
    <div class="tn-explorer">
      <section ...${cardAttrs(guide?.design)} class=${`tn-hero ${info.tier || "minor"} ${info.status}`}>
        <span class="tn-hero-art" aria-hidden="true"><${Icon} name="trophy" /></span>
        <div class="tn-hero-text">
          <span class="tn-hero-tags">
            <span class="tn-ribbon">${tierName(info.tier)}</span>
            ${info.status === "live" ? html`<${LiveMark} label=${t("esports.tn.live")} />` : html`<small>${statusLine(info, now)}</small>`}
            ${info.prize && html`<small>${info.prize}</small>`}
          </span>
          ${guide?.summary ? html`<p>${guide.summary}</p>` : info.note && html`<p>${info.note}</p>`}
          ${guide?.format && html`<small class="tn-format"><${Icon} name="layers" />${guide.format}</small>`}
        </div>
        ${info.status === "live" && html`<${DaysBar} start=${info.start} end=${info.end} status="live" progress=${info.progress} days=${info.days} tone="ok" />`}
      </section>

        ${languages.length > 1 &&
        html`<div class="tn-langs" role="group" aria-label=${t("esports.tn.casters")}>
          <${Icon} name="mic" />
          ${[...languages, "all"].map(
            (code) => html`<button type="button" key=${code} class="chip small" aria-pressed=${String(current === code)} onClick=${() => pick(code)}>${code === "all" ? t("esports.tn.lang.all") : languageName(code)}</button>`,
          )}
        </div>`}

        ${live && broadcasts.length > 0 &&
        html`<div class="group-title"><span>${t(broadcasts.some((row) => row.live) ? "esports.tn.watch_live" : "esports.tn.where_live")}</span>${broadcasts.some((row) => row.live) && html`<span class="count">${broadcasts.filter((row) => row.live).length}</span>`}</div>
          <${Broadcasts} items=${broadcasts} lang=${current} opening=${opening} onOpen=${onOpen} />`}

      ${!guide && info.url && html`<a class="chip small" href=${info.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${t("esports.event.page")}</a>`}
      ${busy && !guide && html`<${GuideWaiting} />`}
      ${error && !guide && html`<div class="tn-error">
        <small class="hint">${guideError(error)}</small>
        ${!store.esports?.demo && error !== "no_ai" && html`<button type="button" class="btn small" onClick=${() => ask(false)}><${Icon} name="refresh" />${t("esports.tn.retry")}</button>`}
      </div>`}

      ${guide &&
      html`
        ${guide.bertso && html`<${BertsoChampionship} bertso=${guide.bertso} hidden=${hidden} now=${now} opening=${opening} onOpen=${onOpen} />`}
        ${(hasSessions || hasMatches) &&
        html`<div class="tn-tabs" role="tablist">
          <button type="button" role="tab" aria-selected=${String(shownTab === "sessions")} disabled=${!hasSessions} onClick=${() => setTab("sessions")}>
            <${Icon} name="film" />${t("esports.tn.sessions.title")}<span class="tn-count">${guide.sessions.length}</span>
          </button>
          <button type="button" role="tab" aria-selected=${String(shownTab === "matches")} disabled=${!hasMatches} onClick=${() => setTab("matches")}>
            <${Icon} name="list" />${t("esports.tn.matches")}<span class="tn-count">${guide.matches.length}</span>
          </button>
        </div>`}

        ${shownTab === "sessions" &&
        hasSessions &&
        html`<div class="tn-sessions">
          ${days.map(
            (entry) => html`<${SessionDay} key=${entry.day || entry.versions[0].id} day=${entry.day} versions=${entry.versions} lang=${current} hidden=${hidden} revealed=${revealed} onReveal=${reveal}
              playing=${playingVideo} opening=${opening} now=${now} onOpen=${onOpen} onSeek=${onSeek} />`,
          )}
        </div>
        ${hidden && html`<small class="hint es-note">${t(guide.bertso ? "bertso.hidden_hint" : "esports.tn.hidden_hint")}</small>`}`}
        ${guide.bertso && html`<${BertsoStandings} bertso=${guide.bertso} hidden=${hidden} />`}

        ${shownTab === "matches" &&
        hasMatches &&
        html`<div class="tn-stages">
          ${stages.map(
            (stage) => html`<section class="tn-stage" key=${stage.name}>
              <h4>${stage.name}</h4>
              <ul>
                ${stage.matches.map((match) => html`<${MatchRow} key=${match.id} match=${match} sessions=${guide.sessions} lang=${current} hidden=${hidden} revealed=${revealed} onReveal=${reveal} opening=${opening} now=${now} onOpen=${onOpen} onSeek=${onSeek} />`)}
              </ul>
            </section>`,
          )}
        </div>`}

        ${!hasSessions && !hasMatches && !live && html`<small class="hint es-note">${t("esports.tn.empty")}</small>`}

        <footer class="tn-foot-note">
          ${guide.at && html`<small>${t("esports.tn.made", { when: `${dayLabel(guide.at * 1000, now).toLowerCase()}, ${hourLabel(guide.at * 1000)}` })}</small>`}
          ${(guide.sources || []).map((url) => {
            let host = url;
            try {
              host = new URL(url).hostname.replace(/^www\./, "");
            } catch {
              /* shown as it is */
            }
            return html`<a key=${url} href=${url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${host}</a>`;
          })}
          ${info.url && !(guide.sources || []).includes(info.url) && html`<a href=${info.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${t("esports.event.page")}</a>`}
        </footer>`}
    </div>
  <//>`;
}
