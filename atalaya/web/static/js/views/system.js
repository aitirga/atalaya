// The health of the installation: versions, updates, and what is not answering.

import { html } from "../../vendor/preact-htm.js";
import { num, t } from "../i18n.js";
import { SectionHead } from "../ui.js";
import { AccessSettings } from "./access-settings.js";
import { AssistantSettings } from "./assistant-settings.js";
import { FloorplanSettings } from "./floorplan-settings.js";

const LOW_BATTERY = 20;

function Bars({ rows, max, unit = "", toneOf }) {
  return html`<div class="bars">
    ${rows.map(
      ([label, value]) => html`<div class="bar-row" title=${label}>
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${label}</span>
        <span class="track"><span class="fill" style=${`display:block;width:${(value / max) * 100}%;${toneOf?.(value) ? `background:${toneOf(value)}` : ""}`}></span></span>
        <span class="n">${num(value)}${unit}</span>
      </div>`,
    )}
  </div>`;
}

export function SystemView({ home, store }) {
  const domains = Object.entries(home.domains).sort((a, b) => b[1] - a[1]);
  const top = domains.slice(0, 14);
  const total = domains.reduce((sum, [, count]) => sum + count, 0);
  const row = (label, value) => html`<div class="kv"><span>${label}</span><span>${value}</span></div>`;
  return html`<div class="two-col">
    <section>
      <${SectionHead} title=${t("sys.ha")} />
      <div class="card kvs">
        ${row(t("sys.version"), store.home.version || "–")} ${row(t("sys.location"), store.home.name || "–")}
        ${row(t("sys.timezone"), store.home.time_zone || "–")} ${row(t("sys.backend"), t(`sys.backend.${store.mode}`))}
        ${row(t("sys.entities"), num(total))} ${row(t("sys.areas"), num(store.areas.length))}
        ${row(t("sys.atalaya"), store.appVersion || "–")}
        ${row(
          t("sys.viewer"),
          home.me
            ? `${home.me.name}${store.viewer.everyone ? ` · ${t("sys.viewer.everyone")}` : ""}`
            : `${t("sys.viewer.unknown")}${store.viewer.address ? ` · ${store.viewer.address}` : ""}`,
        )}
      </div>
    </section>

    <${AccessSettings} home=${home} />

    <${AssistantSettings} store=${store} />

    <${FloorplanSettings} />

    <section>
      <${SectionHead} title=${t("sys.updates")} count=${home.updates.length} />
      <div class="card rows">
        ${home.updates.length === 0
          ? html`<div class="empty">${t("sys.updates.none")}</div>`
          : home.updates.map(
              (update) => html`<div class="row">
                <span class="row-text"><b>${update.state.a.title || update.name}</b></span>
                <span class="mono">${update.state.a.installed_version} → ${update.state.a.latest_version}</span>
              </div>`,
            )}
      </div>
    </section>

    <section>
      <${SectionHead} title=${t("sys.unavailable")} count=${home.down.length} />
      <div class="card rows">
        ${home.down.length === 0
          ? html`<div class="empty">${t("sys.unavailable.none")}</div>`
          : home.down.slice(0, 60).map(
              (item) => html`<div class="row"><span class="row-text"><b>${item.name}</b><small class="mono">${item.id}</small></span></div>`,
            )}
      </div>
    </section>

    <section>
      <${SectionHead} title=${t("sys.batteries")} count=${home.batteries.length} />
      <div class="card">
        ${home.batteries.length === 0
          ? html`<div class="empty">${t("sys.batteries.none")}</div>`
          : html`<${Bars}
              rows=${home.batteries.map((battery) => [battery.name, battery.level])}
              max=${100}
              unit=" %"
              toneOf=${(level) => (level < LOW_BATTERY ? "var(--warn)" : null)}
            />`}
      </div>
    </section>

    <section>
      <${SectionHead} title=${t("sys.domains")} count=${num(total)} />
      <div class="card"><${Bars} rows=${top} max=${top[0]?.[1] || 1} /></div>
    </section>
  </div>`;
}
