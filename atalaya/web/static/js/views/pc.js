// Casa › PC: the Windows PC on the TV (pc.py, and its agent in pc_agent/). Its hero says whether it
// is on and what it shows, with «Volver como estaba»; «Esports» lists what is live in LoL, chess
// and StarCraft II (esports.py) and opens any link; «Mando» drives the video Chrome shows, the
// volume and the screen. With no PC yet, the panel pairs one: a one-time code in a PowerShell line.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { readPref, store, toast, writePref } from "../store.js";
import "../strings-pc.js";
import { TvVolume } from "./tv.js";

const GAMES = ["lol", "chess", "sc2"];
const GAME_PREF = "pc.game";
const REFRESH_MS = 90_000;
const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);

export const pcsOf = () => store.pc?.pcs || [];
const api = (pc, what) => `api/pc/${encodeURIComponent(pc.id)}/${what}`;
const compact = (n) => new Intl.NumberFormat(document.documentElement.lang || "es", { notation: "compact", maximumFractionDigits: 1 }).format(n);

/** What the PC shows in a few words: the stream on the TV, on, or off. */
export function pcSummary(pc) {
  if (!pc) return "";
  if (!pc.online) return t("pc.offline");
  const title = pc.state?.page?.title;
  if (title && pc.on_tv) return t("pc.playing", { title });
  return pc.on_tv ? t("pc.on_tv") : t("pc.online");
}

/** Ask for a one-time code and go to the panel, where the line to paste is shown. */
export function startPairing() {
  return post("api/pc/pairing", {})
    .then((answer) => {
      store.pc = { ...(store.pc || { pcs: [] }), pairing: { code: answer.code, until: answer.until }, command: answer.command };
      location.hash = "#/casa/pc";
    })
    .catch((error) => toast(error.message));
}

/** The TV panel's invitation, while no PC is paired. */
export function AddPc() {
  if (pcsOf().length || store.mode === "demo") return null;
  return html`<div class="pc-add">
    <small>${t("pc.add.hint")}</small>
    <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="laptop" />${t("pc.add")}</button>
  </div>`;
}

function useNow(every = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

function Copyable({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = () =>
    navigator.clipboard
      ?.writeText(text)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1800);
      })
      .catch(() => toast(text));
  return html`<div class="pc-command">
    <code>${text}</code>
    <button type="button" class="btn small" onClick=${copy}><${Icon} name=${copied ? "check" : "copy"} />${t(copied ? "pc.copied" : "pc.copy")}</button>
  </div>`;
}

