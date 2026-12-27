// A PC's Steam game played on the Mac (the server's mac_play.py; what it says is read in ../mac-play.js):
// «Jugar en: Tele · Mac» over the games of the library, remembered by each device; the card of the game
// being played, with what is going on, coming back to it and closing it; and pairing the Mac, which the
// selector itself opens while there is none.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { useNow } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { CLIENTS, FRAMES, clock, inTheWay, macGame, macOf, moonlights, playTarget, whyNotMac } from "../mac-play.js";
import { readPref, store, toast, writePref } from "../store.js";
import "../strings-mac.js";
import { Cover } from "./game-cover.js";
import { MacSignIn } from "./mac-video.js";

const WHERE_PREF = "games.where";
const AWAY_SECONDS = 120; // what the PC waits for somebody who left (its agent's mac_play.py)
const SURE_MS = 5000;
const FORCE_MS = 12000; // to read what is in the way and decide
const SLOW_MS = 15000; // a Moonlight that has not connected by now may need opening again
const onMac = () => /Mac/.test(navigator.platform || "") && navigator.maxTouchPoints < 2;
const ask = (pc, body) => post(`api/pc/${encodeURIComponent(pc.id)}/mac`, body);

/** What went wrong. When something has the PC's place, «Forzar» takes it: `again` asks the same with force. */
const failed = (again) => (error) => toast(error.message, error.force ? { label: t("mac.force"), run: again, ms: FORCE_MS } : null);

/** [where a tap plays: "tv" or "mac", choose] */
export function usePlayTarget() {
  const [choice, set] = useState(() => readPref(WHERE_PREF));
  const choose = (value) => {
    writePref(WHERE_PREF, value);
    set(value);
  };
  return [playTarget(store.pc, choice, onMac()), choose];
}

/** Start a game on the Mac. Another game on the PC is closed only on a second tap. */
export function useMacPlay(pc, onStarting) {
  const asked = useRef({ appid: null, at: 0 });
  return async (game) => {
    const other = inTheWay(pc, game.appid);
    const sure = asked.current.appid === game.appid && Date.now() - asked.current.at < SURE_MS;
    if (other && !sure) {
      asked.current = { appid: game.appid, at: Date.now() };
      toast(t("mac.replace", { name: other.name || t("games.unknown") }));
      return;
    }
    asked.current = { appid: null, at: 0 };
    navigator.vibrate?.(8);
    onStarting?.(game); // the remote says how it goes
    const play = (force) => {
      const now = store.pc?.pcs?.find((item) => item.id === pc.id) || pc; // the toast may be answered later
      return ask(pc, { action: "play", appid: game.appid, replace: !!inTheWay(now, game.appid), force }).catch(failed(() => play(true)));
    };
    await play(false);
  };
}

/** «Jugar en: Tele · Mac». Without a Mac paired, choosing it pairs one right there. */
export function WhereToPlay({ where, onChange }) {
  const why = whyNotMac(store.pc);
  const [pairing, setPairing] = useState(false);
  useEffect(() => {
    if (pairing && !why) {
      setPairing(false);
      onChange("mac");
    }
  }, [pairing, why]);
  const mac = () => (why === "none" ? setPairing(true) : onChange("mac"));
  return html`<div class="mac-where">
    <div class="es-where">
      <span>${t("mac.where")}</span>
      <span class="seg" role="group" aria-label=${t("mac.where")}>
        <button type="button" aria-pressed=${String(where === "tv" && !pairing)} onClick=${() => (setPairing(false), onChange("tv"))}><${Icon} name="tv" />${t("mac.where.tv")}</button>
        <button type="button" aria-pressed=${String(where === "mac" || pairing)} disabled=${why === "offline"} onClick=${mac}><${Icon} name="laptop" />Mac</button>
      </span>
    </div>
    ${why === "offline" && html`<small class="hint">${t("mac.offline", { name: macOf(store.pc).name })}</small>`}
    ${pairing && html`<${PairMac} onCancel=${() => setPairing(false)} />`}
  </div>`;
}

