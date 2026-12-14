// A whole bertso session in the page's player (views/player.js): bertsoa.eus keeps one clip per exercise,
// and here they play back to back in one <video>, straight from bertsoa.eus's video host (the server only
// lists them: /api/bertso/session). The session is one timeline: its bar shows the phases, a tap on it
// goes there, the remote's jumps and the explorer's jumps (seekHere) cross from clip to clip.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { locate, phaseAt, phasesShown, sessionAt, singersLine, spans, totalOf } from "../bertso.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store } from "../store.js";
import "../strings-bertso.js";
import "../strings-player.js";

const JUMPS = [-30, -10, 10, 30];

const clock = (seconds) => {
  const s = Math.max(0, Math.round(seconds || 0));
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
};

/** The layer for a bertso session. `register(controls)` hands its `seek` to seekHere; `onClose` closes it. */
export function BertsoPlayer({ player, register, onClose }) {
  const { embed, link } = player;
  const layer = useRef(null);
  const video = useRef(null);
  const pending = useRef(null); // the moment wanted inside a clip that is still loading
  const [session, setSession] = useState(null);
  const [failed, setFailed] = useState(false);
  const [index, setIndex] = useState(0);
  const [at, setAt] = useState(player.at ?? embed.start ?? 0);
  const [playing, setPlaying] = useState(false);
  const [ended, setEnded] = useState(false);
  const hidden = !store.esports?.spoilers;
  const clips = session?.clips || [];
  const total = totalOf(clips);
  const phases = phasesShown(session?.phases || [], hidden);
  const now = phaseAt(phases, at);
  const phase = phases[now];

  useEffect(() => {
    getJson(`api/bertso/session?s=${encodeURIComponent(embed.video)}`)
      .then((answer) => {
        const start = locate(answer.clips, player.at ?? embed.start ?? 0);
        pending.current = start.offset;
        setSession(answer);
        setIndex(start.index);
      })
      .catch(() => setFailed(true));
    document.documentElement.classList.add("playing");
    const key = (event) => event.key === "Escape" && !document.fullscreenElement && onClose();
    addEventListener("keydown", key);
    return () => {
      document.documentElement.classList.remove("playing");
      removeEventListener("keydown", key);
      register(null);
    };
  }, []);

  /** The session from moment `to`: inside the clip on, or in another one, which loads and then goes there. */
  const seek = (to) => {
    if (!clips.length) return;
    const where = locate(clips, Math.min(Math.max(0, to), total - 0.5));
    setEnded(false);
    setAt(sessionAt(clips, where.index, where.offset));
    if (where.index === index && video.current) {
      video.current.currentTime = where.offset;
      video.current.play().catch(() => {});
    } else {
      pending.current = where.offset;
      setIndex(where.index);
    }
  };
  useEffect(() => register(session ? { seek } : null));

  const loaded = () => {
    const element = video.current;
    if (!element) return;
    if (pending.current) element.currentTime = pending.current;
    pending.current = null;
    element.play().catch(() => setPlaying(false));
  };
  const next = () => {
    if (index + 1 < clips.length) {
      pending.current = 0;
      setIndex(index + 1);
    } else {
      setPlaying(false);
      setEnded(true);
    }
  };
  const toggle = () => {
    const element = video.current;
    if (!element) return;
    if (element.paused) element.play().catch(() => {});
    else element.pause();
  };
  const onBar = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    seek(((event.clientX - box.left) / box.width) * total);
  };
  const placed = spans(phases, total);
  const clip = clips[index];
  const title = session ? session.title : t("bertso.loading");

  return html`<div ref=${layer} class="player bertso" role="dialog" aria-modal="true" aria-label=${title}>
    <header class="player-bar">
      <button type="button" class="player-btn" aria-label=${t("player.close")} title=${t("player.close")} onClick=${onClose}><${Icon} name="down" /></button>
      <span class="player-mark bertso" aria-hidden="true"><${Icon} name="mic" /></span>
      <span class="player-title">
        <b>${title}</b>
        <small>${phase ? [phase.label, phase.spoiler && hidden ? null : singersLine(phase.singers)].filter(Boolean).join(" · ") : "bertsoa.eus"}</small>
      </span>
      <a class="player-btn" href=${link} target="_blank" rel="noopener" aria-label=${t("bertso.outside")} title=${t("bertso.outside")}><${Icon} name="external" /></a>
    </header>
    <div class="player-stage">
      ${clip
        ? html`<video
            ref=${video}
            key=${clip.src}
            src=${clip.src}
            playsinline
            autoplay
            preload="auto"
            controlslist="nodownload"
            onLoadedMetadata=${loaded}
            onTimeUpdate=${(event) => setAt(sessionAt(clips, index, event.currentTarget.currentTime))}
            onPlay=${() => setPlaying(true)}
            onPause=${() => setPlaying(false)}
            onEnded=${next}
          ></video>`
        : html`<div class="player-blocked"><p>${failed ? t("bertso.failed") : t("bertso.loading")}</p></div>`}
      ${ended &&
      html`<div class="player-ended">
        <b>${t("bertso.ended")}</b>
        <button type="button" class="btn" onClick=${() => seek(0)}><${Icon} name="repeat" />${t("player.again")}</button>
      </div>`}
    </div>
    ${session &&
    html`<div class="bz-timeline">
      <span class="bz-time">${clock(at)}</span>
      <button type="button" class="bz-track" onClick=${onBar} aria-label=${t("bertso.jump", { at: clock(at) })}>
        ${phases.map((item, i) => html`<i key=${item.start} class=${`bz-kind-${item.kind}${i === now ? " on" : ""}`} style=${`left:${placed[i].left * 100}%;width:${placed[i].width * 100}%`}></i>`)}
        <span class="bz-now" style=${`left:${total ? Math.min(100, (at / total) * 100) : 0}%`}></span>
      </button>
      <span class="bz-time">${clock(total)}</span>
    </div>`}
    <div class="player-controls" role="group" aria-label=${title}>
      <button type="button" class="player-btn jump" aria-label=${t("bertso.prev")} title=${t("bertso.prev")} disabled=${!session}
        onClick=${() => seek(phases[at - (phase?.start ?? 0) > 3 ? now : Math.max(0, now - 1)]?.start ?? 0)}><${Icon} name="prev" /></button>
      ${JUMPS.slice(0, 2).map(
        (jump) => html`<button type="button" class="player-btn jump" key=${jump} aria-label=${t("player.back", { jump: `${-jump} s` })} disabled=${!session} onClick=${() => seek(at + jump)}>
          <${Icon} name="rewind" /><span>${-jump} s</span>
        </button>`,
      )}
      <button type="button" class="player-btn main" aria-label=${t(playing ? "player.pause" : "player.play")} title=${t(playing ? "player.pause" : "player.play")} disabled=${!session} onClick=${toggle}>
        <${Icon} name=${playing ? "pause" : "play"} />
      </button>
      ${JUMPS.slice(2).map(
        (jump) => html`<button type="button" class="player-btn jump" key=${jump} aria-label=${t("player.fwd", { jump: `${jump} s` })} disabled=${!session} onClick=${() => seek(at + jump)}>
          <span>${jump} s</span><${Icon} name="forward" />
        </button>`,
      )}
      <button type="button" class="player-btn jump" aria-label=${t("bertso.next")} title=${t("bertso.next")} disabled=${!session || now >= phases.length - 1}
        onClick=${() => seek(phases[now + 1]?.start ?? at)}><${Icon} name="next" /></button>
    </div>
  </div>`;
}
