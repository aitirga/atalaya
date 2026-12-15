// The Steam games of the PC plugged into a TV (pc.py's Steam part, and the agent's steam.py): in the
// TV's «Biblioteca», the games the house is playing first («Jugando») and then the others it chose to
// show; a tap puts the TV on the PC and starts the game there. «Elegir» opens every game installed on
// the PC, to choose which ones the library shows and which ones are being played. In «Mando», while a
// game runs, the remote says which and can close it; Big Picture (Steam's own view for a gamepad) goes
// on and off from both.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, toast } from "../store.js";
import { pcInputNotice } from "../pc-input.js";
import "../strings-games.js";
import { UsbChip } from "./usb.js";

const api = (pc, what) => `api/pc/${encodeURIComponent(pc.id)}/${what}`;
const coverUrl = (pc, appid, wide = false) => api(pc, `games/${appid}/cover${wide ? "?wide=1" : ""}`);

/** Whether the PC has Steam games to offer (its agent read them, or says Steam is there). */
export const hasGames = (pc) => !!pc?.steam;
/** The Steam game running on the PC now, as its agent says: { game, name, bigpicture, closing } or null. */
export const steamOf = (pc) => (pc?.online ? pc.state?.steam || null : null);

/** The name of the game running on the PC, or null. */
export function gameName(pc) {
  const steam = steamOf(pc);
  if (!steam?.game) return null;
  return steam.name || (pc.games || []).find((game) => game.appid === steam.game)?.name || t("games.unknown");
}

/** «hace 3 días», «ayer»: when a game was last played. */
function ago(seconds) {
  const days = Math.floor((Date.now() / 1000 - seconds) / 86400);
  const say = new Intl.RelativeTimeFormat(effectiveLang(), { numeric: "auto" });
  if (days < 30) return say.format(-Math.max(0, days), "day");
  if (days < 365) return say.format(-Math.round(days / 30), "month");
  return say.format(-Math.round(days / 365), "year");
}

/** «ayer · 31 h»: when it was last played and how long, or that it is not installed any more. */
function playedLine(game) {
  if (game.installed === false) return t("games.not_installed");
  const time = game.playtime >= 60 ? t("games.hours", { n: Math.round(game.playtime / 60) }) : game.playtime > 0 ? t("games.minutes", { n: game.playtime }) : null;
  return [game.last_played ? ago(game.last_played) : t("games.never"), time].filter(Boolean).join(" · ");
}

const sizeLabel = (bytes) => (bytes >= 1 << 30 ? `${(bytes / (1 << 30)).toLocaleString(effectiveLang(), { maximumFractionDigits: 0 })} GB` : bytes > 0 ? `${Math.max(1, Math.round(bytes / (1 << 20)))} MB` : "");

/**
 * A game's cover: the tall one Steam shows in its library; failing that its wide header, laid over a
 * blurred copy of itself; failing that its name.
 */
function Cover({ pc, game, small = false, children = null }) {
  const [step, setStep] = useState(0); // 0: tall, 1: wide, 2: none
  useEffect(() => setStep(0), [pc.id, game.appid]);
  const src = coverUrl(pc, game.appid, step === 1);
  const fail = () => setStep((now) => now + 1);
  return html`<span class=${`tv-show-art steam${step === 1 ? " wide" : ""}${small ? " small" : ""}`}>
    ${step === 1 && html`<img class="game-blur" src=${src} alt="" aria-hidden="true" draggable=${false} />`}
    ${step < 2 ? html`<img key=${step} src=${src} alt="" loading="lazy" draggable=${false} onError=${fail} />` : html`<span class="tv-show-initials" aria-hidden="true">${game.name}</span>`}
    ${children}
  </span>`;
}

/** Start a game on the TV: [the one starting, play(game)]. The game already running is just put on the TV. */
function usePlay(pc, onPlayed) {
  const [starting, setStarting] = useState(null);
  const play = async (game) => {
    if (starting) return;
    navigator.vibrate?.(8);
    setStarting(game.appid);
    const running = steamOf(pc)?.game === game.appid;
    if (!running) toast(t("games.starting", { name: game.name }));
    try {
      const answer = await post(api(pc, running ? "show" : "play"), running ? {} : { appid: game.appid });
      const notice = pcInputNotice(answer);
      if (notice) toast(t(notice));
      if (answer.superseded) return;
      onPlayed?.(game);
    } catch (error) {
      toast(error.message);
    } finally {
      setStarting(null);
    }
  };
  return [starting, play];
}

