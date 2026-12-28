// The Steam games of the PC plugged into a TV (pc.py's Steam part, and the agent's steam.py): in the
// TV's «Biblioteca», the games the house is playing first («Jugando») and then the others it chose to
// show; a tap puts the TV on the PC and starts the game there. «Elegir» opens the Steam library of
// the PC, to choose which ones the library shows and which ones are being played. In «Mando», while a
// game runs, the remote says which and can close it; Big Picture (Steam's own view for a gamepad) goes
// on and off from both. With «Jugar en: Mac» (views/mac-games.js) a tap plays it on the Mac instead, and the
// TV is left alone.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, store, toast } from "../store.js";
import { pcInputNotice } from "../pc-input.js";
import { macGame } from "../mac-play.js";
import "../strings-games.js";
import { Cover } from "./game-cover.js";
import { MacGame, WhereToPlay, useMacPlay, usePlayTarget } from "./mac-games.js";
import { UsbChip } from "./usb.js";

const api = (pc, what) => `api/pc/${encodeURIComponent(pc.id)}/${what}`;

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
  if (game.installed === false) return t(game.downloading ? "games.queued" : game.installable ? "games.install_play" : "games.not_installed");
  const time = game.playtime >= 60 ? t("games.hours", { n: Math.round(game.playtime / 60) }) : game.playtime > 0 ? t("games.minutes", { n: game.playtime }) : null;
  return [game.last_played ? ago(game.last_played) : t("games.never"), time].filter(Boolean).join(" · ");
}

const sizeLabel = (bytes) => (bytes >= 1 << 30 ? `${(bytes / (1 << 30)).toLocaleString(effectiveLang(), { maximumFractionDigits: 0 })} GB` : bytes > 0 ? `${Math.max(1, Math.round(bytes / (1 << 20)))} MB` : "");

/** Keep the TV and Mac untouched until Steam's manifest says the chosen game is ready.
 * Leaving this view cancels the automatic launch, never the download in Steam. */
function useInstall(pc, update) {
  const [job, setJob] = useState(null);
  const current = useRef(null);
  const stop = () => {
    current.current = null;
    setJob(null);
  };
  useEffect(() => () => { current.current = null; }, [pc.id]);
  const install = async (game, play) => {
    if (current.current) return;
    if (game.installed !== false) return play?.(game);
    const token = (current.current = {});
    const active = () => current.current === token;
    const began = Date.now();
    const status = (key) => setJob({ appid: game.appid, message: t(key, { name: game.name, pc: pc.name }) });
    status("games.preparing");
    try {
      await post(api(pc, `games/${game.appid}/install`), {});
      while (active()) {
        const response = await getJson(api(pc, "games?fresh=1"));
        if (!active()) return;
        update?.(response);
        const found = response.games.find((item) => item.appid === game.appid);
        if (!response.can || !found || !(found.installed || found.installable)) throw new Error(t("games.unavailable"));
        if (found.installed) {
          stop();
          if (play && !document.hidden) return play(found);
          toast(t("games.ready", { name: game.name }));
          return;
        }
        const elapsed = Date.now() - began;
        if (elapsed > 2 * 3600000 || (!found.downloading && elapsed > 90000)) throw new Error(t("games.check", { pc: pc.name }));
        if (found.downloading) status("games.downloading");
        else if (elapsed > 12000) status("games.confirm");
        await new Promise((resolve) => setTimeout(resolve, 6000));
      }
    } catch (error) {
      if (active()) toast(error.message);
    } finally {
      if (active()) stop();
    }
  };
  const notice = job && html`<div class="game-install" role="status" aria-busy="true">
    <span>${job.message}</span>
    <button class="chip small" type="button" onClick=${stop}>${t("games.stop_waiting")}</button>
  </div>`;
  return { install, pending: job?.appid, notice, stop };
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
      const asks = answer.started?.asks;
      if (asks) toast(t(asks === "SynchronizingCloud" ? "games.asks.cloud" : "games.asks", { name: game.name }));
      onPlayed?.(game);
    } catch (error) {
      toast(error.message);
    } finally {
      setStarting(null);
    }
  };
  return [starting, play];
}

