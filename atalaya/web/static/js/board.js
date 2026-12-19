// Boards: the small visualisations the AI composes of what is on the TV (esports_board.py on the
// server) and «Hoy»'s summary of what is on (now_brief.py): what it read on screen, a summary, a
// standings table, results, a bracket by rounds and a note. A board without the AI (ai: false) has no foot.
// One component per block kind, a <Board> that draws a whole board, and a hook that asks for one.
// The model never writes HTML: a board is data, and these components draw it as text.
//
//   import { Board, BoardWaiting, boardError, useAiBoard } from "../board.js";
//   const ai = useAiBoard(`api/pc/${id}/board`, { view: "now" }, { auto: true });  // any route answering {board}
//   ai.board ? html`<${Board} board=${ai.board} />` : ai.busy ? html`<${BoardWaiting} />` : boardError(ai.error)
//
// A block alone works too (<BoardTable block=${…} />), and BLOCKS maps each kind to its component,
// so a new kind is a component and a line there (and its drawing in atalaya_pc's chrome.py for the TV).

import { cardAttrs } from "./blocks.js";
import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { post } from "./assistant.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { effectiveLang } from "./store.js";
import "./strings-board.js";

// A logo, or its room kept when others in the block have one (so the names line up), or nothing.
const Logo = ({ src, room = true }) =>
  src ? html`<img class="es-logo" src=${src} alt="" loading="lazy" decoding="async" />` : room ? html`<span class="es-logo"></span>` : null;

const logosIn = (block) => (block.rows || []).some((row) => row.logo) || (block.matches || []).some((m) => m.a_logo || m.b_logo);

/** "3-1" -> ["3", "1"]; anything else gives no score per side. */
export function sidesOf(score) {
  const parts = String(score || "").split(/\s*[-–:]\s*/);
  return parts.length === 2 ? parts : ["", ""];
}

const sideClass = (match, side) => (match.winner === side ? "win" : match.winner === "none" ? "" : "lose");

/** A standings table: rank, team, up to three figures; the places that go through or are out marked. */
export function BoardTable({ block }) {
  const room = logosIn(block);
  return html`<table class="bd-table">
    ${block.columns.length > 0 &&
    html`<thead>
      <tr><th scope="col"></th><th scope="col"></th>${block.columns.map((name, index) => html`<th scope="col" key=${index}>${name}</th>`)}</tr>
    </thead>`}
    <tbody>
      ${block.rows.map(
        (row, index) => html`<tr key=${`${row.team}${index}`} class=${`${row.mark !== "none" ? row.mark : ""}${row.followed ? " followed" : ""}`}>
          <td class="bd-rank">${row.rank || ""}</td>
          <td class="bd-team"><${Logo} src=${row.logo} room=${room} /><span>${row.team}</span></td>
          ${row.cells.map((cell, at) => html`<td class="bd-num" key=${at}>${cell}</td>`)}
        </tr>`,
      )}
    </tbody>
  </table>`;
}

/** The last matches decided: when, both sides and the score, the winner in bold. */
export function BoardResults({ block }) {
  const room = logosIn(block);
  return html`<ol class="bd-results">
    ${block.matches.map(
      (match, index) => html`<li key=${index} class=${match.followed ? "followed" : ""}>
        <small class="bd-when">${match.round || dayLabel(match.date)}</small>
        <span class=${`bd-side a ${sideClass(match, "a")}`}>${match.a}<${Logo} src=${match.a_logo} room=${room} /></span>
        <b class="bd-score">${match.score || "–"}</b>
        <span class=${`bd-side b ${sideClass(match, "b")}`}><${Logo} src=${match.b_logo} room=${room} />${match.b}</span>
      </li>`,
    )}
  </ol>`;
}

/** A knockout stage: a column per round, a card per match, read from left to right. */
export function BoardBracket({ block }) {
  const room = logosIn(block);
  const rounds = [];
  for (const match of block.matches) {
    const name = match.round || "";
    const round = rounds.find((item) => item.name === name);
    if (round) round.matches.push(match);
    else rounds.push({ name, matches: [match] });
  }
  return html`<div class="bd-bracket" role="list">
    ${rounds.map(
      (round) => html`<div class="bd-round" role="listitem" key=${round.name}>
        ${round.name && html`<small class="bd-when">${round.name}</small>`}
        ${round.matches.map((match, index) => {
          const [a, b] = sidesOf(match.score);
          return html`<div key=${index} class=${`bd-match${match.followed ? " followed" : ""}${room ? " logos" : ""}`}>
            ${[
              ["a", match.a, match.a_logo, a],
              ["b", match.b, match.b_logo, b],
            ].map(
              ([side, team, logo, score]) => html`<div key=${side} class=${`bd-line ${sideClass(match, side)}`}>
                <${Logo} src=${logo} room=${room} /><span>${team}</span><b>${score}</b>
              </div>`,
            )}
          </div>`;
        })}
      </div>`,
    )}
  </div>`;
}