/** One game of the library: its cover, name and when it was played; a tap starts it on the TV. */
function GameCard({ pc, game, starting, onPlay }) {
  const running = steamOf(pc)?.game === game.appid;
  const label = t(running ? "games.to_tv" : "games.play", { name: game.name });
  return html`<div class=${`tv-show game${running ? " now" : ""}${starting === game.appid ? " opening" : ""}`} role="listitem">
    <button type="button" class="tv-show-open" title=${label} aria-label=${label} disabled=${(!!starting && starting !== game.appid) || game.installed === false} onClick=${() => onPlay(game)}>
      <${Cover} pc=${pc} game=${game}>
        ${running ? html`<span class="tv-show-badge">${t("games.running")}</span>` : null}
        <span class="game-play" aria-hidden="true"><${Icon} name=${running ? "monitor" : "play"} /></span>
      </${Cover}>
      <b>${game.name}</b>
      <small>${playedLine(game)}</small>
    </button>
  </div>`;
}

/** Big Picture on the TV, or back from it: a chip under the games, and a tile on the remote. */
function useBigPicture(pc) {
  const [busy, setBusy] = useState(false);
  const on = !!steamOf(pc)?.bigpicture;
  const toggle = () => {
    if (busy) return;
    navigator.vibrate?.(8);
    setBusy(true);
    post(api(pc, "steam"), { action: on ? "close_bigpicture" : "bigpicture" })
      .then((answer) => {
        const notice = pcInputNotice(answer);
        if (notice) toast(t(notice));
      })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return { on, busy, toggle };
}

/**
 * The games in the TV's «Biblioteca»: «Jugando» (the ones being played) and then the other games
 * chosen, or an invitation to choose them. `onPick` opens every game to choose from; `onPlayed`
 * follows a game started (the sheet goes to the remote).
 */
export function GamesRows({ pc, onPick, onPlayed }) {
  const [starting, play] = usePlay(pc, onPlayed);
  const big = useBigPicture(pc);
  const games = pc.games || [];
  const playing = games.filter((game) => game.playing);
  const rest = games.filter((game) => !game.playing);
  const choose = html`<span class="tv-group-actions">
    <button type="button" class="chip small quiet" onClick=${onPick}><${Icon} name="settings" />${t("games.pick")}</button>
  </span>`;
  const row = (list) => html`<div class="tv-continue big"><div class="tv-shows" role="list">
    ${list.map((game) => html`<${GameCard} key=${game.appid} pc=${pc} game=${game} starting=${starting} onPlay=${play} />`)}
  </div></div>`;
  return html`<div class="games">
    ${playing.length > 0 && html`<div class="group-title tv-group"><span>${t("games.playing")}</span>${choose}</div>${row(playing)}`}
    <div class="group-title tv-group">
      <span>${t(playing.length ? "games.more" : "games.title")}</span>${!playing.length && games.length > 0 && choose}
    </div>
    ${rest.length > 0 && row(rest)}
    ${!games.length && html`<button type="button" class="tv-list-empty" onClick=${onPick}><${Icon} name="gamepad" /><span>${t("games.empty")}</span></button>`}
    ${pc.online &&
    html`<div class="chips games-steam">
      <button type="button" class="chip" aria-pressed=${String(big.on)} disabled=${big.busy} title=${t("games.bigpicture.hint")} onClick=${big.toggle}>
        <${Icon} name="gamepad" />${t(big.on ? "games.bigpicture.off" : "games.bigpicture")}
      </button>
      <${UsbChip} pc=${pc} />
    </div>`}
  </div>`;
}

const fold = (text) => text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/**
 * Every game installed on the PC, to choose the ones the library shows («En la biblioteca») and the ones
 * being played («Jugando», which also shows it). Found by name; the ones played last first, or by name.
 */
export function GamesPicker({ pc, onBack }) {
  const [answer, setAnswer] = useState(null);
  const [failed, setFailed] = useState(null);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState("recent");
  const alive = useRef(true);
  useEffect(() => () => (alive.current = false), []);
  const load = (fresh) => {
    setLoading(true);
    setFailed(null);
    return getJson(api(pc, `games${fresh ? "?fresh=1" : ""}`))
      .then((found) => alive.current && setAnswer(found))
      .catch((error) => alive.current && setFailed(error.message))
      .finally(() => alive.current && setLoading(false));
  };
  useEffect(() => {
    load(false);
  }, [pc.id]);
  const set = (game, body) => {
    const next = { ...body };
    if (next.playing) next.shown = true;
    if (next.shown === false) next.playing = false;
    setAnswer((now) => ({ ...now, games: now.games.map((item) => (item.appid === game.appid ? { ...item, ...next } : item)) }));
    navigator.vibrate?.(8);
    post(api(pc, `games/${game.appid}`), body, "PUT").catch((error) => {
      toast(error.message);
      load(false);
    });
  };
  const games = answer?.games || [];
  const shown = useMemo(() => {
    const words = fold(query.trim());
    const found = words ? games.filter((game) => fold(game.name).includes(words)) : [...games];
    return order === "name" ? found.sort((a, b) => a.name.localeCompare(b.name, effectiveLang())) : found.sort((a, b) => (b.last_played || 0) - (a.last_played || 0));
  }, [games, query, order]);
  const chosen = games.filter((game) => game.shown).length;
  return html`<div class="games-picker">
    <div class="games-picker-head">
      <button type="button" class="iconbtn" aria-label=${t("games.back")} title=${t("games.back")} onClick=${onBack}><${Icon} name="back" /></button>
      <div class="games-picker-title">
        <b>${t("games.picker.title")}</b>
        <small>${answer ? t("games.picker.count", { n: games.length, shown: chosen }) : t("games.picker.loading")}</small>
      </div>
      <button type="button" class=${`iconbtn${loading ? " spinning" : ""}`} aria-label=${t("games.refresh")} title=${t("games.refresh")} disabled=${loading || !pc.online} onClick=${() => load(true)}><${Icon} name="refresh" /></button>
    </div>
    <small class="hint">${t("games.picker.hint")}</small>
    ${answer && !answer.can && html`<small class="hint warn">${t(pc.online ? "games.picker.update" : "games.picker.offline")}</small>`}
    ${failed && html`<small class="hint warn">${failed}</small>`}
    ${games.length > 8 &&
    html`<div class="games-picker-tools">
      <label class="games-search"><${Icon} name="search" /><input type="search" value=${query} placeholder=${t("games.search")} aria-label=${t("games.search")} onInput=${(event) => setQuery(event.currentTarget.value)} /></label>
      <span class="pc-segments" role="group" aria-label=${t("games.order")}>
        <button type="button" aria-pressed=${String(order === "recent")} onClick=${() => setOrder("recent")}>${t("games.order.recent")}</button>
        <button type="button" aria-pressed=${String(order === "name")} onClick=${() => setOrder("name")}>${t("games.order.name")}</button>
      </span>
    </div>`}
    ${answer && !games.length && html`<p class="hint">${t(answer.can ? "games.picker.none" : "games.picker.unread")}</p>`}
    <ul class="games-list">
      ${shown.map(
        (game) => html`<li key=${game.appid} class=${`games-item${game.shown ? " chosen" : ""}`}>
          <${Cover} pc=${pc} game=${game} small />
          <span class="games-item-text">
            <b>${game.name}</b>
            <small>${[playedLine(game), sizeLabel(game.size)].filter(Boolean).join(" · ")}</small>
          </span>
          <span class="games-item-keys">
            <button type="button" class="chip small" aria-pressed=${String(!!game.shown)} title=${t("games.shown.hint")} onClick=${() => set(game, { shown: !game.shown })}>
              <${Icon} name=${game.shown ? "eye" : "eyeoff"} />${t("games.shown")}
            </button>
            <button type="button" class="chip small" aria-pressed=${String(!!game.playing)} title=${t("games.playing.hint")} onClick=${() => set(game, { playing: !game.playing })}>
              <${Icon} name="gamepad" />${t("games.playing.short")}
            </button>
          </span>
        </li>`,
      )}
    </ul>
  </div>`;
}

/**
 * The remote while the PC shows no video: the game running (its cover, its name, closing it, asked twice)
 * and Big Picture. Nothing when Steam is not on the PC.
 */
export function SteamRemote({ pc }) {
  const steam = steamOf(pc);
  const big = useBigPicture(pc);
  const [sure, setSure] = useState(false);
  const [closing, setClosing] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  if (!steam) return null;
  const game = steam.game ? (pc.games || []).find((item) => item.appid === steam.game) || { appid: steam.game, name: gameName(pc) } : null;
  const quit = () => {
    if (!sure) {
      setSure(true);
      timer.current = setTimeout(() => setSure(false), 3000);
      return;
    }
    clearTimeout(timer.current);
    setSure(false);
    setClosing(true);
    post(api(pc, "steam"), { action: "quit_game" })
      .then(() => toast(t("games.closed", { name: game.name })))
      .catch((error) => toast(error.message))
      .finally(() => setClosing(false));
  };
  return html`<div class="game-now-wrap">
    ${game &&
    html`<div class="game-now">
      <${Cover} pc=${pc} game=${game} small />
      <span class="game-now-text">
        <small>Steam · ${t("games.running")}</small>
        <b>${game.name}</b>
      </span>
      <button type="button" class=${`btn small quiet${sure ? " danger" : ""}`} disabled=${closing || steam.closing} onClick=${quit}>
        <${Icon} name="x" />${t(closing || steam.closing ? "games.closing" : sure ? "games.close.confirm" : "games.close")}
      </button>
    </div>`}
    <div class="pc-tiles">
      <button type="button" class="pc-tile" aria-pressed=${String(big.on)} title=${t("games.bigpicture.hint")} disabled=${big.busy} onClick=${big.toggle}>
        <${Icon} name="gamepad" /><span>${t("games.bigpicture.short")}</span>
      </button>
    </div>
  </div>`;
}
