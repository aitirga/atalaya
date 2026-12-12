// The PC remote's boards (views/pc.js), each a sheet that also puts it on Atalaya's layer over the video.
// «Tabla»: where the competition of what the PC shows stands. The server says what is on screen (its
// address, its title, a snapshot of the screen the AI reads), the AI looks it up (esports_board.py) and
// it goes on the TV and here at once: nothing to choose. «Hoy»: today's matches of every game followed.
// The phone never sends text of its own to the TV: the server builds what it shows (pc.py's board).

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { hourLabel } from "../blocks.js";
import { Board, BoardWaiting, boardError, useAiBoard } from "../board.js";
import { versus } from "../esports-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { store, toast } from "../store.js";
import "../strings-pc.js";

const gameName = (key) => (store.esports?.all_games || []).find((game) => game.key === key)?.name || key;

/** The day's matches of the games followed, in order: when and who, never how it went. */
function todayOf(now = Date.now()) {
  const today = new Date(now).toDateString();
  return Object.entries(store.esports?.briefs || {})
    .flatMap(([game, brief]) => (brief.matches || []).map((match) => ({ ...match, game })))
    .filter((match) => new Date(match.start * 1000).toDateString() === today)
    .sort((a, b) => a.start - b.start);
}

function useBoardOrders(pc) {
  const [busy, setBusy] = useState(false);
  const send = (body) => {
    setBusy(true);
    post(`api/pc/${encodeURIComponent(pc.id)}/board`, body)
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return { busy, send };
}

const OffTv = ({ busy, send }) =>
  html`<button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send({ view: "hide" })}><${Icon} name="x" />${t("pc.board.off_tv")}</button>`;

/** «Tabla»: the board of what is on screen, looked up as the sheet opens and already on the TV. */
export function PcTable({ pc, onClose }) {
  const ai = useAiBoard(`api/pc/${encodeURIComponent(pc.id)}/board`, { view: "now" }, { auto: true });
  const tv = useBoardOrders(pc);
  const board = ai.board;
  return html`<${Sheet} label=${t("pc.board.title")} title=${t("pc.board.table")} subtitle=${board?.title || t("pc.board.now")} className="pc-boards" onClose=${onClose}>
    ${board
      ? html`<${Board} board=${board} />
          ${!ai.answer?.shown && !ai.busy && html`<small class="hint pc-board-note">${t("pc.board.not_on_tv")}</small>`}`
      : ai.busy
        ? html`<${BoardWaiting} />`
        : ai.error && html`<small class="hint pc-board-note">${boardError(ai.error)}</small>`}
    <div class="pc-row pc-board-tv">
      <button type="button" class="btn small" disabled=${ai.busy} onClick=${() => ai.ask(!!board)}><${Icon} name="refresh" />${t(ai.busy ? "pc.board.asking" : board ? "pc.board.refresh" : "pc.board.retry")}</button>
      <${OffTv} ...${tv} />
    </div>
  <//>`;
}

/** «Hoy»: today's matches of every game followed, here and on the TV. */
export function PcToday({ pc, onClose }) {
  const matches = todayOf();
  const tv = useBoardOrders(pc);
  const several = new Set(matches.map((match) => match.game)).size > 1;
  return html`<${Sheet} label=${t("pc.board.title")} title=${t("pc.board.today")} className="pc-boards" onClose=${onClose}>
    ${matches.length
      ? html`<ol class="pc-board-rows today">
          ${matches.map(
            (match) => html`<li key=${`${match.game}${match.id}`}>
              <span class="pc-board-rank">${hourLabel(match.start * 1000)}</span>
              <b>${versus(match)}</b>
              <span class="pc-board-record">${several ? gameName(match.game) : match.event || ""}</span>
            </li>`,
          )}
        </ol>`
      : html`<small class="hint pc-board-note">${t("pc.board.no_today")}</small>`}
    <div class="pc-row pc-board-tv">
      <button type="button" class="btn small" disabled=${tv.busy || !matches.length} onClick=${() => tv.send({ view: "today" })}><${Icon} name="tv" />${t("pc.board.on_tv")}</button>
      <${OffTv} ...${tv} />
    </div>
  <//>`;
}

/** The sheet the remote opened: «table» or «today». */
export const PcBoards = ({ pc, view, onClose }) =>
  view === "table" ? html`<${PcTable} pc=${pc} onClose=${onClose} />` : html`<${PcToday} pc=${pc} onClose=${onClose} />`;
