// Sistema: how the house is (the checkup), this device's preferences, the installation at a glance,
// and the settings of Atalaya's parts. What only a technician reads is folded away at the end.

import { html } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, num, t } from "../i18n.js";
import { effectiveLang, isDark, setLang, setTheme } from "../store.js";
import { SectionHead, useFold } from "../ui.js";
import { MusicSettings } from "./music-settings.js";
import { AccessSettings } from "./access-settings.js";
import { AssistantSettings } from "./assistant-settings.js";
import { HowtoSection } from "./howto.js";
import { AutopilotCard } from "./autopilot.js";
import { CheckupCard, useCheckup } from "./checkup.js";
import { FloorplanSettings } from "./floorplan-settings.js";
import { LightLevels } from "./light-levels.js";
import { ZigbeeSettings } from "./zigbee.js";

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

/** A choice of two or three, as a segmented control inside a settings row. */
function Choice({ options, value, onPick, label }) {
  return html`<div class="seg" role="group" aria-label=${label}>
    ${options.map(
      ([id, text]) => html`<button type="button" key=${id} aria-pressed=${String(id === value)} onClick=${() => id !== value && onPick(id)}>${text}</button>`,
    )}
  </div>`;
}

function ThisDevice({ home, store }) {
  const lang = effectiveLang();
  const viewer = home.me
    ? `${home.me.name}${store.viewer.everyone ? ` · ${t("sys.viewer.everyone")}` : ""}`
    : `${t("sys.viewer.unknown")}${store.viewer.address ? ` · ${store.viewer.address}` : ""}`;
  return html`<section>
    <${SectionHead} title=${t("sys.this_device")} />
    <div class="card rows sys-prefs">
      <div class="row">
        <span class="row-icon"><${Icon} name="globe" /></span>
        <span class="row-text"><b>${t("sys.language")}</b></span>
        <${Choice} label=${t("sys.language")} value=${lang} onPick=${setLang} options=${[["es", "Español"], ["en", "English"]]} />
      </div>
      <div class="row">
        <span class="row-icon"><${Icon} name=${isDark() ? "moon" : "sun"} /></span>
        <span class="row-text"><b>${t("sys.theme")}</b>${!store.theme && html`<small>${t("theme.auto.now", { theme: t(isDark() ? "theme.dark" : "theme.light").toLowerCase() })}</small>`}</span>
        <${Choice}
          label=${t("sys.theme")}
          value=${store.theme || "auto"}
          onPick=${setTheme}
          options=${[["auto", t("theme.auto")], ["light", t("theme.light")], ["dark", t("theme.dark")]]}
        />
      </div>
      <div class="row">
        <span class="row-icon"><${Icon} name="user" /></span>
        <span class="row-text"><b>${t("sys.viewer.who")}</b><small>${viewer}</small></span>
      </div>
      ${store.viewer.tailnet && html`<div class="row">
        <span class="row-icon"><${Icon} name="globe" /></span>
        <span class="row-text"><b>${t("access.link")}</b><small>Tailscale</small></span>
      </div>`}
    </div>
  </section>`;
}

function Installation({ home, store }) {
  const { report } = useCheckup();
  const facts = report?.facts || {};
  const system = facts.system || {};
  const zigbee = facts.zigbee || {};
  const total = Object.values(home.domains).reduce((sum, count) => sum + count, 0);
  const tiles = [
    ["home", t("sys.ha"), store.home.version || "–"],
    ["tower", t("sys.atalaya"), store.appVersion || "–"],
    system.disk_total && ["server", t("sys.disk"), t("sys.disk.value", { used: num(system.disk_used, 1), total: num(system.disk_total) })],
    system.backup && ["clock", t("sys.backup"), ago(new Date(system.backup * 1000).toISOString())],
    zigbee.enabled && zigbee.channel && ["antenna", t("sys.zigbee"), t("sys.zigbee.value", { channel: zigbee.channel })],
    ["plug", t("sys.devices"), facts.devices?.devices != null ? num(facts.devices.devices) : num(total)],
  ].filter(Boolean);
  return html`<section>
    <${SectionHead} title=${t("sys.install")} />
    <div class="sys-tiles">
      ${tiles.map(
        ([icon, label, value]) => html`<div class="card sys-tile" key=${label}>
          <span class="sys-tile-icon"><${Icon} name=${icon} /></span>
          <small>${label}</small>
          <b>${value}</b>
        </div>`,
      )}
    </div>
  </section>`;
}

function Technical({ home, store }) {
  const [open, flip] = useFold("sys.tech", false);
  const domains = Object.entries(home.domains).sort((a, b) => b[1] - a[1]);
  const top = domains.slice(0, 14);
  const total = domains.reduce((sum, [, count]) => sum + count, 0);
  const row = (label, value) => html`<div class="kv"><span>${label}</span><span>${value}</span></div>`;
  return html`<section class="sys-wide">
    <${SectionHead} title=${t("sys.tech")} fold=${[open, flip]} />
    ${open &&
    html`<div class="two-col">
      <div class="card kvs">
        ${row(t("sys.location"), store.home.name || "–")} ${row(t("sys.timezone"), store.home.time_zone || "–")}
        ${row(t("sys.backend"), t(`sys.backend.${store.mode}`))} ${row(t("sys.entities"), num(total))}
        ${row(t("sys.areas"), num(store.areas.length))}
      </div>
      <div class="card"><${Bars} rows=${top} max=${top[0]?.[1] || 1} /></div>
    </div>`}
  </section>`;
}

export function SystemView({ home, store }) {
  const batteries = [...home.batteries].sort((a, b) => a.level - b.level);
  return html`<div class="sys">
    <${CheckupCard} />
    <${AutopilotCard} />
    <div class="two-col">
      <${MusicSettings} lang=${effectiveLang()} />
      <${ThisDevice} home=${home} store=${store} />
      <${Installation} home=${home} store=${store} />

      <${LightLevels} />

      <${ZigbeeSettings} store=${store} />

      <${AccessSettings} home=${home} />

      <${AssistantSettings} store=${store} />

      <${HowtoSection} />

      <${FloorplanSettings} />

      <section>
        <${SectionHead} title=${t("sys.batteries")} count=${batteries.length} />
        <div class="card">
          ${batteries.length === 0
            ? html`<div class="empty">${t("sys.batteries.none")}</div>`
            : html`<${Bars}
                rows=${batteries.map((battery) => [battery.name, battery.level])}
                max=${100}
                unit=" %"
                toneOf=${(level) => (level < LOW_BATTERY ? "var(--warn)" : null)}
              />`}
        </div>
      </section>
    </div>
    <${Technical} home=${home} store=${store} />
  </div>`;
}