export const BoardNote = ({ block }) => html`<p class="bd-note">${block.text}</p>`;

/** Each block kind's component. */
export const BLOCKS = { table: BoardTable, results: BoardResults, bracket: BoardBracket, note: BoardNote };

function dayLabel(date) {
  if (!date) return "";
  const when = new Date(`${date}T12:00:00`);
  return Number.isNaN(when.getTime()) ? date : when.toLocaleDateString(effectiveLang(), { day: "numeric", month: "short" });
}

const hostOf = (url) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
};

/** A whole board: its sentence, its blocks, and where and when the data comes from. */
export function Board({ board, title = false }) {
  return html`<div class="bd" ...${cardAttrs(board.design)}>
    ${title && html`<h3 class="bd-title">${board.title}</h3>`}
    ${board.seen &&
    html`<p class=${`bd-seen${board.sure === false ? " unsure" : ""}`}>
      <${Icon} name=${board.sure === false ? "alert" : "monitor"} />
      <span>${t(board.sure === false ? "board.unsure" : "board.seen", { seen: board.seen })}</span>
    </p>`}
    ${board.summary && html`<p class="bd-summary">${board.summary}</p>`}
    ${board.blocks.map((block, index) => {
      const Block = BLOCKS[block.kind];
      return Block
        ? html`<section class=${`bd-block ${block.kind}`} key=${index}>
            ${block.title && html`<h4 class="bd-block-title">${block.title}</h4>`}
            <${Block} block=${block} />
          </section>`
        : null;
    })}
    ${board.ai !== false &&
    html`<small class="bd-foot">
      <${Icon} name="sparkles" />
      <span>${board.as_of ? t("board.as_of", { date: dayLabel(board.as_of) }) : t("board.by_ai")}</span>
      ${board.sources?.map((url) => html`<a key=${url} href=${url} target="_blank" rel="noopener noreferrer">${hostOf(url)}</a>`)}
    </small>`}
  </div>`;
}

/** What shows while the AI reads the web: a few shimmering rows and why it takes a while (`text`, else the standings'). */
export function BoardWaiting({ text = null } = {}) {
  return html`<div class="bd-waiting" role="status">
    <div class="bd-ghost"></div>
    <div class="bd-ghost"></div>
    <div class="bd-ghost"></div>
    <small class="hint"><${Icon} name="sparkles" />${text || t("board.waiting")}</small>
  </div>`;
}

/** The text for a failure from api/esports/board. */
export function boardError(error) {
  const known = {
    no_ai: "board.no_ai",
    unavailable: "board.unavailable",
    no_board: "board.no_board",
    nothing_playing: "board.nothing_playing",
  };
  if (known[error]) return t(known[error]);
  return /limit|wait/i.test(error || "") ? t("board.limit") : t("board.unavailable");
}

/**
 * A board from `path` (POST `body`, answered with {board, …}): {board, answer, busy, error, ask(fresh)}.
 * With `auto` it asks as soon as it is drawn and whenever `path` or `body` change; the server answers
 * with the board it keeps while it is recent, so asking again is cheap, and `ask(true)` asks for a new one.
 */
export function useAiBoard(path, body = {}, { auto = false } = {}) {
  const wanted = path ? `${path} ${JSON.stringify(body)}` : null;
  const [state, setState] = useState({ wanted: null, answer: null, busy: false, error: null });
  const current = useRef(wanted);
  current.current = wanted;
  const ask = (fresh = false) => {
    if (!wanted) return;
    const asked = wanted;
    setState((before) => ({ wanted: asked, answer: before.wanted === asked ? before.answer : null, busy: true, error: null }));
    post(path, { ...body, fresh })
      .then((answer) => {
        if (current.current === asked) setState({ wanted: asked, answer, busy: false, error: null });
      })
      .catch((error) => {
        if (current.current === asked) setState((before) => ({ ...before, wanted: asked, busy: false, error: error.message }));
      });
  };
  useEffect(() => {
    if (auto && wanted) ask(false);
  }, [wanted, auto]);
  const mine = state.wanted === wanted;
  const answer = mine ? state.answer : null;
  return { board: answer?.board || null, answer, busy: mine && state.busy, error: mine ? state.error : null, ask };
}
