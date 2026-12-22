// Search is local until the user explicitly requests a channel check or a web search.
import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { dayLabel, hourLabel, localDay, shortDate } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { store } from "../store.js";
import "../strings-creators.js";

export const gameName = (key) => ["lol", "chess", "sc2"].includes(key)
  ? t(`esports.game.${key}`)
  : store.esports.all_games.find((g) => g.key === key)?.name || key;

const label = (id) => t(`esports.find.${id}`);
const known = ["invalid_name", "invalid_channel", "unverified", "busy", "not_found", "expired", "catalog_full", "too_many", "last_game", "save_failed", "limit_reached"];
const failure = (error) => label(known.includes(error.message) ? error.message : "unavailable");

function GameRow({ game, following, onSelect, onFollow, disabled }) {
  const sources = [game.youtube.length && "YouTube", game.twitch.length && "Twitch", game.schedule && "PandaScore"].filter(Boolean);
  return html`<div class="es-hit">
    <button class="es-pick" type="button" disabled=${!following || disabled} onClick=${() => onSelect(game.key)}>
      <b>${game.key === "chess" ? gameName(game.key) : game.name}${following && html`<${Icon} name="chevron" />`}</b>
      <small>${sources.join(" · ")}</small>
    </button>
    <button type="button" class=${following ? "chip small" : "btn small"} disabled=${disabled}
      aria-label=${label(following ? "stop" : "follow") + " " + gameName(game.key)}
      onClick=${() => onFollow({ key: game.key, follow: !following })}>
      ${label(following ? "stop" : "follow")}
    </button>
  </div>`;
}

function Hit({ item, onOpen, onSelect, onMatch }) {
  const match = item.kind === "match" && store.esports.briefs[item.game]?.matches?.find((row) => row.id === item.id);
  const pick = () => {
    if (match) return onMatch(item.game, match);
    return item.url ? onOpen(item.url) : onSelect(item.game);
  };
  const at = item.start * 1000;
  const when = at ? `${dayLabel(at, Date.now())} · ${hourLabel(at)}` : item.date && shortDate(localDay(item.date));
  return html`<button class="es-hit es-result" type="button" onClick=${pick}>
    <span class="es-pick"><b>${item.title}</b><small>${[gameName(item.game), label(item.kind), item.event, when].filter(Boolean).join(" · ")}</small></span>
    <${Icon} name=${item.url ? "play" : match ? "search" : "chevron"} />
  </button>`;
}

/** Where a game's championships can be watched, each channel with what it is and its language. */
export function SourceList({ sources }) {
  return html`<ul class="es-sources">
    ${sources.map((s) => html`<li key=${s.url}><a href=${s.url} target="_blank" rel="noopener noreferrer">
      ${s.language ? html`<span class="tn-lang">${s.language.toUpperCase()}</span>` : html`<${Icon} name="antenna" />`}
      <span><b>${s.label}</b><small>${[s.role && t(`esports.src.${s.role}`), new URL(s.url).hostname.replace(/^www\./, "")].filter(Boolean).join(" · ")}</small></span>
      <${Icon} name="external" /></a></li>`)}
  </ul>`;
}

