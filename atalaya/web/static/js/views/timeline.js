import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { clock } from "../episodes-model.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { toast } from "../store.js";
import "../strings-player.js";

// Reveal the length for this playback only. A closed timeline never exposes
// times or a range to the accessibility tree, including for shielded matches.
export function Timeline({ time, duration, seek, episode, busy }) {
  // The PC reports position only. Fetch metadata on demand for supported recordings.
  const [length, setLength] = useState(null);
  const [loading, wait] = useState(false);
  duration = duration || length;
  const [shown, show] = useState(false);
  const [position, setPosition] = useState(time.current);
  const [preview, scrub] = useState(null);
  useEffect(() => {
    if (!shown) return;
    const id = setInterval(() => setPosition(time.current), 300);
    return () => clearInterval(id);
  }, [shown, time]);
  async function toggle() {
    if (!shown && !duration) {
      wait(true);
      try {
        const item = await getJson("api/episodes/details?id=" + encodeURIComponent(episode));
        if (!(item.length > 0) || !Number.isFinite(item.length)) throw new Error();
        setLength(item.length);
      } catch {
        toast(t("player.no_duration"));
        return;
      } finally {
        wait(false);
      }
    }
    setPosition(time.current);
    scrub(null);
    show(!shown);
  }
  const at = Math.min(duration, Math.max(0, preview ?? position));
  const label = t(shown ? "player.hide_progress" : "player.show_progress");
  return html`<div class=${"player-timeline" + (shown ? " open" : "")}>
    <button type="button" class="player-btn" aria-expanded=${shown} aria-label=${label} title=${label}
      disabled=${loading} onClick=${toggle}>
      <${Icon} name=${shown ? "eyeoff" : "clock"}/>${!shown && (loading ? "…" : label)}
    </button>
    ${
      shown &&
      html`<span>${clock(at)}</span>
      <input type="range" min="0" max=${duration} step="1" disabled=${busy} value=${at}
        aria-label=${t("player.position")} aria-valuetext=${clock(at) + " / " + clock(duration)}
        onInput=${(e) => scrub(e.target.valueAsNumber)}
        onPointerCancel=${() => scrub(null)}
        onChange=${(e) => {
          const next = Math.round(e.target.valueAsNumber);
          scrub(null);
          setPosition(next);
          seek(next);
        }}/>
      <span>${clock(duration)}</span>`
    }
  </div>`;
}
