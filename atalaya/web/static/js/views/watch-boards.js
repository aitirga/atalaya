// The boards of what the TV shows, one sheet for every source: the PC's remote (views/pc.js) and the
// Apple TV's (views/tv-remote.js) open the same one, and only what a source cannot do is left out.
// «Tabla» (the PC only: it reads the PC's page and screen): where the competition on screen stands
// (esports_board.py), on the TV and here at once. «Hoy»: what is on, summed up with its context and
// no spoilers, and the day's matches of the games followed (now_brief.py). Both can be written again.
// On the PC either goes on Atalaya's layer over the video; the Apple TV has no layer to draw on.
// The phone never sends text of its own to the TV: the server builds what it shows (pc.py's board).

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Board, BoardWaiting, boardError, useAiBoard } from "../board.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Portal, Sheet } from "../sheet.js";
import { toast } from "../store.js";
import "../strings-board.js";
import "../strings-pc.js";

/** Putting a board on Atalaya's layer over the PC's video, and taking it off. */
function useOnTv(path) {
  const [busy, setBusy] = useState(false);
  const [missed, setMissed] = useState(false);
  const send = (body) => {
    setBusy(true);
    post(path, body)
      .then((answer) => setMissed(body.view !== "hide" && answer?.shown === false))
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return { busy, missed, send };
}

/** Why a board came without what was asked of it: a failure, or «Hoy» without a summary. */
function whyNot(error, view) {
  if (!error) return null;
  if (view === "today" && error === "nothing_playing") return t("board.nothing_on");
  if (view === "today" && error === "unavailable") return t("board.no_summary");
  return boardError(error);
}

/**
 * One board's sheet. `path` answers POST {view, fresh, show} with {board, error, shown}; `onTv` (the PC)
 * adds putting it on the TV and taking it off. «now» is already on the TV when it comes; «today» goes when asked.
 */
export function WatchBoard({ path, view, title, onTv = false, onClose }) {
  const ai = useAiBoard(path, { view }, { auto: true });
  const tv = useOnTv(path);
  const board = ai.board;
  const empty = board && !board.summary && !board.blocks.length;
  const why = whyNot(ai.answer?.error || ai.error, view);
  const notOnTv = onTv && !ai.busy && (tv.missed || (view === "now" && board && !ai.answer?.shown));
  // At the end of the page: opened from «Mando»'s card (.tv-player, a layer of its own), the volume and cinema bars
  // under it would be drawn over the sheet.
  return html`<${Portal}><${Sheet} label=${t("pc.board.title")} title=${title} subtitle=${board?.title && board.title !== title ? board.title : view === "now" ? t("pc.board.now") : null} className="pc-boards" onClose=${onClose}>
    ${board && !empty && html`<${Board} board=${board} />`}
    ${ai.busy && !board && html`<${BoardWaiting} text=${view === "today" ? t("board.today.waiting") : null} />`}
    ${why && !ai.busy && html`<small class="hint pc-board-note">${why}</small>`}
    ${empty && !ai.busy && html`<small class="hint pc-board-note">${t("board.no_today")}</small>`}
    ${notOnTv && html`<small class="hint pc-board-note">${t("pc.board.not_on_tv")}</small>`}
    <div class="pc-row pc-board-tv">
      <button type="button" class="btn small" disabled=${ai.busy} onClick=${() => ai.ask(!!board)}>
        <${Icon} name="refresh" />${t(ai.busy ? "pc.board.asking" : !board ? "pc.board.retry" : view === "today" ? "board.rewrite" : "pc.board.refresh")}
      </button>
      ${onTv &&
      html`<button type="button" class="btn small" disabled=${tv.busy || ai.busy || !board || empty} onClick=${() => tv.send({ view, show: true })}><${Icon} name="tv" />${t("pc.board.on_tv")}</button>
        <button type="button" class="btn small quiet" disabled=${tv.busy} onClick=${() => tv.send({ view: "hide" })}><${Icon} name="x" />${t("pc.board.off_tv")}</button>`}
    </div>
  <//><//>`;
}

/** The PC's boards: «table» (the standings) or «today», each also on the TV. */
export const PcBoards = ({ pc, view, onClose }) =>
  html`<${WatchBoard}
    path=${`api/pc/${encodeURIComponent(pc.id)}/board`}
    view=${view === "table" ? "now" : "today"}
    title=${t(view === "table" ? "pc.board.table" : "pc.board.today")}
    onTv=${true}
    onClose=${onClose}
  />`;

/** The Apple TV's «Hoy»: what it plays, summed up, and the day's matches (only here: it has no layer). */
export const TvToday = ({ appliance, onClose }) =>
  html`<${WatchBoard} path=${`api/tv/${encodeURIComponent(appliance.id)}/today`} view="today" title=${t("pc.board.today")} onClose=${onClose} />`;
