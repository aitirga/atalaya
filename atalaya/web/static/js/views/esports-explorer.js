// A championship opened, day by day (the shelf is in esports-tournaments.js; the server's esports_tournaments.py
// and esports_archive.py; the logic in ../esports-timeline.js).
//
// On opening, what is known shows at once and the server looks for the whole broadcasts of each day on YouTube
// and Twitch; the page asks again every couple of seconds while it does, so the days fill in as they are found.
// Only when that does not say enough (one still on, one with no official calendar) is the AI asked as well.
//
// The timeline: a thread of days in their stages, each with its matches as beads and whether the house saw it.
// A day opens under it: its broadcasts by language, one button to watch it or go on where it was left, and
// its matches in order, each a jump to its moment inside the video, with its games. The day before and after are
// a tap away. The page remembers, on each device, which championship and which day it was at; where each video
// was left is the house's (episodes.py).
//
// The matches also go by their stages, and as the draw with nobody's name on it (views/esports-bracket.js).
//
// Without spoilers (the house's «Sin spoilers»): no lengths, no pictures, no titles of the sites' own, as many
// games in a match as could be played, and the sides of a match that an earlier result decided covered until somebody taps.
//
// A championship kept by hand that is not a videogame (the bertsolari one) brings more of its own: its phases
// and its final, and sessions whose chapters are phases with verses (views/esports-bertso.js).

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { cardAttrs, DaysBar, LiveMark, compactNumber, dayLabel, daysAway, durationLabel, hourLabel, localDay, useNow } from "../blocks.js";
import { streamChoices } from "../esports-streams.js";
import { dayPlace, editionLabel, gamesShown, keepOpen, keepPlace, openingDay, placeIn, placeKept, sessionOf, stageName, stretches, trackOf, versionsOf } from "../esports-timeline.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { Bracket } from "./esports-bracket.js";
import { BertsoChampionship, BertsoStandings, PhaseList, Points } from "./esports-bertso.js";
import { episodeState, loadEpisodes, useEpisodes } from "./episode.js";
import { GameJumps, LangTag, MatchRow, Sides, clockLabel, guideError, inLanguage, languageName, span, startLanguage, statusLine, tierName, writeLanguage } from "./esports-tournaments.js";
import { effectiveLang, readPref, store, toast, writePref } from "../store.js";
import "../strings-esports.js";

const POLL_MS = 2_000; // while its broadcasts are being looked for
const PLACE_MS = 20_000; // where the videos were left, while it is open

const said = (stage) => stageName(stage, effectiveLang());
const hiding = () => !store.esports?.spoilers;

/**
 * What is known of a championship: { guide, searching, thinking, error, look, refresh }. `searching`: its
 * broadcasts are being looked for; `thinking`: the AI is asked too. `look()` looks again for all of it.
 */
