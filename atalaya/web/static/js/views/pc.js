// The Windows PC plugged into a TV, as a part of that TV's block (views/tv.js; the server's pc.py and
// its agent in pc_agent/). While the TV shows the PC's input the TV's hero is the PC's (PcHero: what
// Chrome plays, play and pause, «Volver como estaba») and the TV's remote is the PC's (PcRemote: the
// video, the PC's volume, the screen). What is opened on it comes from the TV's «Esports» tab
// (views/esports.js) or from a pasted link. With no PC yet, the TV's panel pairs one: a one-time
// code in a PowerShell line (AddPc, Pairing).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { LiveMark, useNow } from "../blocks.js";
import { matchLine, matchOnAir, versus } from "../esports-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store, toast } from "../store.js";
import "../strings-pc.js";

export const pcsOf = () => store.pc?.pcs || [];
/** The PC plugged into this TV, if one is paired. */
export const pcOf = (appliance) => pcsOf().find((pc) => pc.tv === appliance.id) || null;
const api = (pc, what) => `api/pc/${encodeURIComponent(pc.id)}/${what}`;

/** Where what Chrome shows comes from: «Twitch», «YouTube», or its host. */
export function pcSite(pc) {
  const url = pc?.state?.page?.url || "";
  if (/twitch\.tv/i.test(url)) return "Twitch";
  if (/youtu\.?be/i.test(url)) return "YouTube";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

/** What Chrome shows, by its name: the page's title without the site's tail («lvpes - Twitch»). */
export function pcTitle(pc) {
  const page = pc?.state?.page;
  if (!page) return null;
  return (page.title || "").replace(/\s*[-–|]\s*(Twitch|YouTube)\s*$/i, "").replace(/^\(\d+\)\s*/, "").trim() || page.url || null;
}

/** What the PC is up to in a few words, for the TV's line: the stream on the TV, on, or off. */
export function pcSummary(pc) {
  if (!pc) return "";
  if (!pc.online) return t("pc.offline");
  const title = pcTitle(pc);
  if (title && pc.on_tv) return t("pc.playing", { title });
  return pc.on_tv ? t("pc.on_tv") : t("pc.online");
}

/** Put an address on the TV through its PC: the TV on the PC's input, Chrome at full screen. */
export async function watchOnPc(pc, url) {
  toast(t("pc.opening"));
  const answer = await post(api(pc, "watch"), { url });
  if (answer.tv_on === false) toast(t("pc.tv_off"));
  else if (answer.tv_on && !answer.input) toast(t("pc.no_input"));
  return answer;
}

// ---- pairing ------------------------------------------------------------------------------------

/** Ask for a one-time code: the TV's panel then shows the line to paste (Pairing). */
export function startPairing() {
  return post("api/pc/pairing", {})
    .then((answer) => {
      store.pc = { ...(store.pc || { pcs: [] }), pairing: { code: answer.code, until: answer.until }, command: answer.command };
    })
    .catch((error) => toast(error.message));
}

/** The TV panel's invitation, while no PC is paired. */
export function AddPc() {
  if (pcsOf().length || store.mode === "demo") return null;
  if (store.pc?.pairing) return html`<${Pairing} />`;
  return html`<div class="pc-add">
    <small>${t("pc.add.hint")}</small>
    <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="laptop" />${t("pc.add")}</button>
  </div>`;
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
  const now = useNow(1000);
  const left = pairing ? Math.max(0, Math.round(pairing.until - now / 1000)) : 0;
  const command = pairing && (store.pc.command || `irm http://${location.host}/pc/install.ps1?code=${pairing.code} | iex`);
  const cancel = () => post("api/pc/pairing", undefined, "DELETE").catch(() => {});
  return html`<div class="card pc-pair">
    <span class="appliance-icon"><${Icon} name="laptop" /></span>
    <h2>${t("pc.pair.title")}</h2>
    <p>${t("pc.pair.lead")}</p>
    ${left > 0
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
      : html`<small class="hint">${t("pc.pair.expired")}</small>
          <div class="pc-row">
            <button type="button" class="btn small" onClick=${startPairing}><${Icon} name="plus" />${t("pc.pair.again")}</button>
            <button type="button" class="btn small quiet" onClick=${cancel}><${Icon} name="x" />${t("pc.pair.cancel")}</button>
          </div>`}
  </div>`;
}

// ---- what the PC does ---------------------------------------------------------------------------

/** The PC's orders, each saying when it fails; `busy` names the one under way. */
export function usePc(pc) {
  const [busy, setBusy] = useState(null);
  const run = (path, body = {}, done = null) => {
    navigator.vibrate?.(8);
    setBusy(path);
    return post(api(pc, path), body)
      .then((answer) => {
        if (done) toast(done);
        return answer;
      })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  return {
    busy,
    media: (action) => post(api(pc, "media"), { action }).catch((error) => toast(error.message)),
    key: (key) => post(api(pc, "key"), { key }).catch((error) => toast(error.message)),
    back: () => run("back", {}, t("pc.back.done")),
    wake: () => run("wake", {}, t("pc.waking")),
    show: () =>
      run("show").then((answer) => {
        if (answer?.tv_on === false) toast(t("pc.tv_off"));
        else if (answer?.tv_on && !answer.input) toast(t("pc.no_input"));
      }),
    stash: () => run("stash"),
    close: () => run("close"),
  };
}

/** Whether there is something to put back: the TV as it was, windows put away, or Chrome open. */
const canGoBack = (pc) => !!(pc.before || pc.state?.stashed > 0 || pc.state?.page);

function BackButton({ pc, orders, small = false }) {
  if (!canGoBack(pc)) return null;
  return html`<button type="button" class=${`btn pc-back${small ? " small" : ""}`} disabled=${orders.busy === "back"} onClick=${orders.back}>
    <${Icon} name="repeat" />${t("pc.back")}
  </button>`;
}

/**
 * The TV's hero while it shows the PC: what Chrome plays (as the match it is, when the day's briefing
 * knows the broadcast), play and pause, and back as it was.
 */
export function PcHero({ pc }) {
  const orders = usePc(pc);
  const now = useNow();
  const page = pc.state?.page;
  const video = page?.video;
  const site = pcSite(pc);
  const stashed = pc.state?.stashed || 0;
  if (!page) {
    return html`<div class="tv-hero quiet pc-hero">
      <span class="appliance-icon"><${Icon} name="monitor" /></span>
      <div class="tv-hero-text">
        <b>${pc.name}</b>
        <small>${pc.online ? t("pc.idle") : t("pc.offline")}</small>
      </div>
      <${BackButton} pc=${pc} orders=${orders} small />
    </div>`;
  }
  const on = matchOnAir(page.url, now);
  const playing = !!video && !video.paused;
  return html`<div class=${`tv-hero playing pc-hero${playing ? " live" : ""}`}>
    <div class="tv-hero-main">
      <span class="tv-hero-open">
        <span class=${`tv-mark xl pc-mark ${(site || "").toLowerCase()}`}><${Icon} name=${site === "YouTube" ? "play" : "gamepad"} /></span>
        <span class="tv-hero-text">
          <small class="tv-hero-app"><span>${[t("pc.short"), site].filter(Boolean).join(" · ")}</span>${video?.live && html`<${LiveMark} />`}</small>
          <b>${on ? versus(on.match) : pcTitle(pc)}</b>
          <span>${on ? matchLine(on.match) : stashed > 0 ? (stashed === 1 ? t("pc.stashed.one") : t("pc.stashed", { n: stashed })) : ""}</span>
        </span>
      </span>
      ${video &&
      html`<button type="button" class=${`round tv-play big${playing ? " on" : ""}`} aria-label=${t("pc.key.play_pause")} title=${t("pc.key.play_pause")} onClick=${() => orders.media("play_pause")}>
        <${Icon} name=${playing ? "pause" : "play"} />
      </button>`}
    </div>
    <div class="tv-hero-foot pc-hero-foot"><${BackButton} pc=${pc} orders=${orders} small /></div>
  </div>`;
}

// The computer's keys that drive the PC's video while its remote is on screen.
const KEYBOARD = { " ": "play_pause", ArrowLeft: "back10", ArrowRight: "fwd10", m: "mute", f: "fullscreen" };

/**
 * The TV's remote while it drives the PC: the video Chrome shows, the PC's own volume and its
 * screen. With the PC off it offers to wake it; with the TV elsewhere, to put the PC on it.
 */
export function PcRemote({ pc }) {
  const orders = usePc(pc);
  const page = pc.state?.page;
  const video = page?.video;
  useEffect(() => {
    if (!page) return undefined;
    const onKey = (event) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const action = KEYBOARD[event.key];
      if (!action || event.target?.closest?.("input, textarea, select, [contenteditable]")) return;
      if (event.key === " " && event.target?.closest?.("button, a")) return;
      event.preventDefault();
      orders.media(action);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [pc.id, !!page]);
  const round = (action, icon, label, extra = "") =>
    html`<button type="button" class=${`pad-key round ${extra}`} aria-label=${label} title=${label} onClick=${() => orders.media(action)}><${Icon} name=${icon} /></button>`;
  if (!pc.online) {
    return html`<div class="tv-remote-off">
      <span class="appliance-icon"><${Icon} name="monitor" /></span>
      <small>${t("pc.offline")}</small>
      ${pc.wakes && html`<button type="button" class="btn small" disabled=${orders.busy === "wake"} onClick=${orders.wake}><${Icon} name="power" />${t("pc.wake")}</button>`}
    </div>`;
  }
  return html`<div class="pc-remote">
    ${!pc.on_tv &&
    html`<div class="tv-remote-off">
      <span class="appliance-icon"><${Icon} name="monitor" /></span>
      <small>${t("pc.not_on_tv")}</small>
      <button type="button" class="btn small" disabled=${orders.busy === "show"} onClick=${orders.show}><${Icon} name="input" />${t("pc.show")}</button>
    </div>`}
    ${page
      ? html`<div class="pc-transport">
            ${round("back10", "rewind", t("pc.key.back10"))}
            ${round("play_pause", video && !video.paused ? "pause" : "play", t("pc.key.play_pause"), "big")}
            ${round("fwd10", "forward", t("pc.key.fwd10"))}
          </div>
          <div class="chips pc-more">
            <button type="button" class="chip" aria-pressed=${String(!!video?.muted)} onClick=${() => orders.media("mute")}><${Icon} name=${video?.muted ? "mute" : "volume"} />${t("pc.key.mute")}</button>
            <button type="button" class="chip" onClick=${() => orders.media("fullscreen")}><${Icon} name="monitor" />${t("pc.key.fullscreen")}</button>
            ${video?.live && html`<button type="button" class="chip" onClick=${() => orders.media("live")}><${Icon} name="antenna" />${t("pc.key.live")}</button>`}
          </div>
          <small class="hint tv-keys-hint">${t("pc.remote.keys")}</small>`
      : html`<small class="hint pc-note">${t("pc.nothing")}</small>`}
    <div class="pc-volume">
      <small>${t("pc.volume.pc")}</small>
      <div class="pc-steps" role="group" aria-label=${t("pc.volume.pc")}>
        <button type="button" class="round" aria-label=${t("pc.key.down")} title=${t("pc.key.down")} onClick=${() => orders.key("volume_down")}><${Icon} name="minus" /></button>
        <button type="button" class="round" aria-label=${t("pc.key.mute")} title=${t("pc.key.mute")} onClick=${() => orders.key("volume_mute")}><${Icon} name="mute" /></button>
        <button type="button" class="round" aria-label=${t("pc.key.up")} title=${t("pc.key.up")} onClick=${() => orders.key("volume_up")}><${Icon} name="plus" /></button>
      </div>
    </div>
    <div class="pc-row pc-screen">
      <button type="button" class="btn small" disabled=${orders.busy === "stash"} onClick=${orders.stash}><${Icon} name="layers" />${t("pc.desktop")}</button>
      ${page && html`<button type="button" class="btn small quiet" disabled=${orders.busy === "close"} onClick=${orders.close}><${Icon} name="x" />${t("pc.close")}</button>`}
      ${!pc.on_tv && html`<${BackButton} pc=${pc} orders=${orders} small />`}
    </div>
  </div>`;
}

/** The PC's own settings, folded under its remote: its input on the TV, its version, forgetting it. */
export function PcSettings({ pc }) {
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
    <summary><${Icon} name="settings" />${t("pc.settings", { name: pc.name })}</summary>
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
