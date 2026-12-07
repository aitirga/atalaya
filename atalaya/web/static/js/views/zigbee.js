// The Zigbee guard (atalaya_server/zigbee.py): what it sees and what it is doing about it, in Settings,
// and a banner on every page while it repairs the network or the coordinator is gone.

import { html } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { clock, num, t } from "../i18n.js";
import { effectiveLang } from "../store.js";
import { SectionHead } from "../ui.js";

const TONE = { ok: "ok", working: "warn", trouble: "warn", lost: "bad", offline: "bad" };
const QUIET_STEPS = new Set(["asking"]); // over in seconds, and usually nothing: not worth a banner

function when(epochSeconds) {
  const date = new Date(epochSeconds * 1000);
  const today = new Date().toDateString() === date.toDateString();
  return today ? clock(epochSeconds) : `${date.toLocaleDateString(effectiveLang(), { day: "numeric", month: "short" })} ${clock(epochSeconds)}`;
}

function detail(guard) {
  if (guard.condition === "working") return t(`zb.step.${guard.step}`);
  if (guard.condition === "lost") {
    const fix = guard.power_switch ? t("zb.lost.power", { switch: guard.power_switch }) : t("zb.lost.hands");
    return `${t("zb.lost", { time: clock(guard.lost_since), address: guard.address || "?" })} ${fix}`;
  }
  if (guard.condition === "offline") return t("zb.offline");
  const line = guard.channel ? t("zb.detail", { channel: guard.channel, n: num(guard.devices) }) : "";
  return guard.condition === "trouble" && guard.resting > 0
    ? `${line} · ${t("zb.resting", { min: Math.ceil(guard.resting / 60) })}`
    : line;
}

function result(incident) {
  return t(`zb.result.${incident.result}`, { to: incident.moved_to, min: Math.round((incident.back_after || 0) / 60) });
}

export function ZigbeeSettings({ store }) {
  const guard = store.zigbee;
  if (!guard) return null;
  const incidents = [...(guard.incidents || [])].reverse();
  return html`<section>
    <${SectionHead} title=${t("zb.section")} />
    <div class="card rows">
      <div class="row" role="status">
        <span class=${`dot ${TONE[guard.condition] || ""}`}></span>
        <span class="row-text"><b>${t(`zb.condition.${guard.condition}`)}</b><small>${detail(guard)}</small></span>
      </div>
      ${incidents.length > 0 && html`<div class="rows-title">${t("zb.history")}</div>`}
      ${incidents.map(
        (incident) => html`<div class="row dim">
          <span class="row-text"><b>${result(incident)}</b><small>${when(incident.at)}${incident.channel ? ` · ${t("zb.channel", { channel: incident.channel })}` : ""}</small></span>
        </div>`,
      )}
    </div>
  </section>`;
}

/** A line above every page while the guard repairs the network or waits for the coordinator. */
export function ZigbeeBanner({ store }) {
  const guard = store.zigbee;
  if (!guard) return null;
  let text = null;
  if (guard.condition === "lost") text = t("zb.banner.lost", { time: clock(guard.lost_since) });
  else if (guard.condition === "working" && !QUIET_STEPS.has(guard.step)) text = t("zb.banner.working", { step: t(`zb.step.${guard.step}`) });
  if (!text) return null;
  return html`<a class=${`banner${guard.condition === "working" ? " warn" : ""}`} href="#/system" role="status">
    <${Icon} name="alert" /><span>${text}</span>
  </a>`;
}
