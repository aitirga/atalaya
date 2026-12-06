// The TV block's «Buscar» tab and the card of a series: ask for a title or a wish, get a few
// titles with their poster, IMDb score and the app to open, and start one. The server asks
// the assistant's model and public catalogs (guide.py); the page only shows what comes back.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, store, toast } from "../store.js";
import { AppMark, appLabel } from "./tv-brands.js";

const LONG_PRESS_MS = 480;
const MOVED_PX = 9;

/**
 * Props that call `onLong` when the element is held (or right-clicked), and swallow the
 * click that follows: a tap does one thing and a hold shows the card.
 */
export function useLongPress(onLong) {
  const held = useRef({ timer: null, fired: false, x: 0, y: 0 });
  const cancel = () => {
    clearTimeout(held.current.timer);
    held.current.timer = null;
  };
  useEffect(() => cancel, []);
  if (!onLong) return {};
  return {
    onPointerDown: (event) => {
      if (event.button) return;
      cancel();
      held.current = { ...held.current, fired: false, x: event.clientX, y: event.clientY };
      held.current.timer = setTimeout(() => {
        held.current.fired = true;
        navigator.vibrate?.(12);
        onLong();
      }, LONG_PRESS_MS);
    },
    onPointerMove: (event) => {
      if (Math.hypot(event.clientX - held.current.x, event.clientY - held.current.y) > MOVED_PX) cancel();
    },
    onPointerUp: cancel,
    onPointerLeave: cancel,
    onPointerCancel: cancel,
    onContextMenu: (event) => {
      event.preventDefault();
      cancel();
      if (!held.current.fired) onLong();
      held.current.fired = true;
    },
    onClickCapture: (event) => {
      if (!held.current.fired) return;
      held.current.fired = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}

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

const years = (item) => (item.year ? (item.ended && item.ended !== item.year ? `${item.year}–${item.ended}` : String(item.year)) : "");

// ---- the search ------------------------------------------------------------------------

/** The search of one TV: what was asked, what came back. Kept by the sheet, so changing tab loses nothing. */
export function useFinder(appliance) {
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState(null); // { asked, by, results }
  const latest = useRef(0);
  const run = async (asked) => {
    const text = (asked ?? query).trim();
    if (!text) return;
    setQuery(text);
    setBusy(true);
    const mine = ++latest.current;
    try {
      const answer = await post(`api/tv/${encodeURIComponent(appliance.id)}/find`, { query: text, lang: effectiveLang() });
      if (mine === latest.current) setFound({ asked: text, by: answer.by, results: answer.results || [] });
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
  };
  return { query, setQuery, busy, found, run, clear };
}

function Result({ item, onPick }) {
  const facts = [item.kind === "film" ? t("tv.info.film") : null, years(item), ...(item.genres || []).slice(0, 2)].filter(Boolean);
  return html`<button type="button" class="tv-result" onClick=${() => onPick(item)}>
    <${Poster} src=${item.poster} name=${item.title} />
    <span class="tv-result-text">
      <b>${item.title}</b>
      <small>${facts.join(" · ")}</small>
      <span class="tv-result-meta">
        <${Imdb} imdb=${item.imdb} />
        ${item.app && html`<span class="tv-result-app"><${AppMark} app=${item.app} size="xs" />${appLabel(item.app)}</span>`}
        ${item.watched && html`<span class="tag accent">${t("tv.find.watching")}</span>`}
      </span>
      ${item.reason && html`<small class="tv-result-reason">${item.reason}</small>`}
    </span>
    <${Icon} name="chevron" />
  </button>`;
}

/** The search box, a few ideas to start from, and what came back. */
export function Finder({ finder, onPick }) {
  const smart = !!store.assistant?.enabled;
  const { query, setQuery, busy, found, run, clear } = finder;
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
    ${!found && !busy && ideas.length > 0 && html`<div class="chips tv-ideas">${ideas.map((idea) => html`<button type="button" class="chip" onClick=${() => run(idea)}>${idea}</button>`)}</div>`}
    ${!found && !busy && html`<p class="hint tv-find-hint">${t(smart ? "tv.find.hint" : "tv.find.hint_plain")}</p>`}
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
      ${found.results.map((item) => html`<${Result} key=${item.key} item=${item} onPick=${onPick} />`)}
      <small class="tv-credits">${t(found.by === "ai" ? "tv.find.by_ai" : "tv.info.credits")}</small>
    </div>`}`;
}

// ---- one series' card ----------------------------------------------------------------------

/**
 * The card of a series: `target` is what the person pointed at, one of
 * { result } (a search result), { show } (a card of «Seguir viendo») or { name, app } (what plays).
 */
export function ShowInfo({ appliance, target, canSearch, onBack, onStarted }) {
  const seed = target.result || null;
  const [info, setInfo] = useState(seed);
  const [loading, setLoading] = useState(seed ? !!seed.catalog : target.show?.series !== false);
  const [starting, setStarting] = useState(null);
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
      if (body.mode === "search") toast(t(done.typed ? "tv.info.searched" : "tv.info.search_untyped", { name: body.name }));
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
  const facts = [
    shown.kind === "film" ? t("tv.info.film") : null,
    years(shown),
    shown.seasons ? t(shown.seasons === 1 ? "tv.info.season" : "tv.info.seasons", { n: shown.seasons }) : null,
    shown.runtime ? t("tv.info.minutes", { n: shown.runtime }) : null,
    shown.status === "Ended" ? t("tv.info.ended") : shown.status === "Running" ? t("tv.info.running") : null,
  ].filter(Boolean);
  const left = watched && [watched.season != null ? t("tv.season", { n: watched.season }) : null, watched.episode != null ? t("tv.episode", { n: watched.episode }) : null].filter(Boolean).join(" · ");
  const searchName = info?.name || shown.title;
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
    ${shown.reason && html`<p class="tv-info-reason"><${Icon} name="sparkles" /><span>${shown.reason}</span></p>`}
    ${shown.synopsis && html`<p class="tv-info-synopsis">${shown.synopsis}</p>`}
    ${!loading && !info && target.show?.series !== false && html`<p class="hint">${t("tv.info.none")}</p>`}
    <div class="tv-info-actions">
      ${watched &&
      html`<button type="button" class="btn primary" disabled=${!!starting} onClick=${() => start({ show: watched.id }, "resume")}>
        <${Icon} name="play" /><span>${left ? t("tv.info.resume_at", { where: left }) : t("tv.info.resume")}</span>
      </button>`}
      ${canSearch &&
      html`<button type="button" class=${`btn${watched ? "" : " primary"}`} disabled=${!!starting} onClick=${() => start({ mode: "search", name: searchName }, "search")}>
        <${Icon} name="search" /><span>${t(starting === "search" ? "tv.opening_box" : "tv.info.search")}</span>
      </button>`}
      ${shown.app &&
      !watched &&
      html`<button type="button" class="btn" disabled=${!!starting} onClick=${() => start({ mode: "app", app: shown.app }, "app")}>
        <${AppMark} app=${shown.app} size="xs" /><span>${t("tv.info.open", { app: appLabel(shown.app) })}</span>
      </button>`}
    </div>
    ${shown.app && shown.app_source === "ai" && !watched && html`<small class="hint">${t("tv.info.guess", { app: appLabel(shown.app) })}</small>`}
    ${watched &&
    html`<button type="button" class="chip quiet tv-info-forget" onClick=${forget}><${Icon} name="x" />${t("tv.info.forget")}</button>`}
    ${info?.catalog && html`<small class="tv-credits">${t("tv.info.credits")}</small>`}
  </div>`;
}