function useChampionship(id) {
  const [state, setState] = useState({ guide: null, searching: true, error: null });
  const [thinking, setThinking] = useState(false);
  const alive = useRef(true);
  const asked = useRef(null); // the championship the AI was already asked about since it was opened
  const put = (more) => alive.current && setState((now) => ({ ...now, ...more }));
  const think = (fresh) => {
    asked.current = id;
    setThinking(true);
    return post("api/esports/tournament", { id, fresh })
      .then((answer) => {
        put({ guide: answer.guide, error: null });
        if (answer.stale && fresh) toast(guideError(answer.reason || "budget"));
      })
      .catch((error) => put({ error: error.message }))
      .finally(() => alive.current && setThinking(false));
  };
  const take = (guide) => {
    put({ guide, searching: !!guide.searching, error: null });
    if (!guide.searching && guide.wants_guide && asked.current !== id) think(false);
  };
  const open = (fresh = false) =>
    post("api/esports/tournament/videos", { id, fresh })
      .then((answer) => { take(answer.guide); return answer.guide; })
      .catch((error) => put({ searching: false, error: error.message }));
  useEffect(() => {
    alive.current = true;
    asked.current = null;
    setState({ guide: null, searching: true, error: null });
    open();
    return () => { alive.current = false; };
  }, [id]);
  useEffect(() => {
    if (!state.guide || !state.searching) return undefined;
    const timer = setInterval(() => {
      getJson(`api/esports/tournament?id=${encodeURIComponent(id)}`).then((answer) => alive.current && take(answer.guide)).catch(() => {});
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [id, state.searching, !!state.guide]);
  const look = async () => {
    const guide = await open(true);
    if (guide && store.esports?.smart && !guide.bertso) await think(true);
    else if (guide && !guide.searching) toast(t("esports.tl.looked"));
  };
  return { ...state, thinking, look };
}

// ---- the thread of days --------------------------------------------------------------------------

const part = (date, options) => new Date(localDay(date)).toLocaleDateString(effectiveLang(), options).replace(".", "");

function DayBead({ day, first, picked, place, onAir, now, onPick }) {
  const played = day.state === "past";
  const label = [t("esports.tl.day", { n: day.n }), dayLabel(localDay(day.date), now), day.stages.map(said).join(", "),
    day.matches.length ? t(day.matches.length === 1 ? "esports.tl.matches.one" : "esports.tl.matches", { n: day.matches.length }) : null,
    place && t(`esports.tl.${place}`)].filter(Boolean).join(" · ");
  const beads = Math.min(day.matches.length || day.sessions.length, 6);
  return html`<button type="button" role="tab" aria-selected=${String(picked)} aria-label=${label} data-day=${day.date}
      class=${`tl-day ${day.state}${picked ? " on" : ""}${place ? ` ${place}` : ""}${day.sessions.length ? "" : " unfilmed"}${onAir ? " air" : ""}`} onClick=${() => onPick(day.date)}>
    <small>${part(day.date, { weekday: "short" })}</small>
    <b>${part(day.date, { day: "numeric" })}</b>
    <small class="tl-month">${first || part(day.date, { day: "numeric" }) === "1" ? part(day.date, { month: "short" }) : ""}</small>
    <span class="tl-knot" aria-hidden="true">${place === "seen" ? html`<${Icon} name="check" />` : null}</span>
    <span class="tl-beads" aria-hidden="true">${Array.from({ length: beads }, (_, n) => html`<i key=${n} class=${played || day.sessions.length ? "" : "soon"}></i>`)}</span>
  </button>`;
}

/** The championship's days in a row that swipes, under the stage each stretch belongs to. */
function DayThread({ days, sessions, picked, onAir, now, onPick }) {
  const row = useRef(null);
  const settled = useRef(false);
  useEffect(() => {
    const day = row.current?.querySelector(`[data-day="${picked}"]`);
    if (!day) return;
    const left = day.getBoundingClientRect().left - row.current.getBoundingClientRect().left + row.current.scrollLeft;
    row.current.scrollTo({ left: left - row.current.clientWidth / 2 + day.offsetWidth / 2, behavior: settled.current ? "smooth" : "instant" });
    settled.current = true;
  }, [picked, days.length]);
  const move = (event) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    const next = by && days[days.findIndex((day) => day.date === picked) + by];
    if (!next) return;
    event.preventDefault();
    onPick(next.date);
    requestAnimationFrame(() => row.current?.querySelector(`[data-day="${next.date}"]`)?.focus());
  };
  return html`<div class="tl-thread" role="tablist" aria-label=${t("esports.tl.days")} ref=${row} onKeyDown=${move}>
    ${stretches(days).map(
      (stretch, index) => html`<div class="tl-stretch" key=${stretch.days[0].date} style=${{ "--tl-shift": index % 4 }}>
        <span class="tl-stage"><span>${stretch.stage ? said(stretch.stage) : t("esports.tl.days")}</span></span>
        <div class="tl-days">
          ${stretch.days.map((day, n) => html`<${DayBead} key=${day.date} day=${day} first=${n === 0} picked=${day.date === picked} place=${dayPlace(day, sessions, episodeState)} onAir=${onAir === day.date} now=${now} onPick=${onPick} />`)}
        </div>
      </div>`,
    )}
  </div>`;
}

// ---- a day ---------------------------------------------------------------------------------------

/** A side's logo; its first letter while there is none, or when it does not load. */
function SideLogo({ src, name, covered }) {
  const [broken, setBroken] = useState(false);
  if (!src || covered || broken) return html`<span class="tl-logo none" aria-hidden="true">${covered ? "?" : (name || "?").slice(0, 1)}</span>`;
  return html`<img class="tl-logo" src=${src} alt="" loading="lazy" decoding="async" onError=${() => setBroken(true)} />`;
}

function MapDetails({ match, hidden }) {
  const [show, setShow] = useState(false);
  if (!match.maps?.length && !match.rounds?.length) return null;
  return html`<details class="tl-map-details" onToggle=${e=>setShow(e.currentTarget.open)}>
    <summary>${t(hidden?"made.reveal_maps":"made.maps")}</summary>
    ${show && match.rounds?.map(one=>html`<div key=${one.phase}>
      <b>${one.phase}</b>
      <span>${one.games===1?t("made.one_game"):t("made.round_games",{n:one.games})}</span>
      <span>${one.score}</span>
      <strong><${Icon} name="trophy"/>${match[one.winner]}</strong>
    </div>`)}
    ${show && match.maps?.map(game=>html`<div key=${game.n}>
      <b>${t("made.game_n",{n:game.n})}</b>
      <span>${game.start ? hourLabel(game.start*1000) : ""}</span>
      <span>${game.start && game.end>game.start ? clockLabel(game.end-game.start) : ""}</span>
      ${game.winner && html`<strong><${Icon} name="trophy"/>${match[game.winner]}</strong>`}
    </div>`)}
  </details>`;
}

function TrackMatch({ row, here, left, hidden, revealed, onReveal, busy, now, onGo, lang, sessions, focus }) {
  const { match } = row;
  const covered = hidden && match.spoiler && !revealed.has(match.id);
  const alternatives = inLanguage(match.in.map(spot=>{
    const session = sessions.find(one=>one.id===spot.session);
    const part = session?.chapters?.find(c=>c.match===match.id);
    return session && (!hidden || part?.safe) ? {...spot, url:session.url, channel:session.channel, games:part?.games} : null;
  }).filter(Boolean),lang);
  const own = row.at === null ? (inLanguage(match.vods, lang)[0] || alternatives[0]) : null;
  const language = own?.language?.toUpperCase();
  const credits = own && [own.channel, own.channel?.toUpperCase().split(" ").includes(language) ? null : language, own.source].filter(Boolean).join(" · ");
  const games = own ? gamesShown(own.games,match.format,hidden) : row.games;
  const focused = match.id===focus;
  const element = useRef(null);
  useEffect(()=>{
    if(!focused) return;
    const timer=setTimeout(()=>element.current?.scrollIntoView({block:"center"}),230);
    return ()=>clearTimeout(timer);
  },[focused]);
  const go = row.at !== null ? () => onGo(null, row.at) : own ? () => onGo(own.url, own.at || 0) : null;
  const when = match.start ? hourLabel(match.start * 1000) : null;
  const soon = match.status === "soon" || (!match.status && !match.score && match.date && daysAway(localDay(match.date), now) >= 0);
  const [a, b] = [match.a_name || match.a, match.b_name || match.b];
  const label = row.at !== null ? t("esports.tn.jump", { at: clockLabel(row.at) }) : own ? t("esports.tn.vod", { lang: languageName(own.language) }) : null;
  return html`<li ref=${element} class=${`tl-match${focused?" selected":""}${here ? " here" : ""}${match.followed ? " followed" : ""}${go ? "" : " quiet"}`}>
    <span class="tl-node" aria-hidden="true"></span>
    <div class="tl-card">
      ${go && html`<button type="button" class="tl-hit" disabled=${busy} onClick=${go} aria-label=${covered ? label : `${a} vs ${b} · ${label}`} title=${label}></button>`}
      <div class="tl-line">
        <span class="tl-when">${row.at !== null ? html`${clockLabel(row.at)}${!row.exact && html`<i title=${t("esports.tn.approx")}>≈</i>`}` : when}</span>
        ${left && !here
          ? html`<span class="tl-left"><${Icon} name="pin" />${t("esports.tl.left_here")}</span>`
          : html`<small>${[row.at !== null && when && soon ? when : null, match.round && match.round !== match.stage ? said(match.round) : null, match.format, soon ? t("esports.tn.to_come") : null].filter(Boolean).join(" · ")}</small>`}
        ${match.status === "live" && html`<${LiveMark} />`}
        ${["postponed", "canceled"].includes(match.status) && html`<small>${t("made."+match.status)}</small>`}
        ${here && html`<span class="tl-here"><${LiveMark} label=${t("esports.tn.here")} quiet /></span>`}
        ${go && html`<span class="tl-play" aria-hidden="true"><${Icon} name="play" /></span>`}
      </div>
      <div class="tl-sides">
        <${SideLogo} key="a" src=${match.a_logo} name=${a} covered=${covered} />
        <${Sides} a=${a} b=${b} covered=${covered} onReveal=${() => onReveal(match.id)} score=${hidden ? null : match.score} winner=${hidden ? null : match.winner} />
        <${SideLogo} key="b" src=${match.b_logo} name=${b} covered=${covered} />
      </div>
      ${credits && html`<small class="tl-recording">${credits}</small>`}
      ${!soon && match.maps?.length>0 && !games.length && html`<small class="tl-recording">${t(go?"made.no_marks":"made.no_recording")}</small>`}
      <${GameJumps} games=${games} busy=${busy} onGo=${(at) => onGo(own?.url || null, at)} />
      ${match.vods.filter(video=>video!==own && video.checked).map(video=>html`<button type="button" class="chip small tl-alternative" disabled=${busy}
        onClick=${()=>onGo(video.url,video.at||0)}>${t("made.alternative",{channel:video.channel || video.platform})}</button>`)}
      <${MapDetails} match=${match} hidden=${hidden} />
    </div>
  </li>`;
}

const TrackMark = ({ row, here, hidden, revealed, onReveal, busy, onGo }) => {
  const { chapter } = row;
  return html`<li class=${`tl-mark${here ? " here" : ""}`}>
    <span class="tl-node" aria-hidden="true"></span>
    <button type="button" disabled=${busy} onClick=${() => onGo(null, chapter.at)} aria-label=${t("esports.tn.jump", { at: clockLabel(chapter.at) })}>
      <span class="tl-when">${clockLabel(chapter.at)}</span>
      ${chapter.a && chapter.b
        ? html`<${Sides} a=${chapter.a} b=${chapter.b} covered=${hidden && chapter.spoiler && !revealed.has(chapter.match)} onReveal=${() => onReveal(chapter.match)} />`
        : html`<b>${said(chapter.title)}</b>`}
      <${Icon} name="play" />
    </button>
  </li>`;
};

/** One day: whose broadcast, watching it or going on with it, and its matches along the video. */
function DayPanel({ day, days, guide, lang, picked, onVersion, hidden, revealed, onReveal, tv, opening, searching, now, onDay, onOpen, onSeek, focus }) {
  const versions = versionsOf(day, guide.sessions, lang);
  const session = sessionOf(versions, { picked, state: episodeState });
  const index = days.indexOf(day);
  const busy = !!opening;
  const place = session ? episodeState(session) : {};
  const onTv = !!session && tv?.video === session.video;
  const rows = session?.phases ? [] : trackOf(day, session, guide.matches, hidden);
  const at = onTv && typeof tv.time === "number" ? tv.time : null;
  const here = at === null ? null : placeIn(rows, at).now;
  const left = place.started && at === null ? placeIn(rows, place.at).now : null;
  const go = (url, seconds) => (url ? (seconds ? onSeek(url, seconds) : onOpen(url)) : onSeek(session.url, seconds));
  // «Semifinales» says more than «Eliminatorias», when every match of the day is one.
  const rounds = [...new Set(day.matches.map((id) => guide.matches.find((match) => match.id === id)?.round?.replace(/\s+\d+$/, "") || ""))];
  const title = session?.title || (rounds.length === 1 && /final|bracket|place/i.test(rounds[0]) ? said(rounds[0]) : day.stages.map(said).join(" · ")) || (day.matches.length ? "" : t("esports.tl.day", { n: day.n }));
  const next = days.slice(index + 1).find((one) => one.sessions.length);
  const covered = left && ((left.match || left.chapter)?.spoiler) && hidden && !revealed.has(left.match?.id || left.chapter?.match);
  const sides = left && !covered ? (left.match || (left.chapter?.a ? left.chapter : null)) : null;
  const step = (by, icon, label) => html`<button type="button" class="round tl-step" disabled=${!days[index + by]} onClick=${() => onDay(days[index + by].date)} aria-label=${label} title=${label}><${Icon} name=${icon} /></button>`;
  return html`<section class=${`tl-panel${onTv ? " on-tv" : ""}`} aria-label=${t("esports.tl.day", { n: day.n })}>
    <header class="tl-head">
      ${step(-1, "left", t("esports.tl.before"))}
      <span class="tl-title">
        <small>${[t("esports.tl.day_of", { n: day.n, total: days.length }), new Date(localDay(day.date)).toLocaleDateString(effectiveLang(), { weekday: "long", day: "numeric", month: "long" })].join(" · ")}</small>
        <b>${title}</b>
      </span>
      ${step(1, "chevron", t("esports.tl.after"))}
    </header>

    ${versions.length > 0 && html`<div class="tl-versions" role="radiogroup" aria-label=${t("esports.tn.casters")}>
      ${versions.map((item) => {
        const state = episodeState(item);
        return html`<button type="button" role="radio" key=${item.id} aria-checked=${String(item.id === session.id)} class="tl-version" onClick=${() => onVersion(item.id)}>
          ${!item.version && html`<${LangTag} code=${item.language} on=${item.id === session.id} />`}
          <span><b>${item.version || item.channel || languageName(item.language)}</b>
            ${(item.casters?.length > 0 || item.official) && html`<small>${item.casters?.length ? item.casters.join(", ") : t("esports.src.official")}</small>`}</span>
          ${state.done ? html`<${Icon} name="check" />` : state.started ? html`<i class="tl-half" aria-label=${t("esports.tl.half")}></i>` : null}
        </button>`;
      })}
    </div>`}

    ${session && html`
      ${session.singers && html`<div class="tn-who"><${Icon} name="users" /><span>${session.singers.join(", ")}</span>
        <small>${[session.gai_jartzailea ? t("bertso.gai", { name: session.gai_jartzailea }) : null, session.platform === "bertsoa" ? t("bertso.clips", { n: session.clips }) : session.channel].filter(Boolean).join(" · ")}</small></div>`}
      ${!hidden && session.thumb && html`<img class="tn-thumb" src=${session.thumb} alt="" loading="lazy" />`}
      <div class="tl-actions">
        ${place.started && !onTv
          ? html`<button type="button" class=${`btn tn-watch${opening === session.url ? " busy" : ""}`} disabled=${busy} onClick=${() => onSeek(session.url, Math.max(0, place.at - 5))}>
                <${Icon} name="play" /><span><b>${t("esports.tl.go_on")}</b><small>${[clockLabel(place.at), sides && `${sides.a} vs ${sides.b}`].filter(Boolean).join(" · ")}</small></span>
              </button>
              <button type="button" class="btn tl-again" disabled=${busy} onClick=${() => onSeek(session.url, 0)} aria-label=${t("esports.tl.restart")} title=${t("esports.tl.restart")}><${Icon} name="repeat" /></button>`
          : html`<button type="button" class=${`btn tn-watch${opening === session.url ? " busy" : ""}`} disabled=${busy || onTv} onClick=${() => onOpen(session.url)}>
              <${Icon} name="play" /><span><b>${t(onTv ? "esports.tl.on_now" : session.platform === "bertsoa" ? "bertso.watch" : place.done ? "esports.tl.again" : "esports.tl.watch_day")}</b>
                ${!hidden && session.seconds ? html`<small>${durationLabel(session.seconds)}</small>` : null}</span>
            </button>
            ${place.done && next && html`<button type="button" class="btn tl-next" onClick=${() => onDay(next.date)}>${t("esports.tl.next_day")}<${Icon} name="chevron" /></button>`}`}
      </div>`}

    ${session?.phases
      ? session.phases.length
        ? html`<${PhaseList} session=${session} hidden=${hidden} busy=${busy} onJump=${(seconds) => onSeek(session.url, seconds)} />`
        : html`<small class="hint">${t("bertso.no_phases")}</small>`
      : rows.length > 0 && html`<ol class="tl-track">
          ${rows.map((row) => (row.kind === "match"
            ? html`<${TrackMatch} key=${row.id} row=${row} here=${here === row} left=${left === row} hidden=${hidden} revealed=${revealed} onReveal=${onReveal} busy=${busy} now=${now} lang=${lang} onGo=${go} sessions=${guide.sessions} focus=${focus} />`
            : html`<${TrackMark} key=${row.id} row=${row} here=${here === row} hidden=${hidden} revealed=${revealed} onReveal=${onReveal} busy=${busy} onGo=${go} />`))}
        </ol>`}
    ${session && !session.phases && !rows.some((row) => row.at !== null) && html`<small class="hint">${t("esports.tn.no_chapters")}</small>`}
    ${!session && !rows.some(row=>row.match?.vods?.some(v=>v.checked)) && html`<small class="hint tl-none">${t(searching ? "esports.tl.finding_day" : day.state === "past" ? "esports.tl.no_video" : day.state === "today" ? "esports.tl.today" : "esports.tl.soon")}</small>`}
    ${!hidden && session?.results && html`<${Points} title=${t("bertso.results")} rows=${session.results.rows} />`}
  </section>`;
}

// ---- the rest ------------------------------------------------------------------------------------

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

/** The championship's other years, a tap to change to one; the AI looks for them when no calendar says them. */
function Editions({ info, editions, onExplore }) {
  const [busy, setBusy] = useState(null);
  const smart = store.esports?.smart && !store.esports?.demo;
  if (!editions.length && !smart) return null;
  const go = (mark, body) => {
    if (busy) return;
    setBusy(mark);
    post("api/esports/tournaments/find", { game: info.game, ...body })
      .then((answer) => {
        const hits = answer.tournaments.filter((item) => answer.hits.includes(item.id) && item.id !== info.id);
        if (body.of) toast(t(hits.length ? "esports.tl.editions.found" : "esports.tl.editions.none", { n: hits.length }));
        else if (hits[0]) onExplore(hits[0]);
        if (body.of && hits.length) onExplore({ ...info, looked: Date.now() });
      })
      .catch((error) => toast(guideError(error.message)))
      .finally(() => setBusy(null));
  };
  const open = (one) => {
    if (one.serie) return go(one.serie, { serie: one.serie });
    return getJson(`api/esports/tournament?id=${encodeURIComponent(one.id)}`).then((answer) => onExplore(answer.guide.tournament)).catch((error) => toast(guideError(error.message)));
  };
  return html`<div class="tl-editions">
    <div class="group-title"><span>${t("esports.tl.editions")}</span></div>
    <div class="tl-years">
      ${editions.map((one) => html`<button type="button" key=${one.serie || one.id} class=${`tl-year${busy === one.serie ? " busy" : ""}`} disabled=${busy !== null} onClick=${() => open(one)} aria-label=${one.name}>
        <b>${editionLabel(one, info.name)}</b><small>${part(one.start, { month: "short", year: "numeric" })}</small>
      </button>`)}
      ${!editions.length && html`<button type="button" class="chip" disabled=${busy !== null} onClick=${() => go("ai", { of: info.id })}><${Icon} name="sparkles" />${t(busy ? "esports.tl.editions.finding" : "esports.tl.editions.find")}</button>`}
    </div>
  </div>`;
}

/** How the search goes, in a line that fills in, and the button to look again once it is over. */
function Looking({ guide, searching, thinking, onLook }) {
  const found = guide.sessions.length;
  const recorded = guide.matches.filter(m=>m.vods?.some(v=>v.checked)).length;
  const days = guide.days.filter((day) => day.sessions.length).length;
  const working = searching || thinking;
  return html`<div class=${`tl-looking${working ? " on" : ""}`} role="status">
    ${working
      ? html`<span class="tl-spin" aria-hidden="true"></span><span><b>${t(searching ? "esports.tl.searching" : "esports.tl.thinking")}</b>
          <small>${found ? t(days === 1 ? "esports.tl.found.one" : "esports.tl.found", { n: found, days }) : t("esports.tl.searching.hint")}</small></span>`
      : html`<span><small>${found ? t(days === 1 ? "esports.tl.found.one" : "esports.tl.found", { n: found, days }) : recorded ? t("made.individual", { n: recorded }) : t("esports.tl.found.none")}</small></span>
          ${!store.esports?.demo && !guide.tournament?.table && html`<button type="button" class="chip small" onClick=${onLook}><${Icon} name="search" />${t("esports.tl.look")}</button>`}`}
  </div>`;
}

/**
 * A championship opened: `item` is the shelf's poster (or what this device remembers of it). `onOpen(url)` puts a
 * video or a channel on (the TV through its PC, the Mac, or this device), `onSeek(url, at)` a video from a
 * moment; `onExplore(item)` changes to another championship. `day`: the day to open at, when it is known.
 */
export function TournamentExplorer({ item, day: asked = null, streams, gameName, pc, opening, onOpen, onSeek, onExplore, onClose, focus, target }) {
  const { guide, searching, thinking, error, look } = useChampionship(item.id);
  const now = useNow();
  const hidden = hiding();
  const kept = useMemo(() => placeKept(readPref, item.id), [item.id]);
  const [tab, setTab] = useState(asked ? "days" : kept.tab || "days");
  const [picked, setPicked] = useState(asked || kept.day || null); // the day chosen, else where the house is
  const [version, setVersion] = useState(kept.session || null);
  const [revealed, setRevealed] = useState(() => new Set());
  const [lang, setLang] = useState(null);
  const sessions = guide?.sessions || [];
  useEpisodes(sessions.map((session) => session.id));
  const info = { ...item, ...(guide?.tournament || {}) };
  const days = guide?.days || [];
  const languages = guide?.languages || [];
  const current = lang || startLanguage(languages);
  const reveal = (id) => setRevealed((all) => new Set(all).add(id));
  const pick = (code) => { writeLanguage(code); setLang(code); setVersion(null); };

  // The video on the TV or the Mac: YouTube's, Twitch's, or a bertso session on Atalaya's own player page.
  const page = pc?.state?.page;
  const on = page?.url && /[?&]v=([\w-]{11})|videos\/(\d+)|bertso\.html\?s=([\w-]+)/.exec(page.url);
  const tv = on ? { video: on[1] || on[2] || on[3], time: page.video?.time ?? null } : null;
  const onAir = tv && sessions.find((session) => session.video === tv.video)?.date;

  const opened = days.length ? openingDay(days, sessions, { kept: picked, state: episodeState, status: info.status }) : null;
  // The day it opened at stays while its broadcasts come in, unless one is chosen.
  const first = useRef({ id: null, day: null });
  if (first.current.id !== item.id) first.current = { id: item.id, day: null };
  if (opened && !searching && !first.current.day) first.current.day = opened;
  const day = days.find((one) => one.date === (picked || first.current.day || opened)) || days.find((one) => one.date === opened) || null;

  const goTo = (date) => {
    setPicked(date);
    setVersion(null);
    keepPlace(readPref, writePref, item.id, { day: date, session: null });
  };
  const choose = (id) => {
    setVersion(id);
    keepPlace(readPref, writePref, item.id, { day: day.date, session: id });
  };
  const show = (name) => { setTab(name); keepPlace(readPref, writePref, item.id, { tab: name }); };
  // What is opened is where this device is now, whoever comes back to it.
  const opens = (act) => (url, at) => {
    if (day) keepPlace(readPref, writePref, item.id, { day: day.date });
    return act(url, at);
  };

  // Left without closing it (the TV's remote came up, another tab): it opens here again for a while.
  const closed = useRef(false);
  useEffect(() => {
    closed.current = false;
    keepOpen(writePref, info);
    const leave = () => keepOpen(writePref, closed.current ? null : info);
    addEventListener("pagehide", leave);
    return () => { removeEventListener("pagehide", leave); leave(); };
  }, [item.id, info.name]);
  const close = () => { closed.current = true; onClose(); };

  useEffect(() => {
    if (!sessions.length) return undefined;
    const own = () => loadEpisodes([...(day?.sessions || []), ...sessions.filter((session) => session.video === tv?.video).map((session) => session.id)], true);
    addEventListener("atalaya:episodes", own);
    const timer = setInterval(own, PLACE_MS);
    return () => { removeEventListener("atalaya:episodes", own); clearInterval(timer); };
  }, [day?.date, sessions.length, tv?.video]);

  const stages = [];
  for (const match of guide?.matches || []) {
    const name = match.stage || t("esports.tn.matches");
    const stage = stages.find((entry) => entry.name === name);
    if (stage) stage.matches.push(match);
    else stages.push({ name, matches: [match] });
  }
  const live = info.status === "live" || info.status === "soon";
  const options = [...(guide?.broadcasts || item.guide?.broadcasts || [])];
  if (info.channel) options.push({ url: info.channel });
  const broadcasts = streamChoices(options, streams);
  const shownTab = ["matches", "bracket"].includes(tab) && stages.length ? tab : "days";
  const unsaid = sessions.filter((session) => !session.date); // a broadcast nobody says the day of

  return html`<${Sheet} className=${`tn-panel tl ${info.tier || "minor"}`} title=${info.name} subtitle=${[gameName(info.game), info.start && span(info), info.place].filter(Boolean).join(" · ")} label=${info.name} onClose=${close}>
    <div class="tn-explorer" key=${item.id}>
      ${target}
      <section ...${cardAttrs(guide?.design)} class=${`tn-hero ${info.tier || "minor"} ${info.status}`}>
        <span class="tn-hero-art" aria-hidden="true"><${Icon} name="trophy" /></span>
        <div class="tn-hero-text">
          <span class="tn-hero-tags">
            <span class="tn-ribbon">${tierName(info.tier)}</span>
            ${info.status === "live" ? html`<${LiveMark} label=${t("esports.tn.live")} />` : info.end && html`<small>${statusLine(info, now)}</small>`}
            ${info.prize && html`<small>${info.prize}</small>`}
          </span>
          ${guide?.summary ? html`<p>${guide.summary}</p>` : info.note && html`<p>${info.note}</p>`}
          ${guide?.format && html`<small class="tn-format"><${Icon} name="layers" />${guide.format}</small>`}
          ${guide?.season && html`<small class="tn-format">${t("made.stats", {played:guide.season.played, games:guide.season.games, videos:guide.season.watchable})}</small>`}
          ${guide?.season?.error && html`<small class="tn-format">${t("made.fail")}</small>`}
        </div>
        ${info.status === "live" && html`<${DaysBar} start=${info.start} end=${info.end} status="live" progress=${info.progress} days=${info.days} tone="ok" />`}
      </section>

      ${languages.length > 1 && html`<div class="tn-langs" role="group" aria-label=${t("esports.tn.casters")}>
        <${Icon} name="mic" />
        ${[...languages, "all"].map(
          (code) => html`<button type="button" key=${code} class="chip small" aria-pressed=${String(current === code)} onClick=${() => pick(code)}>${code === "all" ? t("esports.tn.lang.all") : languageName(code)}</button>`,
        )}
      </div>`}

      ${live && broadcasts.length > 0 && html`<div class="group-title"><span>${t(broadcasts.some((row) => row.live) ? "esports.tn.watch_live" : "esports.tn.where_live")}</span>${broadcasts.some((row) => row.live) && html`<span class="count">${broadcasts.filter((row) => row.live).length}</span>`}</div>
        <${Broadcasts} items=${broadcasts} lang=${current} opening=${opening} onOpen=${opens(onOpen)} />`}

      ${!guide && !error && html`<div class="tl-ghost" role="status" aria-label=${t("esports.tl.searching")}>${Array.from({ length: 7 }, (_, n) => html`<i key=${n}></i>`)}</div>`}
      ${error && !days.length && html`<div class="tn-error">
        <small class="hint">${guideError(error)}</small>
        ${!store.esports?.demo && error !== "no_ai" && html`<button type="button" class="btn small" onClick=${look}><${Icon} name="refresh" />${t("esports.tn.retry")}</button>`}
      </div>`}

      ${guide && html`
        ${guide.bertso && html`<${BertsoChampionship} bertso=${guide.bertso} hidden=${hidden} now=${now} opening=${opening} onOpen=${opens(onOpen)} />`}
        ${days.length > 0 && stages.length > 0 && html`<div class="tn-tabs" role="tablist">
          <button type="button" role="tab" aria-selected=${String(shownTab === "days")} onClick=${() => show("days")}>
            <${Icon} name="film" />${t("esports.tl.by_day")}<span class="tn-count">${days.length}</span>
          </button>
          <button type="button" role="tab" aria-selected=${String(shownTab === "matches")} onClick=${() => show("matches")}>
            <${Icon} name="list" />${t("esports.tn.matches")}<span class="tn-count">${guide.matches.length}</span>
          </button>
          <button type="button" role="tab" aria-selected=${String(shownTab === "bracket")} onClick=${() => show("bracket")}>
            <${Icon} name="bracket" />${t("esports.br")}
          </button>
        </div>`}

        ${shownTab === "days" && days.length > 0 && html`
          <${DayThread} days=${days} sessions=${sessions} picked=${day?.date} onAir=${onAir} now=${now} onPick=${goTo} />
          ${day && html`<${DayPanel} key=${day.date} day=${day} days=${days} guide=${guide} lang=${current} picked=${version} onVersion=${choose} hidden=${hidden} revealed=${revealed} onReveal=${reveal} focus=${focus}
            tv=${tv} opening=${opening} searching=${searching} now=${now} onDay=${goTo} onOpen=${opens(onOpen)} onSeek=${opens(onSeek)} />`}`}
        ${shownTab === "days" && unsaid.length > 0 && html`<div class="tl-unsaid">
          ${unsaid.map((session) => html`<button type="button" key=${session.id} class="chip" disabled=${!!opening} onClick=${() => onOpen(session.url)}><${Icon} name="play" /><${LangTag} code=${session.language} />${session.title || session.channel}</button>`)}
        </div>`}

        ${shownTab === "bracket" && html`<${Bracket} key=${item.id} matches=${guide.matches} sessions=${sessions} lang=${current} hidden=${hidden} opening=${opening}
          onOpen=${opens(onOpen)} onSeek=${opens(onSeek)} onDay=${(date) => { goTo(date); show("days"); }} />`}

        ${shownTab === "matches" && html`<div class="tn-stages">
          ${stages.map((stage) => html`<section class="tn-stage" key=${stage.name}>
            <h4>${said(stage.name)}</h4>
            <ul>${stage.matches.map((match) => html`<${MatchRow} key=${match.id} match=${match} sessions=${sessions} lang=${current} hidden=${hidden} revealed=${revealed} onReveal=${reveal} opening=${opening} now=${now} onOpen=${opens(onOpen)} onSeek=${opens(onSeek)} />`)}</ul>
          </section>`)}
        </div>`}

        ${!guide.bertso && info.status !== "soon" && html`<${Looking} guide=${guide} searching=${searching} thinking=${thinking} onLook=${look} />`}
        ${info.status === "soon" && !days.length && html`<small class="hint es-note">${t("esports.tn.empty")}</small>`}
        ${hidden && days.length > 0 && html`<small class="hint es-note">${t(guide.bertso ? "bertso.hidden_hint" : "esports.tn.hidden_hint")}</small>`}
        ${guide.bertso && html`<${BertsoStandings} bertso=${guide.bertso} hidden=${hidden} />`}
        ${!guide.bertso && html`<${Editions} info=${info} editions=${guide.editions || []} onExplore=${onExplore} />`}

        <footer class="tn-foot-note">
          ${guide.at && html`<small>${t("esports.tn.made", { when: `${dayLabel(guide.at * 1000, now).toLowerCase()}, ${hourLabel(guide.at * 1000)}` })}</small>`}
          ${[...new Set([...(guide.sources || []), ...(info.url ? [info.url] : [])])].map((url) => {
            let host = url;
            try {
              host = new URL(url).hostname.replace(/^www\./, "");
            } catch {
              /* shown as it is */
            }
            return html`<a key=${url} href=${url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${host}</a>`;
          })}
        </footer>`}
    </div>
  <//>`;
}

// ---- to go on with -------------------------------------------------------------------------------

/** The championships somebody is in the middle of, over the shelf: go on with the day left, or with the next one. */
export function LeftHalfway({ game, gameName, opening, onSeek, onOpen, onExplore }) {
  const [left, setLeft] = useState([]);
  useEffect(() => {
    let alive = true;
    const ask = () => getJson(`api/esports/tournaments/left${game ? `?game=${encodeURIComponent(game)}` : ""}`).then((answer) => alive && setLeft(answer.left || [])).catch(() => {});
    ask();
    addEventListener("atalaya:episodes", ask);
    const timer = setInterval(ask, 60_000);
    return () => { alive = false; removeEventListener("atalaya:episodes", ask); clearInterval(timer); };
  }, [game]);
  if (!left.length) return null;
  const hidden = hiding();
  return html`<div class="tl-left-row" role="list">
    ${left.map((one) => {
      const item = one.tournament;
      const onward = one.done ? one.after : null;
      const n = onward ? onward.n : one.n;
      const match = !onward && one.match && !(hidden && one.match.spoiler) ? `${one.match.a} vs ${one.match.b}` : null;
      const go = () => {
        keepPlace(readPref, writePref, item.id, { day: onward ? onward.date : one.session.date });
        return onward ? onOpen(onward.url) : onSeek(one.session.url, Math.max(0, one.at - 5));
      };
      return html`<div role="listitem" key=${item.id} class=${`tl-left-card ${item.tier || "minor"}`}>
        <button type="button" class="tl-left-text" onClick=${() => onExplore(item, onward ? onward.date : one.session.date)}>
          <small>${t(onward ? "esports.tl.next" : "esports.tl.go_on")}${game ? "" : ` · ${gameName(item.game)}`}</small>
          <b>${item.name}</b>
          <small>${[n && t("esports.tl.day_of", { n, total: one.days }), !onward && one.stages[0] && said(one.stages[0]), match].filter(Boolean).join(" · ")}</small>
          <span class="tl-left-beads" aria-hidden="true">${Array.from({ length: Math.min(one.days, 24) }, (_, k) => html`<i key=${k} class=${k + 1 < n ? "seen" : k + 1 === n ? "on" : ""}></i>`)}</span>
        </button>
        <button type="button" class=${`round tl-go${opening ? " busy" : ""}`} disabled=${!!opening} onClick=${go} aria-label=${t(onward ? "esports.tl.next_day" : "esports.tl.go_on")} title=${t(onward ? "esports.tl.next_day" : "esports.tl.go_on")}><${Icon} name="play" /></button>
      </div>`;
    })}
  </div>`;
}