/** `onChannels(q)`, when given, hands the search over to the channels each person follows (views/creators.js). */
export function EsportsSearch({ ContentResults, SearchIdeas, canWatch, esports, onClose, onSelect, onOpen, onMatch, onChannels, initialQuery }) {
  const [text, setText] = useState(initialQuery.slice(0, 100));
  const [channel, setChannel] = useState("");
  const [found, setFound] = useState(null);
  const updated = esports.at;
  const selection = esports.games.map((g) => g.key).join("|");
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState("");
  const [asked, setAsked] = useState(""); // a follow-up tapped: the AI is asked at once
  const [error, setError] = useState("");
  const query = text.trim();
  const following = new Set(esports.games.map((g) => g.key));
  const game = (key) => esports.all_games.find((g) => g.key === key);
  useEffect(() => {
    if (!query) return;
    let active = true;
    const timer = setTimeout(() => {
      getJson(`api/esports/search?q=${encodeURIComponent(query)}`)
        .then((result) => active && setFound({ ...result, query }))
        .catch(() => active && setFound({ query, failed: true }));
    }, 180);
    return () => { active = false; clearTimeout(timer); };
  }, [query, esports.spoilers, updated, selection]);
  const edit = (value) => {
    if (value.trim() !== query) setChannel("");
    setText(value);
    setPreview(null);
    setError("");
  };
  const discover = async (manual) => {
    setError("");
    setPreview(null);
    setBusy(manual ? "checking" : "asking");
    try {
      setPreview(await post("api/esports/discover", manual ? { query, channel } : { query }));
    } catch (e) {
      setError(failure(e));
    } finally { setBusy(""); }
  };
  const follow = async (selection) => {
    setBusy("saving");
    setError("");
    try {
      const { key, ...state } = await post("api/esports/follow", selection);
      store.esports = state;
      if (selection.follow) onSelect(key);
      else setPreview(null);
    } catch (e) {
      setError(failure(e));
    } finally { setBusy(""); }
  };
  const row = (g) => g && html`<${GameRow} key=${g.key} game=${g} following=${following.has(g.key)} onFollow=${follow} onSelect=${onSelect} disabled=${!!busy} />`;
  const result = query ? (found?.query === query ? found : null) : { games: esports.all_games, items: [] };
  const exact = result?.games?.some((g) => [g.name, g.key, gameName(g.key)].some((s) => s.toLowerCase() === query.toLowerCase()));
  const cards = !!onChannels && query.length >= 2;
  const playable = (item) => item.kind === "live" || item.kind === "past";
  return html`<${Sheet} className="es-search-panel" title=${label("title")} label=${label("title")} onClose=${onClose}>
    <div class="es-finder">
      <label class="tv-field">
        <${Icon} name="search" />
        <input type="search" form="content-search" enterkeyhint="search" value=${text} maxlength="100" placeholder=${label("hint")} aria-label=${label("hint")} autocomplete="off" disabled=${!!busy} onInput=${(e) => edit(e.target.value)} />
        ${text && html`<button type="button" class="tv-field-clear" aria-label=${label("clear")} disabled=${!!busy} onClick=${() => edit("")}><${Icon} name="x" /></button>`}
      </label>
      ${!query && onChannels && html`<${SearchIdeas} onPick=${edit} />`}
      ${cards && html`<${ContentResults} key=${query} query=${query} esports canWatch=${canWatch} auto=${asked === query}
        onAsk=${(next) => { setAsked(next.slice(0, 100).trim()); edit(next.slice(0, 100)); }}
        media=${result?.items?.filter(playable)} onPlay=${(item) => onOpen(item.url)} />`}
      <small class="hint" role="status">${!result ? label("looking") : result.failed ? label("unavailable") : !query ? label("catalog") :
        result.games.length || result.items.length ? label("local") : label("empty")}</small>
      ${error && html`<small class="es-error" role="alert">${error}</small>`}
      ${result?.games?.map((g) => row(game(g.key)))}
      ${result?.items?.filter((item) => !cards || !playable(item)).map((item) => html`<${Hit} item=${item} onMatch=${onMatch} onOpen=${onOpen} onSelect=${onSelect} />`)}
      ${query.length >= 2 && !exact && !esports.demo && html`<details class="cr-game"><summary>${label("new")}</summary><section class="es-discover">
        ${esports.smart && html`<button class="chip" type="button" disabled=${!!busy} onClick=${() => discover(false)}><${Icon} name="sparkles" />${label("ai")}</button>`}
        <small class="hint">${label("manual")}</small>
        <form class="es-link" onSubmit=${(e) => { e.preventDefault(); if (!busy && channel.trim()) discover(true); }}>
          <label class="tv-field"><input value=${channel} disabled=${!!busy} maxlength="180" aria-label=${label("channel")} placeholder="@YouTube · twitch.tv/…" autocomplete="off" onInput=${(e) => { setChannel(e.target.value); setPreview(null); setError(""); }} /></label>
          <button type="submit" class="btn small" disabled=${!!busy || !channel.trim()}>${label("check")}</button>
        </form>
        ${busy && html`<small class="hint" role="status">${label(busy)}</small>`}
        ${preview?.existing && row(game(preview.existing))}
        ${preview?.proposal && html`<b>${preview.name}</b>
          <${SourceList} sources=${preview.sources} />
          <small class="hint">${label("review")}</small>
          <button type="button" class="btn" disabled=${!!busy} onClick=${() => follow({ proposal: preview.proposal, follow: true })}>${label("add")}</button>`}
      </section></details>`}
      ${onChannels && query.length >= 2 && html`<button type="button" class="cr-check" disabled=${!!busy} onClick=${() => onChannels(query)}>
        <${Icon} name="user" /><span><b>${t("esports.find.channels", { q: query })}</b><small>${t("creators.add.hint")}</small></span><${Icon} name="chevron" />
      </button>`}
    </div>
  <//>`;
}
