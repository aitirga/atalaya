// A video on the Mac's own screen (the server's macs.py, its agent's video.py): what Esports and the channels
// open there, whatever device it is asked from, and the card that drives it from here: pause, jumps, the Mac's
// volume, without spoilers or as it is, and closing it. Where it plays is chosen in WhereToWatch (esports.js).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { macVideo } from "../mac-play.js";
import { store, toast } from "../store.js";
import "../strings-mac.js";
import "../strings-pc.js";
import { behindWords, pcSite, pcTitle } from "./pc.js";
import { SessionCard, usePlaying } from "./session-jumps.js";

const VOLUME_STEP = 10;
const RATES = [1, 1.25, 1.5, 2];
const api = (mac, what) => `api/mac/${encodeURIComponent(mac.id)}/${what}`;
let asked = false; // this device has just put something there: its card comes into view

/** What came of putting a video on: said only when there is something to do about it. */
function told(answer, shield) {
  const opened = answer?.opened;
  if (opened?.locked) toast(t("mac.video.locked"));
  else if (shield && opened?.fullscreen === false) toast(t("mac.video.not_started"));
  return answer;
}

/** Put an address on the Mac at full screen (`shield`: the video alone). */
export function watchOnMac(mac, url, { shield = false } = {}) {
  toast(t("mac.video.opening", { name: mac.name }));
  asked = true;
  return post(api(mac, "watch"), { url, shield }).then((answer) => told(answer, shield));
}

/** A video on the Mac from a moment: moved there when it is the one on, else opened there. */
export function seekOnMac(mac, url, at, shield = true) {
  asked = true;
  return post(api(mac, "seek_to"), { url, at, shield }).then((answer) => told(answer, shield));
}

/** Sign in to YouTube in that Chrome, once: its own window opens on the Mac. */
export function MacSignIn({ mac }) {
  const [busy, setBusy] = useState(false);
  if (!mac.online || !mac.chrome) return null;
  const open = () => {
    setBusy(true);
    post(api(mac, "video"), { do: "signin" })
      .then(() => toast(t("mac.video.signin.done", { name: mac.name })))
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  return html`<div class="pc-row mac-signin">
    <small class="hint">${t("mac.video.signin.hint")}</small>
    <button type="button" class="btn small quiet" disabled=${busy} onClick=${open}><${Icon} name="user" />${t("mac.video.signin")}</button>
  </div>`;
}

/** What plays on the Mac, and its remote. Nothing when nothing does. */
export function MacVideo() {
  const on = store.guest ? null : macVideo(store.pc);
  const card = useRef(null);
  const [busy, setBusy] = useState(null);
  const url = on?.page.url;
  const playing = usePlaying(url); // a day of a championship: its matches to jump between
  useEffect(() => {
    if (!url || !asked) return;
    asked = false;
    card.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [url]);
  if (!on) return null;
  const { mac, page } = on;
  const video = page.video || null;
  const shown = { state: { page } }; // as a PC's page is read
  const seekable = !!video && !video.ad;
  const sound = page.sound ?? video?.volume ?? null;
  const send = (body, name = body.do) => {
    if (busy) return;
    navigator.vibrate?.(8);
    setBusy(name);
    post(api(mac, "video"), body)
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  // Another moment, or another day or casters, without leaving the shield it has on.
  const go = (to, at) => {
    if (busy) return;
    setBusy("go");
    (at === null ? watchOnMac(mac, to, { shield: page.shield !== false }) : seekOnMac(mac, to, at, page.shield !== false))
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  const louder = (by) => ({ do: "volume", level: Math.max(0, Math.min(100, Math.round((sound + by) / VOLUME_STEP) * VOLUME_STEP)) });
  const key = (name, icon, label, body, extra = "") =>
    html`<button type="button" key=${name} class=${`round ${extra}`} aria-label=${label} title=${label} onClick=${() => send(body, name)}><${Icon} name=${icon} /></button>`;
  const jump = (seconds) => {
    const size = `${Math.abs(seconds)} s`;
    return html`<button type="button" class=${`pc-jump${seconds > 0 ? " fwd" : ""}`} aria-label=${t(seconds > 0 ? "pc.jump.fwd" : "pc.jump.back", { size })} onClick=${() => send({ do: "seek", by: seconds })}>${seconds > 0 ? "+" : "−"}${size}</button>`;
  };
  const behind = behindWords(video);
  const state = page.blocked === "offline" ? t("mac.video.offline")
    : page.blocked ? t("mac.video.not_started")
    : video?.ad ? t("pc.ad")
    : behind ? t("pc.live_behind", { time: behind })
    : video?.live ? t("blocks.live") : null;
  return html`<section ref=${card} class="mac-game mac-video" aria-label=${t("mac.video.card", { name: mac.name })}>
    <div class="mac-video-head">
      <span class="game-now-text">
        <small role="status"><${Icon} name="laptop" />${[t("mac.playing", { name: mac.name }), pcSite(shown), state].filter(Boolean).join(" · ")}</small>
        <b>${pcTitle(shown)}</b>
      </span>
      ${key("close", "x", t("mac.video.close"), { do: "close" }, "mac-video-close")}
    </div>
    <div class="mac-video-keys">
      ${seekable && jump(-30)}${seekable && jump(-10)}
      ${key("play", video?.ended ? "repeat" : video && !video.paused ? "pause" : "play", t(video?.ended ? "pc.replay" : "pc.key.play_pause"), { do: "media", action: "play_pause" }, "big")}
      ${seekable && jump(10)}${seekable && jump(30)}
    </div>
    <div class="mac-video-more">
      ${sound !== null && html`<span class="mac-volume" role="group" aria-label=${t("mac.video.volume")}>
        ${key("down", "minus", t("mac.video.volume.down"), louder(-VOLUME_STEP))}
        <output><${Icon} name=${sound === 0 || video?.muted ? "mute" : "volume"} />${sound}</output>
        ${key("up", "plus", t("mac.video.volume.up"), louder(VOLUME_STEP))}
      </span>`}
      <button type="button" class="chip" aria-pressed=${String(!!page.shield)} title=${t("mac.video.shield.hint")} onClick=${() => send({ do: "shield", on: !page.shield })}><${Icon} name=${page.shield ? "eyeoff" : "eye"} />${t("pc.shield")}</button>
      ${video?.live && (behind || video.paused) && html`<button type="button" class="chip" onClick=${() => send({ do: "media", action: "live" })}><${Icon} name="antenna" />${t("pc.key.live")}</button>`}
      ${seekable && !video.live && html`<button type="button" class="chip" title=${t("pc.speed")} aria-label=${`${t("pc.speed")}: ${video.rate || 1}×`} onClick=${() => send({ do: "speed", rate: RATES[(RATES.indexOf(video.rate || 1) + 1) % RATES.length] })}>${String(video.rate || 1).replace(".", ",")}×</button>`}
    </div>
    <${SessionCard} video=${video} playing=${playing} busy=${!!busy} onJump=${go} onSwitch=${go} />
  </section>`;
}
