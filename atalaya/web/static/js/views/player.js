// The player inside the page: what Esports opens on this device instead of on the TV's PC (views/pc.js).
// Each device chooses where things play (whereToWatch: the TV or here), and a device without a PC on
// its TV always plays here. A YouTube or Twitch link plays in a layer over the whole app (embed.js
// turns the link into the site's own player); anything else opens as a link, like before.
//
// Without spoilers (what Esports opens), YouTube plays without its own bar, so nothing says how long the
// video is: the layer has the remote's jumps and pause instead, talking to YouTube's player through
// its messages (enablejsapi, no script of theirs on the page), and covers the end, where YouTube
// suggests other videos. Twitch shows its own player as it is. On a phone turned sideways the video
// takes the whole screen.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { embedOf, linkOf } from "../embed.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, readPref, refresh, store, writePref } from "../store.js";
import "../strings-player.js";

const WHERE_PREF = "watch.where"; // "tv" or "here", for this device
const INLINE_PREF = "watch.iphone.inline";
const SIZE_PREF = "watch.youtube.size";
const YOUTUBE_ORIGIN = "https://www.youtube-nocookie.com";
const JUMPS = [-30, -10, 10, 30];
const LISTEN_MS = 250; // YouTube's player starts telling its state once asked; asked again until it does
const LISTEN_TRIES = 40;

/** Where this device plays what Esports opens: "tv" (through the TV's PC) or "here". */
export const whereToWatch = () => (readPref(WHERE_PREF) === "here" ? "here" : "tv");

export function setWhereToWatch(where) {
  writePref(WHERE_PREF, where === "here" ? "here" : null);
  refresh();
}

/** «En el móvil» on a phone or a tablet, «Aquí» on a computer. */
export const hereName = () => t(matchMedia("(pointer: coarse)").matches ? "player.where.phone" : "player.where.here");

let active = null; // the open player's controls, for seekHere

/**
 * Play a link in the layer. `link` is what opens outside when it has no player here (a YouTube channel,
 * another site) or when Twitch will not play on this page. Says whether it plays here.
 */
export function playHere(url, { at = null, shield = false, link = url } = {}) {
  const embed = embedOf(url, {
    page: location, at, shield, lang: effectiveLang(), userAgent: navigator.userAgent,
    inline: shield && readPref(INLINE_PREF) === "yes",
  });
  if (!embed) {
    window.open(link, "_blank", "noopener");
    return false;
  }
  store.player = { key: Date.now(), url, link, embed, shield, at };
  refresh();
  return true;
}

/** A moment inside a video: moved there when it is the one playing here (YouTube), else opened there. */
export function seekHere(url, at, options = {}) {
  const now = store.player && linkOf(store.player.url);
  const wanted = linkOf(url);
  if (active && now && wanted && now.site === "youtube" && now.video === wanted.video) {
    active.seek(at);
    return true;
  }
  return playHere(url, { ...options, at });
}

export function closePlayer() {
  store.player = null;
  refresh();
}

/** The layer, while something plays here (drawn once by main.js). */
export function Player() {
  const player = store.player;
  return player ? html`<${PlayerLayer} key=${player.key} player=${player} />` : null;
}

const jumpLabel = (seconds) => `${Math.abs(seconds)} s`;

