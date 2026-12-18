// Automatic mode (atalaya_server/autopilot.py): a card in Sistema that says what somebody took over by
// hand (the climate's pause, a light kept as somebody left it, the blind, a push…) and one button that
// gives it all back to the house's automations. It looks again every so often while it is on screen.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { clock, t } from "../i18n.js";
import { toast } from "../store.js";
import { LightSettingsLink } from "./light-levels.js";

const LOOK_MS = 30_000;
const SETTLE_MS = 2500; // Home Assistant's helpers take a moment to say what the button changed
const ICON = {
  climate_manual: "thermo",
  climate_pause: "thermo",
  aircon: "snowflake",
  boost: "flame",
  light: "bulb",
  light_kept: "bulb",
  blind: "blinds",
  cinema: "tv",
};

function detail(item) {
  if (item.until) return t("auto.until", { time: clock(item.until) });
  if (item.since) return t("auto.since", { time: clock(item.since) });
  return t(`auto.${item.kind}.sub`);
}

export function AutopilotCard() {
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function look() {
    try {
      setState(await getJson("api/autopilot"));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }

  useEffect(() => {
    look();
    const timer = setInterval(() => document.visibilityState === "visible" && look(), LOOK_MS);
    return () => clearInterval(timer);
  }, []);

  async function resume() {
    setBusy(true);
    try {
      const answer = await post("api/autopilot", {});
      setState(answer);
      toast(answer.resumed?.length ? t("auto.done") : t("auto.nothing"));
      setTimeout(look, SETTLE_MS);
    } catch (error) {
      toast(t("auto.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  }

  if (!state) return failed ? null : html`<section class="card autopilot lvl-none"><div class="autopilot-top"><span class="autopilot-badge"><${Icon} name="auto" /></span><div class="autopilot-words"><h2>${t("auto.title")}</h2><small>${t("auto.loading")}</small></div></div></section>`;
  const items = state.items || [];
  const manual = items.length > 0;
  return html`<section class=${`card autopilot ${manual ? "lvl-warn" : "lvl-ok"}`}>
    <div class="autopilot-top">
      <span class="autopilot-badge"><${Icon} name=${manual ? "user" : "sparkles"} /></span>
      <div class="autopilot-words">
        <h2>${manual ? t("auto.manual.title", { n: items.length }) : t("auto.ok.title")}</h2>
        <p>${manual ? t("auto.manual.sub") : t("auto.ok.sub")}</p>
      </div>
    </div>
    ${manual &&
    html`<ul class="autopilot-items">
      ${items.map(
        (item) => html`<li key=${`${item.kind}:${item.entity || ""}`}>
          <span class="autopilot-icon"><${Icon} name=${ICON[item.kind] || "auto"} /></span>
          <span class="autopilot-text"><b>${t(`auto.${item.kind}`, { name: item.name || "" })}</b><small>${detail(item)}</small></span>
        </li>`,
      )}
    </ul>`}
    <${LightSettingsLink} />
    ${manual &&
    html`<div class="autopilot-buttons">
      <button type="button" class="btn autopilot-go" disabled=${busy} onClick=${resume}>
        <${Icon} name="auto" /><span>${busy ? t("auto.going") : t("auto.go")}</span>
      </button>
    </div>`}
  </section>`;
}