/** The one line to paste in the Mac's Terminal, with a code good for ten minutes. */
function PairMac({ onCancel }) {
  const [answer, setAnswer] = useState(null);
  const [copied, setCopied] = useState(false);
  const now = useNow(1000);
  const start = () =>
    post("api/mac/pairing", {})
      .then(setAnswer)
      .catch((error) => {
        toast(error.message);
        onCancel();
      });
  useEffect(() => {
    start();
  }, []);
  const left = answer ? Math.round(answer.until - now / 1000) : 0;
  const copy = () =>
    navigator.clipboard
      ?.writeText(answer.command)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
      })
      .catch(() => toast(answer.command));
  const cancel = () => {
    post("api/mac/pairing", undefined, "DELETE").catch(() => {});
    onCancel();
  };
  if (!answer) return null;
  return html`<div class="card pc-pair">
    <span class="appliance-icon"><${Icon} name="laptop" /></span>
    <h2>${t("mac.pair.title")}</h2>
    <p>${t("mac.pair.lead")}</p>
    ${left > 0 &&
    html`<div class="pc-command">
      <code>${answer.command}</code>
      <button type="button" class="btn small" onClick=${copy}><${Icon} name=${copied ? "check" : "copy"} />${t(copied ? "mac.copied" : "mac.copy")}</button>
    </div>`}
    <small class="hint" role="status">${left > 0 ? t("mac.pair.until", { time: clock(left) }) : t("mac.pair.expired")}</small>
    <div class="pc-row">
      ${left <= 0 && html`<button type="button" class="btn small" onClick=${start}><${Icon} name="refresh" />${t("mac.pair.again")}</button>`}
      <button type="button" class="btn small quiet" onClick=${cancel}><${Icon} name="x" />${t("mac.pair.cancel")}</button>
    </div>
  </div>`;
}

/** Seconds left to come back, counted here between what the PC says. */
function useLeft(left) {
  const until = useRef(null);
  const now = useNow(1000);
  const known = useRef(null);
  if (known.current !== left) {
    known.current = left;
    until.current = left == null ? null : Date.now() + left * 1000;
  }
  return until.current == null ? null : Math.max(0, Math.round((until.current - Math.max(now, Date.now())) / 1000));
}

/** The game on the Mac: getting ready, being played, waiting for somebody who left, or putting all back. */
export function MacGame({ pc }) {
  const game = macGame(store.pc, pc);
  const left = useLeft(game?.phase === "away" ? game.left : null);
  const [busy, setBusy] = useState(null);
  const [sure, setSure] = useState(false);
  const timer = useRef(null);
  const card = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const starting = game?.phase === "starting";
  const opened = !!game?.opened;
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!opened) return undefined;
    const wait = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(wait);
  }, [opened]);
  useEffect(() => {
    if (starting) card.current?.scrollIntoView({ block: "center" }); // it comes up above where the game was tapped
  }, [starting]);
  if (!game) return null;
  const { phase } = game;
  const run = (action, force = false) => {
    navigator.vibrate?.(8);
    setBusy(force ? "again" : action);
    ask(pc, { action, force })
      .catch(failed(() => run("resume", true)))
      .finally(() => setBusy(null));
  };
  const choose = (frames) => {
    if (frames === game.frames) return;
    navigator.vibrate?.(8);
    setBusy(frames);
    ask(pc, { action: "frames", appid: game.appid, frames })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  const close = () => {
    clearTimeout(timer.current);
    if (!sure && phase === "playing") {
      setSure(true);
      timer.current = setTimeout(() => setSure(false), 3000);
      return;
    }
    setSure(false);
    run("close");
  };
  const line = phase === "starting" ? t(`mac.step.${game.step}`) : phase === "away" ? t("mac.away", { time: clock(left ?? 0) }) : phase === "ending" ? t("mac.ending") : [t("mac.playing", { name: game.mac }), game.size].filter(Boolean).join(" · ");
  return html`<section ref=${card} class=${`mac-game ${phase}`} aria-label=${t("mac.card")}>
    <div class="game-now">
      <${Cover} pc=${pc} game=${game} small />
      <span class="game-now-text">
        <small role="status"><${Icon} name="laptop" />${line}</small>
        <b>${game.name}</b>
      </span>
    </div>
    ${phase === "away" && html`<span class="mac-left" aria-hidden="true"><i style=${`width:${Math.round(((left ?? 0) / AWAY_SECONDS) * 100)}%`}></i></span>`}
    ${(phase === "starting" || phase === "ending") && html`<span class="mac-left going" aria-hidden="true"><i></i></span>`}
    ${(phase === "away" || phase === "playing" || (opened && slow)) &&
    html`<div class="pc-row">
      ${phase === "away" && html`<button type="button" class="btn small mac-back" disabled=${!!busy} onClick=${() => run("resume")}><${Icon} name="play" />${t(busy === "resume" ? "mac.opening" : "mac.resume")}</button>`}
      ${phase !== "away" && html`<button type="button" class="btn small quiet" title=${t("mac.again.hint")} disabled=${!!busy} onClick=${() => run("resume", true)}><${Icon} name="refresh" />${t(busy === "again" ? "mac.opening" : "mac.again")}</button>`}
      ${phase === "playing" && game.picture && game.picture !== "light" && html`<button type="button" class="btn small quiet" title=${t("mac.lighter.hint")} disabled=${!!busy} onClick=${() => run("lighter")}><${Icon} name="wave" />${t(busy === "lighter" ? "mac.opening" : "mac.lighter")}</button>`}
      <button type="button" class=${`btn small quiet${sure ? " danger" : ""}`} disabled=${!!busy} onClick=${close}><${Icon} name="x" />${t(busy === "close" ? "games.closing" : sure ? "games.close.confirm" : phase === "away" ? "mac.close_now" : "games.close")}</button>
    </div>`}
    ${phase === "playing" && game.instead && html`<small class="hint" role="status">${t(`mac.instead.${game.instead}`)}</small>`}
    ${phase === "playing" &&
    html`<span class="seg mac-frames" role="group" aria-label=${t("mac.frames")}>
        ${FRAMES.map((frames) => html`<button type="button" key=${frames} aria-pressed=${String((FRAMES.includes(busy) ? busy : game.frames) === frames)} disabled=${!!busy} onClick=${() => choose(frames)}>${t(`mac.frames.${frames}`)}</button>`)}
      </span>
      ${game.frames !== "native" && html`<small class="hint" role="status">${t(game.lost ? `mac.frames.${game.lost}` : "mac.frames.hint")}</small>`}`}
  </section>`;
}