/** One game of the library: its cover, name and when it was played; a tap starts it on the TV, or on the Mac. */
function GameCard({ pc, game, starting, where, onPlay }) {
  const running = steamOf(pc)?.game === game.appid;
  const label = t(game.installable ? "games.install_label" : where === "mac" ? "mac.play" : running ? "games.to_tv" : "games.play", { name: game.name });
  return html`<div class=${`tv-show game${running ? " now" : ""}${starting === game.appid ? " opening" : ""}`} role="listitem">
    <button type="button" class="tv-show-open" title=${label} aria-label=${label} disabled=${(!!starting && starting !== game.appid) || (game.installed === false && !game.installable)} onClick=${() => onPlay(game)}>
      <${Cover} pc=${pc} game=${game}>
        ${(running || game.base_appid) && html`<span class="tv-show-badge">${running ? t("games.running") : "Mods"}</span>`}
        <span class="game-play" aria-hidden="true"><${Icon} name=${game.installable ? "download" : where === "mac" ? "laptop" : running ? "monitor" : "play"} /></span>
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
  const [starting, playOnTv] = usePlay(pc, onPlayed);
  const [where, chooseWhere] = usePlayTarget();
  const playOnMac = useMacPlay(pc, onPlayed);
  const { install, pending, notice, stop } = useInstall(pc);
  const play = (game) => install(game, where === "mac" ? playOnMac : playOnTv);
  useEffect(() => {
    const refresh = () => {
      if (pc.online && !document.hidden) getJson(api(pc, "games?fresh=1")).catch(() => {});
    };
    refresh();
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [pc.id, pc.online]);
  const big = useBigPicture(pc);
  const games = pc.games || [];
  const playing = games.filter((game) => game.playing);
  const rest = games.filter((game) => !game.playing);
  const choose = html`<span class="tv-group-actions">
    <button type="button" class="chip small quiet" onClick=${onPick}><${Icon} name="settings" />${t("games.pick")}</button>
  </span>`;
  const row = (list) => html`<div class="tv-continue big"><div class="tv-shows" role="list">
    ${list.map((game) => html`<${GameCard} key=${game.appid} pc=${pc} game=${game} starting=${starting || pending} where=${where} onPlay=${play} />`)}
  </div></div>`;
  return html`<div class="games">
    ${games.length > 0 && store.pc?.mac && html`<${WhereToPlay} where=${where} onChange=${(next) => { if (next !== where) stop(); chooseWhere(next); }} />`}
    ${notice}
    <${MacGame} pc=${pc} />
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
 * Every game known to Steam on the PC, to choose the ones the library shows («En la biblioteca») and the ones
 * being played («Jugando», which also shows it). Found by name; the ones played last first, or by name.
 */
export function GamesPicker({ pc, onBack }) {
  const [answer, setAnswer] = useState(null);
  const [failed, setFailed] = useState(null);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState("recent");
  const { install, pending, notice } = useInstall(pc, setAnswer);
  const alive = useRef(true);
  const request = useRef(0);
  useEffect(() => () => (alive.current = false), []);
  const load = (fresh) => {
    const sequence = ++request.current;
    const active = () => alive.current && request.current === sequence;
    setLoading(true);
    setFailed(null);
    return getJson(api(pc, `games${fresh ? "?fresh=1" : ""}`))
      .then((found) => active() && setAnswer(found))
      .catch((error) => active() && setFailed(error.message))
      .finally(() => active() && setLoading(false));
  };
  useEffect(() => {
    const refresh = () => {
      if (!document.hidden && !pending) load(true);
    };
    refresh();
    const timer = pc.online && setInterval(refresh, answer?.games.some((g) => g.downloading) ? 10000 : 60000);
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      request.current++;
      clearInterval(timer);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [pc.id, pc.online, pending, !!answer?.games.some((g) => g.downloading)]);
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
    if (order === "new") return found.sort((a,b) => (b.seen || 0) - (a.seen || 0));
    return order === "name" ? found.sort((a, b) => a.name.localeCompare(b.name, effectiveLang())) : found.sort((a, b) => (b.last_played || 0) - (a.last_played || 0));
  }, [games, query, order]);
  const chosen = games.filter((game) => game.shown).length;
  return html`<div class="games-picker">
    <div class="games-picker-head">
      <button type="button" class="iconbtn" aria-label=${t("games.back")} title=${t("games.back")} onClick=${onBack}><${Icon} name="back" /></button>
      <div class="games-picker-title">
        <b>${t("games.picker.title")}</b>
        <small>${answer ? t("games.picker.count", { n: games.length, installed: games.filter((game) => game.installed).length, shown: chosen }) : t("games.picker.loading")}</small>
      </div>
      <button type="button" class=${`iconbtn${loading ? " spinning" : ""}`} aria-label=${t("games.refresh")} title=${t("games.refresh")} disabled=${loading || !!pending || !pc.online} onClick=${() => load(true)}><${Icon} name="refresh" /></button>
    </div>
    <small class="hint">${t("games.picker.hint")}</small>
    ${notice}
    ${answer && !answer.can && html`<small class="hint warn">${t(pc.online ? "games.picker.update" : "games.picker.offline")}</small>`}
    ${failed && html`<small class="hint warn">${failed}</small>`}
    ${games.length > 8 &&
    html`<div class="games-picker-tools">
      <label class="games-search"><${Icon} name="search" /><input type="search" value=${query} placeholder=${t("games.search")} aria-label=${t("games.search")} onInput=${(event) => setQuery(event.currentTarget.value)} /></label>
      <span class="pc-segments" role="group" aria-label=${t("games.order")}>
        <button type="button" aria-pressed=${String(order === "recent")} onClick=${() => setOrder("recent")}>${t("games.order.recent")}</button>
        <button type="button" aria-pressed=${String(order === "new")} onClick=${() => setOrder("new")}>${t("games.order.new")}</button>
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
            ${game.installable && !game.downloading
              ? html`<button type="button" class="chip small game-download" disabled=${!!pending} title=${t("games.install_on", { pc: pc.name })} onClick=${() => install(game)}><${Icon} name="download" />${t("games.install")}</button>`
              : html`<small>${[playedLine(game), sizeLabel(game.size)].filter(Boolean).join(" · ")}</small>`}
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
  // Played on the Mac, it has its own card over the remote.
  const game = steam.game && !macGame(store.pc, pc) ? (pc.games || []).find((item) => item.appid === steam.game) || { appid: steam.game, name: gameName(pc) } : null;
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