/** No PC yet: the one line to paste in PowerShell, with a code good for ten minutes. */
function Pairing() {
  const pairing = store.pc?.pairing;
  const now = useNow();
  const left = pairing ? Math.max(0, Math.round(pairing.until - now / 1000)) : 0;
  const command = pairing && (store.pc.command || `irm http://${location.host}/pc/install.ps1?code=${pairing.code} | iex`);
  const cancel = () => post("api/pc/pairing", undefined, "DELETE").catch(() => {});
  return html`<div class="card pc-pair">
    <span class="appliance-icon"><${Icon} name="laptop" /></span>
    <h2>${t("pc.pair.title")}</h2>
    <p>${t("pc.pair.lead")}</p>
    ${pairing && left > 0
      ? html`<ol>
            <li>${t("pc.pair.step1")}</li>
            <li>${t("pc.pair.step2")}<${Copyable} text=${command} /></li>
            <li>${t("pc.pair.step3")}</li>
          </ol>
          <small class="hint">${t("pc.pair.until", { time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` })}</small>
          <div class="pc-row">
            <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="refresh" />${t("pc.pair.again")}</button>
            <button type="button" class="btn small quiet" onClick=${cancel}><${Icon} name="x" />${t("pc.pair.cancel")}</button>
          </div>`
      : html`${pairing && html`<small class="hint">${t("pc.pair.expired")}</small>`}
          <button type="button" class="btn" onClick=${startPairing}><${Icon} name="plus" />${t(pairing ? "pc.pair.again" : "pc.pair.make")}</button>`}
  </div>`;
}

function Hero({ pc, busy, onBack, onWake }) {
  const stashed = pc.state?.stashed || 0;
  const shows = !!pc.state?.page;
  return html`<header class=${`card pc-hero${pc.online ? " on" : ""}${pc.on_tv && shows ? " pc-live" : ""}`}>
    <span class="appliance-icon"><${Icon} name="monitor" /></span>
    <div class="pc-hero-text">
      <b>${pc.name}</b>
      <small>${pcSummary(pc)}</small>
      ${stashed > 0 && html`<small class="pc-stashed">${stashed === 1 ? t("pc.stashed.one") : t("pc.stashed", { n: stashed })}</small>`}
    </div>
    <div class="pc-hero-actions">
      ${!pc.online && pc.wakes && html`<button type="button" class="btn small" disabled=${busy} onClick=${onWake}><${Icon} name="power" />${t("pc.wake")}</button>`}
      ${(pc.before || stashed > 0 || shows) &&
      html`<button type="button" class="btn pc-back" disabled=${busy} onClick=${onBack}><${Icon} name="repeat" />${t("pc.back")}</button>`}
    </div>
  </header>`;
}

function StreamCard({ item, busy, onOpen }) {
  const [broken, setBroken] = useState(false);
  return html`<button type="button" class=${`pc-stream ${item.platform}${busy ? " busy" : ""}`} onClick=${() => onOpen(item.url)} disabled=${busy}>
    <span class="pc-thumb">
      ${item.thumb && !broken ? html`<img src=${item.thumb} alt="" loading="lazy" onError=${() => setBroken(true)} />` : html`<${Icon} name=${item.platform === "youtube" ? "play" : "gamepad"} />`}
      ${item.live ? html`<span class="pc-badge live">${t("pc.live")}${item.viewers ? ` · ${compact(item.viewers)}` : ""}</span>` : html`<span class="pc-badge">${t("pc.channel")}</span>`}
      <span class=${`pc-platform ${item.platform}`}>${item.platform === "youtube" ? "YouTube" : "Twitch"}</span>
    </span>
    <span class="pc-stream-text">
      <b>${item.name}</b>
      ${item.title && html`<small>${item.title}</small>`}
    </span>
  </button>`;
}

function useEsports(game) {
  const [found, setFound] = useState({});
  useEffect(() => {
    let alive = true;
    const load = () =>
      getJson(`api/pc/esports?game=${game}`)
        .then((answer) => alive && setFound((all) => ({ ...all, [game]: answer })))
        .catch((error) => alive && setFound((all) => ({ ...all, [game]: { items: [], error: error.message } })));
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [game]);
  return found[game];
}

function Esports({ pc, opening, onOpen }) {
  const [game, setGame] = useState(() => (GAMES.includes(readPref(GAME_PREF)) ? readPref(GAME_PREF) : "lol"));
  const [link, setLink] = useState("");
  const found = useEsports(game);
  const choose = (name) => {
    writePref(GAME_PREF, name);
    setGame(name);
  };
  const submit = (event) => {
    event.preventDefault();
    if (link.trim()) onOpen(link.trim());
  };
  return html`<div class="pc-esports">
    <div class="chips pc-games" role="group">
      ${GAMES.map(
        (name) => html`<button type="button" class="chip" aria-pressed=${String(name === game)} onClick=${() => choose(name)}><${Icon} name="gamepad" />${t(`pc.game.${name}`)}</button>`,
      )}
    </div>
    <form class="pc-link" onSubmit=${submit}>
      <label class="tv-field">
        <${Icon} name="globe" />
        <input type="url" inputmode="url" value=${link} placeholder=${t("pc.link")} aria-label=${t("pc.link")} autocomplete="off" onInput=${(event) => setLink(event.target.value)} />
      </label>
      <button type="submit" class="btn small" disabled=${!link.trim() || !!opening || !pc.online}><${Icon} name="play" />${t("pc.open")}</button>
    </form>
    ${!found
      ? html`<small class="hint pc-note">${t("pc.loading")}</small>`
      : html`${found.items?.length
            ? html`<div class="pc-streams">${found.items.map((item) => html`<${StreamCard} key=${item.id} item=${item} busy=${opening === item.url || !pc.online} onOpen=${onOpen} />`)}</div>`
            : html`<div class="card empty"><span>${found.error || t("pc.none")}</span></div>`}
          ${found.twitch === false && html`<small class="hint pc-note">${t("pc.no_twitch")}</small>`}`}
  </div>`;
}

function Remote({ pc, tvEntity }) {
  const video = pc.state?.page?.video;
  const send = (path, body) => {
    navigator.vibrate?.(8);
    return post(api(pc, path), body).catch((error) => toast(error.message));
  };
  const media = (action) => send("media", { action });
  const key = (name) => send("key", { key: name });
  const tv = tvEntity ? store.states[tvEntity] : null;
  const round = (action, icon, label, extra = "") =>
    html`<button type="button" class=${`pad-key round ${extra}`} aria-label=${label} title=${label} onClick=${() => media(action)}><${Icon} name=${icon} /></button>`;
  return html`<div class="pc-remote">
    ${pc.state?.page
      ? html`<div class="pc-now"><${Icon} name="tv" /><span>${pc.state.page.title || pc.state.page.url}</span></div>`
      : html`<small class="hint pc-note">${t("pc.nothing")}</small>`}
    ${pc.state?.page &&
    html`<div class="pc-transport">
      ${round("back10", "rewind", t("pc.key.back10"))}
      ${round("play_pause", video && !video.paused ? "pause" : "play", t("pc.key.play_pause"), "big")}
      ${round("fwd10", "forward", t("pc.key.fwd10"))}
    </div>
    <div class="chips pc-more">
      <button type="button" class="chip" aria-pressed=${String(!!video?.muted)} onClick=${() => media("mute")}><${Icon} name=${video?.muted ? "mute" : "volume"} />${t("pc.key.mute")}</button>
      <button type="button" class="chip" onClick=${() => media("fullscreen")}><${Icon} name="monitor" />${t("pc.key.fullscreen")}</button>
      ${video?.live && html`<button type="button" class="chip" onClick=${() => media("live")}><${Icon} name="antenna" />${t("pc.key.live")}</button>`}
    </div>`}
    ${tv && TV_ON.has(tv.s) && html`<div class="group-title"><span>${t("pc.volume.tv")}</span></div><${TvVolume} entity=${tvEntity} media=${tv.a || {}} />`}
    <div class="group-title"><span>${t("pc.volume.pc")}</span></div>
    <div class="chips">
      <button type="button" class="chip" onClick=${() => key("volume_down")}><${Icon} name="minus" /></button>
      <button type="button" class="chip" onClick=${() => key("volume_mute")}><${Icon} name="mute" /></button>
      <button type="button" class="chip" onClick=${() => key("volume_up")}><${Icon} name="plus" /></button>
    </div>
    <div class="pc-row pc-screen">
      <button type="button" class="btn small" onClick=${() => send("stash", {})}><${Icon} name="layers" />${t("pc.desktop")}</button>
      ${pc.state?.page && html`<button type="button" class="btn small quiet" onClick=${() => send("close", {})}><${Icon} name="x" />${t("pc.close")}</button>`}
    </div>
  </div>`;
}

function Settings({ pc }) {
  const [sure, setSure] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const settle = (body) => post(`api/pc/${encodeURIComponent(pc.id)}`, body, "PUT").catch((error) => toast(error.message));
  const forget = () => {
    if (!sure) {
      setSure(true);
      timer.current = setTimeout(() => setSure(false), 3000);
      return;
    }
    post(`api/pc/${encodeURIComponent(pc.id)}`, undefined, "DELETE").catch((error) => toast(error.message));
  };
  return html`<details class="pc-settings">
    <summary><${Icon} name="settings" />${t("pc.settings")}</summary>
    <div class="group-title"><span>${t("pc.input")}</span></div>
    ${pc.inputs?.length
      ? html`<div class="chips">
          ${pc.inputs.map((name) => html`<button type="button" class="chip" aria-pressed=${String(name === pc.input)} onClick=${() => settle({ input: name })}><${Icon} name="input" />${name}</button>`)}
        </div>`
      : html`<small class="hint">${t("pc.input.none")}</small>`}
    <div class="pc-row">
      ${pc.version && html`<small class="hint">${t("pc.version", { version: pc.version })}</small>`}
      <button type="button" class=${`btn small quiet${sure ? " danger" : ""}`} onClick=${forget}><${Icon} name="trash" />${t(sure ? "pc.forget.confirm" : "pc.forget")}</button>
    </div>
  </details>`;
}

export function PcPanel() {
  const pc = pcsOf()[0] || null;
  const [pane, setPane] = useState(() => (pc?.state?.page ? "remote" : "esports"));
  const [opening, setOpening] = useState(null);
  const [busy, setBusy] = useState(false);
  if (!pc) return html`<div class="pc"><${Pairing} /></div>`;
  const tv = (store.appliances || []).find((item) => item.id === pc.tv);
  const open = (url) => {
    if (opening) return;
    setOpening(url);
    toast(t("pc.opening"));
    post(api(pc, "watch"), { url })
      .then((answer) => {
        if (answer.tv_on === false) toast(t("pc.tv_off"));
        else if (answer.tv_on && !answer.input) toast(t("pc.no_input"));
        setPane("remote");
      })
      .catch((error) => toast(error.message))
      .finally(() => setOpening(null));
  };
  const run = (path, done) => {
    setBusy(true);
    post(api(pc, path), {})
      .then(() => done && toast(done))
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return html`<div class="pc">
    <${Hero} pc=${pc} busy=${busy} onBack=${() => run("back", t("pc.back.done"))} onWake=${() => run("wake", t("pc.waking"))} />
    <div class="seg tv-tabs pc-tabs" role="tablist">
      ${["esports", "remote"].map(
        (name) => html`<button type="button" role="tab" aria-selected=${String(pane === name)} aria-pressed=${String(pane === name)} onClick=${() => setPane(name)}>
          <${Icon} name=${name === "esports" ? "gamepad" : "remote"} />${t(`pc.pane.${name}`)}
        </button>`,
      )}
    </div>
    <section class="card pc-pane" role="tabpanel">
      ${pane === "esports" ? html`<${Esports} pc=${pc} opening=${opening} onOpen=${open} />` : html`<${Remote} pc=${pc} tvEntity=${tv?.roles?.media} />`}
    </section>
    <${Settings} pc=${pc} />
  </div>`;
}
