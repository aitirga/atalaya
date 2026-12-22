// «Juegos que sigo»: every game of the catalogue (esports.py's own and the ones found on the web,
// esports_catalog.py) with a switch each, and the order of the tabs of «Esports», the house's. A change shows
// at once and is saved after (PUT api/esports/prefs, which keeps the order); when it cannot be saved the tabs go
// back and a toast says why. Each game says whether it is on now or plays today. A game that is not in the list
// is looked for and added by the search (esports-search.js), not here.

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { arranged, glanceOf, monogram, moved, platforms, toggled, wantsFilter } from "../esports-games.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { refresh, store, toast } from "../store.js";
import "../strings-esports.js";
import { SourceList, gameName } from "./esports-search.js";

let wanted = null; // the games being saved, ahead of the server's answer
let saving = 0;
let queue = Promise.resolve();

/** The keys of the games followed, in the tabs' order: the ones being saved, else the server's. */
export const followedKeys = (esports) => wanted || (esports?.games || []).map((game) => game.key);

const limitOf = (esports) => esports?.limits?.games || 12;

/** Why a change of the games was not made, for its toast. */
function refusal(code, esports) {
  if (code === "too_many") return t("esports.games.full", { n: limitOf(esports) });
  if (code === "last_game") return t("esports.find.last_game");
  return t("esports.find.save_failed");
}

/**
 * Follow `keys`, in this order: the tabs change now and the list is saved after, one save after another so
 * the last one the house made is the one kept. A save that fails leaves what the server has, with a toast.
 */
export function saveGames(keys) {
  wanted = keys;
  saving += 1;
  refresh();
  const send = () =>
    post("api/esports/prefs", { games: keys }, "PUT")
      .then((answer) => {
        store.esports = answer;
      })
      .catch((error) => toast(refusal(error.message, store.esports)));
  queue = queue.then(send).finally(() => {
    saving -= 1;
    if (!saving) wanted = null;
    refresh();
  });
  return queue;
}

/** A game on or off; the house's limits say no with a toast, before anything is sent. */
export function followGame(esports, key, on) {
  const change = toggled(followedKeys(esports), key, on, limitOf(esports));
  if (change.error) {
    toast(refusal(change.error, esports));
    return false;
  }
  saveGames(change.keys);
  return true;
}

/** «En directo · 2 partidos hoy», «Hoy: 1 partido», or where it is watched when it has nothing today. */
function Glance({ game, glance }) {
  const today = glance.today === 1 ? t("esports.games.today.one") : glance.today > 1 ? t("esports.games.today", { n: glance.today }) : null;
  if (glance.live) {
    return html`<small class="es-glance on"><i class="es-dot"></i>${[t("esports.live"), today].filter(Boolean).join(" · ")}</small>`;
  }
  if (today) return html`<small class="es-glance today"><${Icon} name="calendar" />${today}</small>`;
  const where = platforms(game);
  return html`<small class="es-glance">${where.length ? where.join(" · ") : t("esports.games.nothing")}</small>`;
}

/** A game's channels, and a thorough look for more of them: the AI on the web and YouTube's own evidence. */
function Sources({ game }) {
  const [busy, setBusy] = useState(false);
  const name = gameName(game.key);
  const known = (game.library || []).map((one) => ({ url: `https://www.youtube.com/${one.handle}`, label: one.handle.slice(1), language: one.language }));
  const handles = new Set(known.map((one) => one.label.toLowerCase()));
  const sources = [
    ...game.youtube.filter((handle) => !handles.has(handle.slice(1).toLowerCase())).map((handle) => ({ url: `https://www.youtube.com/${handle}`, label: handle.slice(1) })),
    ...known,
    ...game.twitch.map((login) => ({ url: `https://www.twitch.tv/${login}`, label: login })),
  ];
  const find = () => {
    setBusy(true);
    post("api/esports/sources", { game: game.key })
      .then(({ added, ok, ...state }) => {
        store.esports = state;
        toast(!added.length ? t("esports.src.nothing") : t(added.length === 1 ? "esports.src.added.one" : "esports.src.added", { n: added.length }));
      })
      .catch((error) => toast(t(error.message === "busy" ? "esports.find.busy" : /limit|tomorrow|requests/i.test(error.message) ? "esports.find.limit_reached" : "esports.find.unavailable")))
      .finally(() => setBusy(false));
  };
  return html`<div class="es-game-sources" role="group" aria-label=${`${t("esports.src")}: ${name}`}>
    ${sources.length ? html`<${SourceList} sources=${sources} />` : html`<small class="hint">${t("esports.src.none")}</small>`}
    ${!store.esports?.demo && html`<button type="button" class="btn small" disabled=${busy} onClick=${find}><${Icon} name="search" />${t(busy ? "esports.src.finding" : "esports.src.find")}</button>`}
  </div>`;
}

