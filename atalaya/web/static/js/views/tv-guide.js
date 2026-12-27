// The TV block's «Buscar» tab and the card of a series: ask for a title or a wish, get a few
// titles with their poster, IMDb score and the app to open, and start one or save it to
// «Mi lista». A card also says how far they are in the series, which episode comes next and
// lists each season's. The server asks the assistant's model and public catalogs (guide.py);
// the page only shows what comes back.

import { cardAttrs } from "../blocks.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, store, toast } from "../store.js";
import { Howto } from "./howto.js";
import { askForView } from "./made.js";
import { AppMark, appLabel, localLink } from "./tv-brands.js";

/**
 * Say so when the TV did not switch on (an LG cleaning its panel after being switched off ignores
 * Wake-on-LAN): the server puts the Apple TV's input as soon as it is switched on by hand.
 */
export function sayIfTvAsleep(done, app) {
  if (done?.tv_on === false) toast(t("tv.asleep", { what: app ? appLabel(app) : t("tv.asleep_box") }));
  else if (done?.box_shown === false) toast(t("tv.no_picture"));
}

// Hold to choose (moved to blocks.js, where the agenda's rows use it too).
export { useLongPress } from "../blocks.js";

// A card asked for from a room's block: the TV's sheet shows it when it opens.
let pending = null;
export const askInfo = (applianceId, target) => {
  pending = { applianceId, target };
};
export const takeInfo = (applianceId) => {
  const target = pending?.applianceId === applianceId ? pending.target : null;
  pending = null;
  return target;
};

// A tab asked for from elsewhere (Life's reminder leads to «Esports»): the TV's sheet opens on it.
let paneAsked = null;
export const askPane = (applianceId, pane) => {
  paneAsked = { applianceId, pane };
};
export const takePane = (applianceId) => {
  const pane = paneAsked?.applianceId === applianceId ? paneAsked.pane : null;
  paneAsked = null;
  return pane;
};

