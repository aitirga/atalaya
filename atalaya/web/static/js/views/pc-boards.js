// The PC remote's boards (views/pc.js): the league's standings and today's matches, on the phone and,
// when asked, on Atalaya's own layer over the video on the TV (the server builds what the TV shows,
// pc.py's board and esports_brief.py's Briefing.board: the phone sends no text of its own to it).
// The standings give results away, so they come covered unless the house turned spoilers on.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { hourLabel } from "../blocks.js";
import { versus } from "../esports-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { store, toast } from "../store.js";
import "../strings-pc.js";

// The games PandaScore has standings of (pandascore.py's VIDEOGAMES).
const TABLED = new Set(["lol", "sc2"]);

/** The games that have boards, the one on the TV first. */
function gamesOf(onAir) {
  const followed = (store.esports?.games || []).map((game) => game.key);
  const keys = followed.length ? followed : ["lol"];
  return onAir && keys.includes(onAir) ? [onAir, ...keys.filter((key) => key !== onAir)] : keys;
}

const gameName = (key) => (store.esports?.all_games || []).find((game) => game.key === key)?.name || key;

/** The day's matches of a game from the briefing: when and who, never how it went. */
function todayOf(game, now = Date.now()) {
  const today = new Date(now).toDateString();
  return (store.esports?.briefs?.[game]?.matches || []).filter((match) => new Date(match.start * 1000).toDateString() === today);
}

function Standings({ covered, reveal, current, setTable, tables }) {
  if (tables === null) return html`<small class="hint pc-board-note">${t("pc.board.loading")}</small>`;
  if (!tables.length) return html`<small class="hint pc-board-note">${t("pc.board.no_table")}</small>`;
  return html`${tables.length > 1 &&
    html`<div class="chips pc-board-pick">
      ${tables.map(
        (item) => html`<button type="button" key=${item.id} class="chip small" aria-pressed=${String(item.id === current.id)} onClick=${() => setTable(item.id)}>${item.title.split(" · ").pop()}</button>`,
      )}
    </div>`}
    <h3 class="pc-board-title">${current.title}</h3>
    ${covered
      ? html`<button type="button" class="es-reveal" onClick=${reveal}><${Icon} name="eye" />${t("pc.board.show_table")}</button>`
      : html`<ol class="pc-board-rows">
          ${current.rows.map(
            (row, index) => html`<li key=${`${row.team}${index}`}>
              <span class="pc-board-rank">${row.rank ?? ""}</span>
              ${row.logo ? html`<img class="es-logo" src=${row.logo} alt="" loading="lazy" decoding="async" />` : html`<span class="es-logo"></span>`}
              <b>${row.team}</b>
              <span class="pc-board-record">${row.record || ""}</span>
            </li>`,
          )}
        </ol>`}`;
}

function Today({ game }) {
  const matches = todayOf(game);
  if (!matches.length) return html`<small class="hint pc-board-note">${t("pc.board.no_today")}</small>`;
  return html`<ol class="pc-board-rows today">
    ${matches.map(
      (match) => html`<li key=${match.id}>
        <span class="pc-board-rank">${hourLabel(match.start * 1000)}</span>
        <b>${versus(match)}</b>
        <span class="pc-board-record">${match.event || ""}</span>
      </li>`,
    )}
  </ol>`;
}

/** The sheet: a game, the table or today's matches, and «Ver en la tele» / «Quitar de la tele». */
export function PcBoards({ pc, view: first, onAir, onClose }) {
  const games = gamesOf(onAir);
  const [view, setView] = useState(first);
  const [chosen, setGame] = useState(games[0]);
  const shown = view === "table" ? games.filter((key) => TABLED.has(key)) : games;
  const game = shown.includes(chosen) ? chosen : shown[0] || games[0];
  const [loaded, setLoaded] = useState(null);
  const [table, setTable] = useState(null);
  const [revealed, setRevealed] = useState(null);
  const [busy, setBusy] = useState(false);
  const hidden = pc.state?.page?.shield || !store.esports?.spoilers;
  useEffect(() => {
    setRevealed(null);
    setTable(null);
    setLoaded(null);
    if (view !== "table" || !TABLED.has(game)) return;
    let active = true;
    getJson(`api/esports/standings?game=${encodeURIComponent(game)}`)
      .then((answer) => { if (active) setLoaded({ game, tables: answer.tables || [] }); })
      .catch(() => { if (active) setLoaded({ game, tables: [] }); });
    return () => { active = false; };
  }, [view, game]);
  const send = (body) => {
    setBusy(true);
    post(`api/pc/${encodeURIComponent(pc.id)}/board`, body)
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  const tables = !TABLED.has(game) ? [] : loaded?.game === game ? loaded.tables : null;
  const current = tables?.find((item) => item.id === table) || tables?.[0];
  const covered = hidden && revealed !== current;
  const canShow = view === "table" ? !!current && !covered : todayOf(game).length > 0;
  return html`<${Sheet} label=${t("pc.board.title")} title=${t(view === "table" ? "pc.board.table" : "pc.board.today")} subtitle=${gameName(game)} className="pc-boards" onClose=${onClose}>
    <div class="chips pc-board-tabs">
      <button type="button" class="chip" aria-pressed=${String(view === "table")} onClick=${() => setView("table")}><${Icon} name="trophy" />${t("pc.board.table")}</button>
      <button type="button" class="chip" aria-pressed=${String(view === "today")} onClick=${() => setView("today")}><${Icon} name="calendar" />${t("pc.board.today")}</button>
    </div>
    ${shown.length > 1 &&
    html`<div class="chips pc-board-games">
      ${shown.map((key) => html`<button type="button" key=${key} class="chip small" aria-pressed=${String(key === game)} onClick=${() => setGame(key)}>${gameName(key)}</button>`)}
    </div>`}
    ${view === "table" ? html`<${Standings} covered=${covered} reveal=${() => setRevealed(current)} current=${current} setTable=${setTable} tables=${tables} />` : html`<${Today} game=${game} />`}
    <div class="pc-row pc-board-tv">
      <button type="button" class="btn small" disabled=${busy || !canShow} onClick=${() => send({ view, game, tournament: current?.id })}><${Icon} name="tv" />${t("pc.board.on_tv")}</button>
      <button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send({ view: "hide" })}><${Icon} name="x" />${t("pc.board.off_tv")}</button>
    </div>
    ${view === "table" && current && hidden && html`<small class="hint pc-board-note">${t(covered ? "pc.board.unlock" : "pc.board.tv_spoiler")}</small>`}
  <//>`;
}