function PlayerLayer({ player }) {
  const { embed, shield, link } = player;
  const youtube = embed.site === "youtube";
  const layer = useRef(null);
  const frame = useRef(null);
  const canZoom = youtube && !embed.iphone;
  const [fill, setFill] = useState(() => canZoom && readPref(SIZE_PREF) !== "fit");
  const [fullscreen, setFullscreen] = useState(false);
  const [canFullscreen, setCanFullscreen] = useState(!!document.fullscreenEnabled);
  const toggleSize = () => {
    writePref(SIZE_PREF, fill ? "fit" : null);
    setFill(!fill);
  };
  const toggleFullscreen = async () => {
    try {
      if (document.fullscreenElement === layer.current) await document.exitFullscreen();
      else await layer.current.requestFullscreen();
    } catch {
      // The browser can decline fullscreen even when the API is present.
      setCanFullscreen(false);
    }
  };
  const time = useRef(player.at ?? linkOf(player.url)?.at ?? 0);
  // iOS may show the remaining time. Keep the in-page controls available
  // for matches and carry the current position across an explicit switch.
  const switchPlayer = () => {
    writePref(INLINE_PREF, embed.native ? "yes" : null);
    playHere(player.url, { at: time.current, shield, link });
  };
  const heardOnce = useRef(false);
  const [state, setState] = useState(-1); // YouTube's: -1 not started, 0 ended, 1 playing, 2 paused, 3 loading
  const site = youtube ? "YouTube" : "Twitch";
  const title = [site, embed.channel].filter(Boolean).join(" · ");

  const send = (func, ...args) => frame.current?.contentWindow?.postMessage(JSON.stringify({ event: "command", func, args }), YOUTUBE_ORIGIN);
  const seek = (at) => {
    time.current = Math.max(0, at);
    send("seekTo", time.current, true);
    send("playVideo");
  };

  useEffect(() => {
    document.documentElement.classList.add("playing");
    const key = (event) => event.key === "Escape" && !document.fullscreenElement && closePlayer();
    const screenChanged = () => setFullscreen(document.fullscreenElement === layer.current);
    document.addEventListener("fullscreenchange", screenChanged);
    addEventListener("keydown", key);
    return () => {
      document.documentElement.classList.remove("playing");
      removeEventListener("keydown", key);
      document.removeEventListener("fullscreenchange", screenChanged);
    };
  }, []);

  useEffect(() => {
    if (!youtube) return undefined;
    const heard = (event) => {
      if (event.origin !== YOUTUBE_ORIGIN || event.source !== frame.current?.contentWindow) return;
      let data;
      try {
        data = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
      } catch {
        return;
      }
      heardOnce.current = true;
      const info = data?.info;
      if (!info || typeof info !== "object") return;
      if (typeof info.currentTime === "number") time.current = info.currentTime;
      if (typeof info.playerState === "number") setState(info.playerState);
    };
    addEventListener("message", heard);
    active = { seek };
    return () => {
      removeEventListener("message", heard);
      active = null;
    };
  }, []);

  // YouTube's player tells its state (the moment, playing or not) once it is asked to.
  const loaded = () => {
    if (!youtube) return;
    let tries = 0;
    const ask = () => {
      if (heardOnce.current || tries++ > LISTEN_TRIES || !frame.current) return;
      frame.current.contentWindow?.postMessage(JSON.stringify({ event: "listening", id: player.key, channel: "widget" }), YOUTUBE_ORIGIN);
      setTimeout(ask, LISTEN_MS);
    };
    ask();
  };

  const playing = state === 1 || state === 3;
  const modeButton = () => embed.iphone && shield && html`<button type="button" class="player-btn player-mode" onClick=${switchPlayer}>
    <${Icon} name=${embed.native ? "eyeoff" : "expand"} />
    ${t(embed.native ? "player.shield" : "player.iphone")}
  </button>`;
  const screenLabel = t(fullscreen ? "player.window" : "player.fullscreen");
  const screenButton = () => embed.src && !embed.native && canFullscreen && html`<button type="button" class="player-btn player-screen" onClick=${toggleFullscreen}
    aria-label=${screenLabel} title=${screenLabel}>
    <${Icon} name=${fullscreen ? "shrink" : "expand"} />
  </button>`;
  const outside = html`<a class="player-btn" href=${link} target="_blank" rel="noopener" aria-label=${t("player.outside", { site })} title=${t("player.outside", { site })}>
    <${Icon} name="external" />
  </a>`;

  return html`<div ref=${layer} class=${`player ${embed.site}${fill ? " fill" : ""}`} role="dialog" aria-modal="true" aria-label=${title}>
    <header class="player-bar">
      <button type="button" class="player-btn" aria-label=${t("player.close")} title=${t("player.close")} onClick=${closePlayer}><${Icon} name="down" /></button>
      <span class=${`player-mark ${embed.site}`} aria-hidden="true"><${Icon} name=${youtube ? "play" : "gamepad"} /></span>
      <span class="player-title">
        <b>${title}</b>
        ${shield && youtube && !embed.native && html`<small><${Icon} name="eyeoff" />${t("player.shield")}</small>`}
      </span>
      ${modeButton()}
      ${screenButton()}
      ${outside}
    </header>
    <div class="player-stage">
      ${embed.src
        ? html`<iframe
            ref=${frame}
            src=${embed.src}
            title=${title}
            allow="autoplay; fullscreen; encrypted-media; picture-in-picture"
            referrerpolicy="strict-origin-when-cross-origin"
            onLoad=${loaded}
          ></iframe>`
        : html`<div class="player-blocked">
            <span class=${`player-mark big ${embed.site}`} aria-hidden="true"><${Icon} name="gamepad" /></span>
            <p>${t("player.twitch_http")}</p>
            <a class="btn" href=${link} target="_blank" rel="noopener"><${Icon} name="external" />${t("player.outside", { site })}</a>
            <small>${t("player.twitch_http.hint")}</small>
          </div>`}
      ${youtube &&
      shield &&
      state === 0 &&
      html`<div class="player-ended">
        <b>${t("player.ended")}</b>
        <button type="button" class="btn" onClick=${() => seek(0)}><${Icon} name="repeat" />${t("player.again")}</button>
      </div>`}
      <div class=${`player-float${playing ? " playing" : ""}`}>
        <button type="button" class="player-btn" aria-label=${t("player.close")} title=${t("player.close")} onClick=${closePlayer}><${Icon} name="x" /></button>
        ${modeButton()}
        ${canZoom && state !== 0 && html`<button type="button" class="player-btn" onClick=${toggleSize}>${t(fill ? "player.fit" : "player.fill")}</button>`}
        ${screenButton()}
      </div>
    </div>
    ${youtube &&
    html`<div class="player-controls" role="group" aria-label=${title}>
      ${JUMPS.slice(0, 2).map(
        (jump) => html`<button type="button" class="player-btn jump" key=${jump} aria-label=${t("player.back", { jump: jumpLabel(jump) })} onClick=${() => seek(time.current + jump)}>
          <${Icon} name="rewind" /><span>${jumpLabel(jump)}</span>
        </button>`,
      )}
      <button type="button" class="player-btn main" aria-label=${t(playing ? "player.pause" : "player.play")} title=${t(playing ? "player.pause" : "player.play")} onClick=${() => send(playing ? "pauseVideo" : "playVideo")}>
        <${Icon} name=${playing ? "pause" : "play"} />
      </button>
      ${JUMPS.slice(2).map(
        (jump) => html`<button type="button" class="player-btn jump" key=${jump} aria-label=${t("player.fwd", { jump: jumpLabel(jump) })} onClick=${() => seek(time.current + jump)}>
          <span>${jumpLabel(jump)}</span><${Icon} name="forward" />
        </button>`,
      )}
    </div>`}
  </div>`;
}