const votes = (n) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)} M` : n >= 1000 ? `${Math.round(n / 1000)} k` : String(n));
const score = (rating) => rating.toLocaleString(effectiveLang(), { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** IMDb's score, in IMDb's yellow; a link to its page when `link`. */
function Imdb({ imdb, link = false, withVotes = false }) {
  if (!imdb?.rating) return null;
  const body = html`<b>IMDb</b><span>${score(imdb.rating)}</span>${withVotes && imdb.votes ? html`<small>${t("tv.info.votes", { n: votes(imdb.votes) })}</small>` : null}`;
  if (!link) return html`<span class="tv-imdb">${body}</span>`;
  return html`<a class="tv-imdb" href=${imdb.url} target="_blank" rel="noopener noreferrer" title="IMDb">${body}<${Icon} name="external" /></a>`;
}

function Poster({ src, name, size = "" }) {
  const [broken, setBroken] = useState(false);
  return html`<span class=${`tv-poster ${size}`}>
    ${src && !broken ? html`<img src=${src} alt="" loading="lazy" onError=${() => setBroken(true)} />` : html`<span aria-hidden="true">${(name || "?").slice(0, 28)}</span>`}
  </span>`;
}

// ---- episodes ---------------------------------------------------------------------------

/** "T1 · E10". */
export const episodeAt = (season, episode) =>
  [season != null ? t("tv.season", { n: season }) : null, episode != null ? t("tv.episode", { n: episode }) : null].filter(Boolean).join(" · ");

/** Whether an episode ({ aired }, in seconds) is out by now. */
export const isOut = (episode) => episode?.aired != null && episode.aired * 1000 <= Date.now();

/** "12 dic", with the year when it is not this one. */
export function shortDay(seconds) {
  const day = new Date(seconds * 1000);
  const sameYear = day.getFullYear() === new Date().getFullYear();
  return day.toLocaleDateString(effectiveLang(), { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
}

/** What a watched series' card says under its name: the episode it is at, or the one that follows a finished one. */
export function showLine(show) {
  const next = show.next;
  if (show.finished && next) {
    const where = episodeAt(next.season, next.number);
    if (isOut(next)) return t("tv.show.next", { where });
    if (next.aired) return t("tv.show.next_on", { where, day: shortDay(next.aired) });
  }
  if (show.finished && show.left === 0 && !next) return t("tv.show.done");
  return episodeAt(show.season, show.episode) || appLabel(show.app) || "";
}

// ---- followed series -------------------------------------------------------------------------

/** The followed series that is this one (by its id in the catalog), if it is followed. */
export const trackedOf = (catalog) => (catalog ? (store.tracked || []).find((item) => item.catalog === catalog) : null) || null;

/** The green dot of a followed series with an episode out since it was last looked at. */
export function FreshDot({ className = "" }) {
  return html`<span class=${`tv-dot ${className}`} role="img" aria-label=${t("tv.tracked.new")} title=${t("tv.tracked.new")}></span>`;
}

const years = (item) => (item.year ? (item.ended && item.ended !== item.year ? `${item.year}–${item.ended}` : String(item.year)) : "");

// ---- the search ------------------------------------------------------------------------

// What was searched lately on this device, with what came back: a tap on one shows it again at once,
// without asking the model twice. A convenience, so the page works the same without it.
const RECENT_KEY = "atalaya.tv.searches";
const RECENT_MAX = 6;
const MORE_MAX = 36; // how long a list «Buscar más» may grow
function recentSearches() {
  try {
    const kept = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    if (!Array.isArray(kept)) return [];
    return kept
      .map((item) => (typeof item === "string" ? { text: item } : item)) // before results were kept
      .filter((item) => item && typeof item.text === "string" && item.text)
      .map((item) => ({ text: item.text, by: item.by || null, results: Array.isArray(item.results) ? item.results : null, done: !!item.done }))
      .slice(0, RECENT_MAX);
  } catch {
    return [];
  }
}
function keepSearch(found) {
  const entry = { text: found.asked, by: found.by, results: found.results, done: !!found.done };
  const kept = [entry, ...recentSearches().filter((old) => old.text.toLowerCase() !== entry.text.toLowerCase())].slice(0, RECENT_MAX);
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(kept));
  } catch {
    // private window, or no room: nothing is kept
  }
  return kept;
}

/** The search of one TV: what was asked, what came back. Kept by the sheet, so changing tab loses nothing. */
export function useFinder(appliance) {
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState(null); // { asked, by, results, kept, remember, done }
  const [recent, setRecent] = useState(recentSearches);
  const [adding, setAdding] = useState(false);
  const latest = useRef(0);
  const find = (text, skip, change) => post(`api/tv/${encodeURIComponent(appliance.id)}/find`, { query: text, lang: effectiveLang(), ...(skip ? { skip } : {}), ...(change ? { change } : {}) });
  // `remember` is false for the ideas offered under the box: they are always there.
  const run = async (asked, remember = true) => {
    const text = (asked ?? query).trim();
    if (!text) return;
    setQuery(text);
    setBusy(true);
    setAdding(false);
    const mine = ++latest.current;
    try {
      const answer = await find(text);
      if (mine !== latest.current) return;
      const next = { asked: text, by: answer.by, results: answer.results || [], remember };
      setFound(next);
      if (remember && next.results.length) setRecent(keepSearch(next));
    } catch (error) {
      if (mine === latest.current) toast(error.message);
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  };
  // A recent search shows what it found then; searching it again is one tap away.
  const reopen = (entry) => {
    if (!entry.results?.length) return run(entry.text);
    latest.current += 1;
    setBusy(false);
    setAdding(false);
    setQuery(entry.text);
    setFound({ asked: entry.text, by: entry.by, results: entry.results, done: entry.done, kept: true, remember: true });
    setRecent(keepSearch({ asked: entry.text, by: entry.by, results: entry.results, done: entry.done })); // it goes first
    return undefined;
  };
  // «Buscar más»: other titles for the same words, added under the ones already there.
  const more = async () => {
    if (!found || busy || adding) return;
    setAdding(true);
    const mine = ++latest.current;
    try {
      const shown = [...new Set(found.results.flatMap((item) => [item.title, item.name]).filter(Boolean))];
      const answer = await find(found.asked, shown, (found.changes || []).join("; "));
      if (mine !== latest.current) return;
      const keys = new Set(found.results.map((item) => item.key));
      const fresh = (answer.results || []).filter((item) => !keys.has(item.key));
      const results = [...found.results, ...fresh];
      const next = { ...found, results, done: fresh.length === 0 || results.length >= MORE_MAX };
      setFound(next);
      if (!fresh.length) toast(t("tv.find.no_more"));
      if (found.remember) setRecent(keepSearch(next));
    } catch (error) {
      if (mine === latest.current) toast(error.message);
    } finally {
      if (mine === latest.current) setAdding(false);
    }
  };
  // «Cámbialo»: the same wish corrected («solo películas»), each correction on top of the ones before.
  const refine = async (words) => {
    const change = words.trim();
    if (!found || busy || adding || !change) return;
    setBusy(true);
    const mine = ++latest.current;
    const changes = [...(found.changes || []).filter((one) => one !== change), change].slice(-6);
    try {
      const answer = await find(found.asked, null, changes.join("; "));
      if (mine !== latest.current) return;
      if (answer.results?.length) setFound({ asked: found.asked, by: answer.by, results: answer.results, changes, remember: false });
      else toast(t("tv.find.none"));
    } catch (error) {
      if (mine === latest.current) toast(error.message);
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  };
  const clear = () => {
    latest.current += 1;
    setQuery("");
    setFound(null);
    setBusy(false);
    setAdding(false);
  };
  return { query, setQuery, busy, adding, found, recent, run, reopen, more, refine, clear };
}

function Result({ item, onPick }) {
  const facts = [item.kind === "film" ? t("tv.info.film") : null, years(item), ...(item.genres || []).slice(0, 2)].filter(Boolean);
  return html`<button type="button" class="tv-result" ...${cardAttrs(item.design)} onClick=${() => onPick(item)}>
    <${Poster} src=${item.poster} name=${item.title} />
    <span class="tv-result-text">
      <b>${item.title}</b>
      <small>${facts.join(" · ")}</small>
      <span class="tv-result-meta">
        <${Imdb} imdb=${item.imdb} />
        ${item.app && html`<span class="tv-result-app"><${AppMark} app=${item.app} size="xs" />${appLabel(item.app)}</span>`}
        ${item.watched && html`<span class="tag accent">${t("tv.find.watching")}</span>`}
        ${!item.watched && (store.wanted || []).some((saved) => saved.key === item.key) && html`<span class="tag">${t("tv.list.in")}</span>`}
      </span>
      ${item.reason && html`<small class="tv-result-reason">${item.reason}</small>`}
    </span>
    <${Icon} name="chevron" />
  </button>`;
}

const CHANGES = ["film", "series", "short", "new", "light"];

/** Correct a search without writing it again: a tap or a few words. */
function Refine({ changes = [], onRefine }) {
  const [text, setText] = useState("");
  return html`<form class="tv-refine" onSubmit=${(event) => {
      event.preventDefault();
      onRefine(text);
    }}>
    <div class="chips">
      ${CHANGES.map((key) => t(`tv.find.change.${key}`)).map((words) => html`<button type="button" class=${`chip${changes.includes(words) ? " on" : ""}`} aria-pressed=${String(changes.includes(words))} disabled=${changes.includes(words)} onClick=${() => onRefine(words)}>${words}</button>`)}
    </div>
    <label class="tv-field"><${Icon} name="sparkles" /><input type="text" maxlength="120" enterkeyhint="search" autocomplete="off" value=${text}
      placeholder=${t("tv.find.change")} aria-label=${t("tv.find.change")} onInput=${(event) => setText(event.target.value)} /></label>
  </form>`;
}

/** The search box, a few ideas to start from, and what came back. */
export function Finder({ finder, onPick, onEsports }) {
  const smart = !!store.assistant?.enabled;
  const { query, setQuery, busy, adding, found, recent, run, reopen, more, refine, clear } = finder;
  const last = (store.watched || []).find((show) => show.series !== false);
  const ideas = smart
    ? [t("tv.find.idea.recommend"), t("tv.find.idea.short"), last ? t("tv.find.idea.like", { name: last.name }) : null, t("tv.find.idea.new")].filter(Boolean)
    : [];
  return html`<form
      class="tv-find"
      role="search"
      onSubmit=${(event) => {
        event.preventDefault();
        event.target.querySelector("input")?.blur();
        run();
      }}
    >
      <label class=${`tv-field${smart ? " ai" : ""}`}>
        <${Icon} name=${smart ? "sparkles" : "search"} />
        <input
          type="search"
          value=${query}
          placeholder=${t(smart ? "tv.find.placeholder" : "tv.find.placeholder_plain")}
          aria-label=${t("tv.find.go")}
          enterkeyhint="search"
          autocomplete="off"
          maxlength="200"
          onInput=${(event) => setQuery(event.target.value)}
        />
        ${(query || found) && html`<button type="button" class="tv-field-clear" aria-label=${t("tv.find.clear")} title=${t("tv.find.clear")} onClick=${clear}><${Icon} name="x" /></button>`}
      </label>
      <button type="submit" class="round tv-find-go" aria-label=${t("tv.find.go")} title=${t("tv.find.go")} disabled=${busy || !query.trim()}>
        <${Icon} name="search" />
      </button>
    </form>
    ${onEsports && query.trim() && html`<div class="chips">
      <button type="button" class="chip" onClick=${() => onEsports(query.trim())}><${Icon} name="gamepad" />${t("esports.find.in_games")}</button>
    </div>`}
    ${!found && !busy && ideas.length > 0 && html`<div class="chips tv-ideas">${ideas.map((idea) => html`<button type="button" class="chip" onClick=${() => run(idea, false)}>${idea}</button>`)}</div>`}
    ${!found &&
    !busy &&
    recent.length > 0 &&
    html`<div class="chips tv-recent" aria-label=${t("tv.find.recent")}>
      ${recent.map((entry) => html`<button type="button" class="chip quiet" title=${entry.text} onClick=${() => reopen(entry)}><${Icon} name="clock" /><span>${entry.text}</span></button>`)}
    </div>`}
    ${!found && !busy && html`<p class="hint tv-find-hint">${t(smart ? "tv.find.hint" : "tv.find.hint_plain")}</p>${smart && html`<${Howto} topic="find" />`}`}
    ${busy &&
    html`<div class="tv-results waiting" aria-busy="true" aria-label=${t(smart ? "tv.find.thinking" : "tv.find.busy")}>
      <small class="tv-find-status"><${Icon} name=${smart ? "sparkles" : "search"} />${t(smart ? "tv.find.thinking" : "tv.find.busy")}</small>
      ${[0, 1, 2].map(() => html`<div class="tv-result ghost"><span class="tv-poster"></span><span class="tv-result-text"><i></i><i></i><i></i></span></div>`)}
    </div>`}
    ${found && !busy && found.results.length === 0 && html`<p class="hint tv-find-hint">${t("tv.find.none")}</p>`}
    ${found &&
    !busy &&
    found.results.length > 0 &&
    html`<div class="tv-results">
      ${smart && found.by === "ai" && html`<${Refine} key=${found.asked + (found.changes || []).length} changes=${found.changes} onRefine=${refine} />`}
      ${found.results.map((item) => html`<${Result} key=${item.key} item=${item} onPick=${onPick} />`)}
      ${adding && [0, 1].map(() => html`<div class="tv-result ghost"><span class="tv-poster"></span><span class="tv-result-text"><i></i><i></i><i></i></span></div>`)}
      <div class="tv-results-more">
        ${!found.done &&
        html`<button type="button" class="btn small" disabled=${adding} onClick=${more}>
          <${Icon} name=${smart ? "sparkles" : "search"} /><span>${t(adding ? "tv.find.more_busy" : "tv.find.more")}</span>
        </button>`}
        ${smart && !adding && html`<button type="button" class="chip quiet" onClick=${() => askForView(t("made.from_titles", { titles: found.results.slice(0, 6).map((item) => item.title).join(", ") }))}><${Icon} name="grid" />${t("made.make")}</button>`}
        ${found.kept && !adding && html`<button type="button" class="chip quiet" onClick=${() => run(found.asked)}><${Icon} name="refresh" />${t("tv.find.again")}</button>`}
      </div>
      <small class="tv-credits">${t(found.by === "ai" ? "tv.find.by_ai" : "tv.info.credits")}</small>
    </div>`}`;
}

// ---- one series' card ----------------------------------------------------------------------

/** How far they are in a series watched here, and the episode that follows (or when it comes). */
function Progress({ progress }) {
  const next = progress.next;
  const pct = progress.total ? Math.min(100, (progress.seen / progress.total) * 100) : 0;
  return html`<div class="tv-info-progress">
    <span class="track"><i style=${{ width: `${pct}%` }}></i></span>
    <small>
      <span>${t("tv.info.at", { seen: progress.seen, total: progress.total })}</span>
      <span>${progress.left > 0 ? t(progress.left === 1 ? "tv.info.left_one" : "tv.info.left", { n: progress.left }) : t("tv.info.up_to_date")}</span>
    </small>
    ${progress.fresh > 0 && html`<span class="tag accent">${t(progress.fresh === 1 ? "tv.info.fresh_one" : "tv.info.fresh", { n: progress.fresh })}</span>`}
    ${next && html`<${Upcoming} episode=${next} label=${t(isOut(next) ? "tv.info.next" : "tv.info.coming")} />`}
  </div>`;
}

/** "Siguiente · T1 · E11 · A Powerful Mage", or the day an episode still to come airs. */
function Upcoming({ episode, label }) {
  const parts = [episodeAt(episode.season, episode.number), isOut(episode) ? episode.name : episode.aired ? shortDay(episode.aired) : episode.name].filter(Boolean);
  return html`<p class="tv-info-next"><${Icon} name=${isOut(episode) ? "play" : "clock"} /><span><b>${label}</b> ${parts.join(" · ")}</span></p>`;
}

/** A series' episodes, one season at a time, asked for when the list is opened. */
function Episodes({ appliance, info, watched }) {
  const seasons = info.season_list || [];
  const [open, setOpen] = useState(false);
  const [season, setSeason] = useState(() => (seasons.some((item) => item.season === watched?.season) ? watched.season : seasons[0]?.season));
  const [lists, setLists] = useState({}); // season -> its episodes, or "failed"
  useEffect(() => {
    if (!open || season == null || lists[season]) return undefined;
    let alive = true;
    post(`api/tv/${encodeURIComponent(appliance.id)}/episodes`, { catalog: info.catalog, season })
      .then((answer) => alive && setLists((kept) => ({ ...kept, [season]: answer.episodes || [] })))
      .catch(() => alive && setLists((kept) => ({ ...kept, [season]: "failed" })));
    return () => {
      alive = false;
    };
  }, [open, season]);
  if (!seasons.length) return null;
  const list = lists[season];
  const mark = (episode) => {
    if (watched?.season == null || watched.episode == null) return "";
    const before = episode.season < watched.season || (episode.season === watched.season && episode.number < watched.episode);
    if (before) return "seen";
    return episode.season === watched.season && episode.number === watched.episode ? (watched.finished ? "seen" : "now") : "";
  };
  return html`<div class="tv-episodes">
    <button type="button" class="chip quiet" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
      <${Icon} name="layers" />${t("tv.info.episodes", { n: info.episodes })}<${Icon} name=${open ? "up" : "down"} />
    </button>
    ${open &&
    seasons.length > 1 &&
    html`<div class="chips tv-seasons">
      ${seasons.map((item) => html`<button type="button" class="chip small" aria-pressed=${String(item.season === season)} onClick=${() => setSeason(item.season)}>${t("tv.info.season_n", { n: item.season })}</button>`)}
    </div>`}
    ${open && !list && html`<small class="tv-find-status"><${Icon} name="search" />${t("tv.info.loading_episodes")}</small>`}
    ${open && list === "failed" && html`<small class="hint">${t("tv.info.no_episodes")}</small>`}
    ${open &&
    Array.isArray(list) &&
    html`<ol class="tv-episode-list">
      ${list.map(
        (episode) => html`<li class=${`${mark(episode)}${isOut(episode) ? "" : " to-come"}`}>
          <span class="n">${episode.number}</span>
          <span class="name">${episode.name || t("tv.episode", { n: episode.number })}</span>
          ${mark(episode) === "seen"
            ? html`<${Icon} name="check" />`
            : mark(episode) === "now"
              ? html`<span class="tag accent">${t("tv.info.here")}</span>`
              : episode.aired && html`<small>${shortDay(episode.aired)}</small>`}
        </li>`,
      )}
    </ol>`}
  </div>`;
}

/**
 * The card of a series: `target` is what the person pointed at, one of
 * { result } (a search result), { show } (a card of «Seguir viendo») or { name, app } (what plays).
 */
export function ShowInfo({ appliance, here, target, canSearch, onBack, onStarted }) {
  const seed = target.result || null;
  const [info, setInfo] = useState(seed);
  const [loading, setLoading] = useState(seed ? !!seed.catalog : target.show?.series !== false);
  const [starting, setStarting] = useState(null);
  const [saving, setSaving] = useState(false);
  const [following, setFollowing] = useState(false);
  // The episode that was news when the card opened: opening it settles it (the server does), so it is kept here.
  const [news] = useState(() => {
    const followed = trackedOf(seed?.catalog || target.show?.catalog);
    return followed?.fresh ? followed.latest : null;
  });
  const id = encodeURIComponent(appliance.id);

  useEffect(() => {
    let alive = true;
    // A card of an app that does not name its series (target.show.series === false) has nothing to look up.
    const shown = target.show;
    const ask = seed ? (seed.catalog ? { catalog: seed.catalog } : null) : shown ? (shown.series === false ? null : { show: shown.id }) : { name: target.name };
    if (!ask) return undefined;
    post(`api/tv/${id}/info`, { ...ask, lang: effectiveLang() })
      .then((answer) => {
        if (!alive) return;
        // The search's own words (its title in Spain, why it was picked) stay; the card adds the rest.
        if (answer.info) setInfo({ ...answer.info, ...(seed ? { title: seed.title, reason: seed.reason, app: seed.app, app_source: seed.app_source, synopsis: answer.info.synopsis || seed.synopsis } : {}) });
      })
      .catch((error) => alive && !seed && toast(error.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  const shown = info || { title: target.show?.name || target.name, app: target.show?.app || target.app, poster: target.show?.art || target.show?.poster };
  const watched = (store.watched || []).find((show) => show.id === (info?.watched || target.show?.id));
  const start = async (body, what) => {
    if (starting) return;
    setStarting(what);
    try {
      const done = await post(`api/tv/${id}/start`, body);
      sayIfTvAsleep(done, body.app);
      if (done.tv_on !== false && body.mode === "search") toast(t(done.typed ? "tv.info.searched" : "tv.info.search_untyped", { name: body.name }));
      onStarted();
    } catch (error) {
      toast(error.message);
    } finally {
      setStarting(null);
    }
  };
  const forget = () =>
    post(`api/tv/watched/${encodeURIComponent(watched.id)}`, undefined, "DELETE")
      .then(onBack)
      .catch((error) => toast(error.message));
  // «Mi lista»: a title not started yet can be saved for another day, and taken off again.
  const listKey = info?.catalog ? `c${info.catalog}` : seed?.key;
  const saved = (store.wanted || []).find((item) => item.key === listKey);
  const keep = async () => {
    if (saving) return;
    setSaving(true);
    try {
      if (saved) await post(`api/tv/wanted/${encodeURIComponent(saved.key)}`, undefined, "DELETE");
      else await post("api/tv/wanted", { title: shown.title, name: info?.name || shown.title, catalog: info?.catalog || null, year: shown.year || null, kind: shown.kind || "series", app: shown.app || null });
    } catch (error) {
      toast(error.message);
    } finally {
      setSaving(false);
    }
  };
  // Following a series: a green dot on it wherever it shows when a new episode comes out (watching.py).
  const followed = trackedOf(info?.catalog);
  // A series that ended has nothing more to tell about (one followed already can still be let go).
  const canFollow = !!info?.catalog && shown.kind !== "film" && (shown.status !== "Ended" || !!followed);
  const follow = async () => {
    if (following) return;
    setFollowing(true);
    try {
      if (followed) await post(`api/tv/tracked/${encodeURIComponent(followed.key)}`, undefined, "DELETE");
      else {
        await post("api/tv/tracked", { catalog: info.catalog, title: shown.title, app: shown.app || null });
        toast(t("tv.track.on"));
      }
    } catch (error) {
      toast(error.message);
    } finally {
      setFollowing(false);
    }
  };
  const facts = [
    shown.kind === "film" ? t("tv.info.film") : null,
    years(shown),
    shown.seasons ? t(shown.seasons === 1 ? "tv.info.season" : "tv.info.seasons", { n: shown.seasons }) : null,
    shown.runtime ? t("tv.info.minutes", { n: shown.runtime }) : null,
    shown.status === "Ended" ? t("tv.info.ended") : shown.status === "Running" ? t("tv.info.running") : null,
  ].filter(Boolean);
  const left = watched && [watched.season != null ? t("tv.season", { n: watched.season }) : null, watched.episode != null ? t("tv.episode", { n: watched.episode }) : null].filter(Boolean).join(" · ");
  const searchName = info?.name || shown.title;
  const link = localLink(watched?.app || shown.app, watched);
  // Crunchyroll can be told which series to start; the other apps just open (the server knows: direct.py).
  const startsAlone = shown.kind !== "film" && /^crunchyroll$/i.test(shown.app || "");
  return html`<div class="tv-info">
    <button type="button" class="chip quiet tv-info-back" onClick=${onBack}><${Icon} name="left" />${t("tv.info.back")}</button>
    <div class="tv-info-head">
      <${Poster} src=${shown.poster} name=${shown.title} size="l" />
      <div class="tv-info-text">
        <b>${shown.title}</b>
        ${info?.name && info.name.toLowerCase() !== String(shown.title).toLowerCase() && html`<small>${info.name}</small>`}
        ${facts.length > 0 && html`<small>${facts.join(" · ")}</small>`}
        ${shown.genres?.length > 0 && html`<span class="tv-info-tags">${shown.genres.map((genre) => html`<span class="tag">${genre}</span>`)}</span>`}
        <${Imdb} imdb=${shown.imdb} link withVotes />
        ${loading && html`<small class="tv-find-status"><${Icon} name="search" />${t("tv.info.loading")}</small>`}
      </div>
    </div>
    ${news &&
    html`<p class="tv-info-new"><${FreshDot} /><span><b>${t("tv.tracked.new")}</b> ${[episodeAt(news.season, news.episode), news.name].filter(Boolean).join(" · ")}</span></p>`}
    ${shown.reason && html`<p class="tv-info-reason"><${Icon} name="sparkles" /><span>${shown.reason}</span></p>`}
    ${watched && info?.progress && html`<${Progress} progress=${info.progress} />`}
    ${!(watched && info?.progress?.next) && info?.upcoming && html`<${Upcoming} episode=${info.upcoming} label=${t("tv.info.coming")} />`}
    ${shown.synopsis && html`<p class="tv-info-synopsis">${shown.synopsis}</p>`}
    ${!loading && !info && target.show?.series !== false && html`<p class="hint">${t("tv.info.none")}</p>`}
    <div class="tv-info-actions">
      ${here && (link
        ? html`<a class="btn primary" href=${link} target="_blank" rel="noopener noreferrer">
            <${Icon} name="external" /><span>${watched?.device_url ? t("player.local") : appLabel(watched?.app || shown.app)}</span>
          </a>`
        : html`<small class="hint">${t("player.no_link")}</small>`)}
      ${!here && watched &&
      html`<button type="button" class="btn primary" disabled=${!!starting} onClick=${() => start({ show: watched.id }, "resume")}>
        <${Icon} name="play" /><span>${left ? t("tv.info.resume_at", { where: left }) : t("tv.info.resume")}</span>
      </button>`}
      ${!here && canSearch &&
      html`<button type="button" class=${`btn${watched ? "" : " primary"}`} disabled=${!!starting} onClick=${() => start({ mode: "search", name: searchName }, "search")}>
        <${Icon} name="search" /><span>${t(starting === "search" ? "tv.opening_box" : "tv.info.search")}</span>
      </button>`}
      ${!here && shown.app &&
      !watched &&
      html`<button type="button" class="btn" disabled=${!!starting} onClick=${() => start({ mode: "app", app: shown.app, name: searchName, kind: shown.kind || "series" }, "app")}>
        <${AppMark} app=${shown.app} size="xs" /><span>${t(starting === "app" ? "tv.opening_box" : startsAlone ? "tv.info.play_in" : "tv.info.open", { app: appLabel(shown.app) })}</span>
      </button>`}
    </div>
    ${shown.app && shown.app_source === "ai" && !watched && html`<small class="hint">${t("tv.info.guess", { app: appLabel(shown.app) })}</small>`}
    ${!loading &&
    ((!watched && (listKey || shown.title)) || canFollow) &&
    html`<div class="chips tv-info-lists">
      ${!watched &&
      (listKey || shown.title) &&
      html`<button type="button" class=${`chip tv-info-keep${saved ? " on" : ""}`} aria-pressed=${String(!!saved)} disabled=${saving} onClick=${keep}>
        <${Icon} name=${saved ? "check" : "plus"} />${t(saved ? "tv.list.saved" : "tv.list.save")}
      </button>`}
      ${canFollow &&
      html`<button
        type="button"
        class=${`chip tv-info-track${followed ? " on" : ""}`}
        aria-pressed=${String(!!followed)}
        title=${followed ? t("tv.track.off_label") : t("tv.track")}
        disabled=${following}
        onClick=${follow}
      >
        <${Icon} name="bell" />${followed ? t("tv.tracked") : t("tv.track")}
      </button>`}
    </div>`}
    ${info?.catalog && html`<${Episodes} appliance=${appliance} info=${info} watched=${watched} />`}
    ${watched &&
    html`<button type="button" class="chip quiet tv-info-forget" onClick=${forget}><${Icon} name="x" />${t("tv.info.forget")}</button>`}
    ${info?.catalog && html`<small class="tv-credits">${t("tv.info.credits")}</small>`}
  </div>`;
}