/** In the PC's settings: the Macs paired, with their Moonlight, and forgetting them. */
export function MacSettings() {
  const [sure, setSure] = useState(null);
  const [adding, setAdding] = useState(false);
  const macs = store.pc?.mac?.macs || [];
  const known = useRef(macs.length);
  useEffect(() => {
    if (macs.length > known.current) setAdding(false);
    known.current = macs.length;
  }, [macs.length]);
  const forget = (mac) => {
    if (sure !== mac.id) return setSure(mac.id);
    setSure(null);
    return post(`api/mac/${encodeURIComponent(mac.id)}`, undefined, "DELETE").catch((error) => toast(error.message));
  };
  const prefer = (mac, client) => post(`api/mac/${encodeURIComponent(mac.id)}`, { client }).catch((error) => toast(error.message));
  if (!store.pc?.mac) return null;
  return html`<div class="group-title"><span>${t("mac.settings")}</span></div>
    ${macs.map((mac) => {
      const { names, client, building, problem } = moonlights(mac);
      return html`<div class="mac-set" key=${mac.id}>
        <div class="pc-row">
          <small class="hint">${[mac.name, ...(names.length ? names : [t("mac.no_moonlight")]), t(mac.online ? "mac.on" : "mac.off")].join(" · ")}</small>
          <button type="button" class=${`btn small quiet${sure === mac.id ? " danger" : ""}`} onClick=${() => forget(mac)}><${Icon} name="trash" />${t(sure === mac.id ? "mac.forget.confirm" : "mac.forget")}</button>
        </div>
        ${client &&
        html`<div class="es-where">
          <span>${t("mac.first")}</span>
          <span class="seg" role="group" aria-label=${t("mac.first")}>
            ${CLIENTS.map((name) => html`<button type="button" key=${name} aria-pressed=${String(client === name)} onClick=${() => prefer(mac, name)}>${t(`mac.first.${name}`)}</button>`)}
          </span>
        </div>`}
        ${(building || problem) && html`<small class="hint" role="status">${building ? t("mac.building", { version: building }) : t("mac.problem", { version: problem })}</small>`}
        <${MacSignIn} mac=${mac} />
      </div>`;
    })}
    ${adding ? html`<${PairMac} onCancel=${() => setAdding(false)} />` : html`<div class="chips"><button type="button" class="chip" onClick=${() => setAdding(true)}><${Icon} name="plus" />${t(macs.length ? "mac.pair.other" : "mac.pair.title")}</button></div>`}`;
}