function GameRow({ game, on, glance, first, last, reorder, onToggle, onMove, onOpen }) {
  const name = gameName(game.key);
  const [showing, setShowing] = useState(false);
  return html`<div class=${`row es-game${on ? "" : " dim"}${glance.live ? " live" : ""}`}>
    <span class="row-icon es-mono" aria-hidden="true">${monogram(game.key, name)}</span>
    ${on
      ? html`<button type="button" class="row-main row-text es-open" aria-label=${t("esports.games.open", { name })} onClick=${() => onOpen(game.key)}>
          <b>${name}</b><${Glance} game=${game} glance=${glance} />
        </button>`
      : html`<span class="row-text"><b>${name}</b><${Glance} game=${game} glance=${glance} /></span>`}
    <span class="row-end">
      ${on && html`<button type="button" class="round es-src" aria-expanded=${String(showing)} aria-label=${t("esports.src.open", { name })} title=${t("esports.src")} onClick=${() => setShowing(!showing)}><${Icon} name="antenna" /></button>`}
      ${reorder &&
      html`<span class="sp-mini">
        <button type="button" disabled=${first} aria-label=${t("esports.games.up", { name })} title=${t("esports.games.up", { name })} onClick=${() => onMove(game.key, -1)}><${Icon} name="up" /></button>
        <button type="button" disabled=${last} aria-label=${t("esports.games.down", { name })} title=${t("esports.games.down", { name })} onClick=${() => onMove(game.key, 1)}><${Icon} name="down" /></button>
      </span>`}
      <button type="button" role="switch" class="toggle" aria-checked=${String(on)} aria-label=${t("esports.games.follow", { name })} title=${t("esports.games.follow", { name })} onClick=${() => onToggle(game.key, !on)}></button>
    </span>
  </div>
  ${on && showing && html`<${Sources} game=${game} />`}`;
}

/**
 * The list. `live` is what the page knows live of each game followed (views/esports.js); `onOpen(key)` shows a
 * followed game's tab; `onDiscover(query)` hands a game not in the list to the search, which can add it.
 */
export function GamesSheet({ esports, live = {}, now = Date.now(), onClose, onOpen, onDiscover }) {
  const [query, setQuery] = useState("");
  const [said, setSaid] = useState(""); // what a reorder did, for a screen reader
  const keys = followedKeys(esports);
  const limit = limitOf(esports);
  const all = esports.all_games || [];
  const { followed, rest } = arranged(all, keys, query, (game) => gameName(game.key));
  const glance = (game) => glanceOf(game, keys.includes(game.key) ? esports.briefs?.[game.key] || null : null, live[game.key]?.items, now);
  const full = keys.length >= limit;
  const filtering = !!query.trim();
  const toggle = (key, on) => followGame(esports, key, on);
  const move = (key, step) => {
    const next = moved(keys, key, step);
    if (next === keys) return;
    saveGames(next);
    setSaid(t("esports.games.moved", { name: gameName(key), n: next.indexOf(key) + 1, total: next.length }));
  };
  const open = (key) => {
    onOpen(key);
    onClose();
  };
  const row = (game, index, list) => html`<${GameRow} key=${game.key} game=${game} on=${keys.includes(game.key)} glance=${glance(game)}
    first=${index === 0} last=${index === list.length - 1} reorder=${!filtering && list.length > 1 && keys.includes(game.key)}
    onToggle=${toggle} onMove=${move} onOpen=${open} />`;
  return html`<${Sheet} className="es-games-sheet" title=${t("esports.games.title")} label=${t("esports.games.title")}
    subtitle=${t("esports.games.count", { n: keys.length, max: limit })} onClose=${onClose}>
    ${wantsFilter(all) &&
    html`<label class="tv-field">
      <${Icon} name="search" />
      <input type="search" value=${query} maxlength="60" placeholder=${t("esports.games.filter")} aria-label=${t("esports.games.filter")} autocomplete="off" onInput=${(event) => setQuery(event.target.value)} />
      ${query && html`<button type="button" class="tv-field-clear" aria-label=${t("esports.find.clear")} onClick=${() => setQuery("")}><${Icon} name="x" /></button>`}
    </label>`}
    ${followed.length > 0 &&
    html`<div class="group-title"><span>${t("esports.games.tabs")}</span><span class="count">${keys.length}</span></div>
      <div class="rows card-ish es-game-list">${followed.map(row)}</div>
      ${!filtering && followed.length > 1 && html`<small class="hint es-note">${t("esports.games.order")}</small>`}`}
    ${rest.length > 0 &&
    html`<div class="group-title"><span>${t("esports.games.more")}</span></div>
      ${full && html`<small class="hint warn es-note" role="status">${t("esports.games.full", { n: limit })}</small>`}
      <div class="rows card-ish es-game-list">${rest.map(row)}</div>`}
    ${filtering && !followed.length && !rest.length && html`<small class="hint es-note">${t("esports.games.none", { q: query.trim() })}</small>`}
    ${!esports.demo &&
    html`<button type="button" class="cr-check es-add" onClick=${() => onDiscover(query.trim())}>
      <${Icon} name="plus" /><span><b>${t("esports.find.new")}</b><small>${t("esports.games.add")}</small></span><${Icon} name="chevron" />
    </button>`}
    <span class="es-said" role="status" aria-live="polite">${said}</span>
  <//>`;
}
