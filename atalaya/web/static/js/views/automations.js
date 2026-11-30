// Automations, grouped by the "Group · name" prefix when they use one.

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import { isDown, isOn } from "../model.js";
import { call } from "../store.js";
import { RunButton, SectionHead, Toggle } from "../ui.js";

const SEPARATOR = " · ";
const capitalize = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function grouped(automations) {
  const prefixOf = (name) => (name.includes(SEPARATOR) ? name.split(SEPARATOR)[0] : null);
  const sizes = {};
  for (const item of automations) {
    const prefix = prefixOf(item.name);
    if (prefix) sizes[prefix] = (sizes[prefix] || 0) + 1;
  }
  const groups = new Map();
  for (const item of automations) {
    const prefix = prefixOf(item.name);
    const shared = prefix && sizes[prefix] > 1;
    const key = shared ? prefix : "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ ...item, label: shared ? capitalize(item.name.slice(prefix.length + SEPARATOR.length)) : item.name });
  }
  return [...groups.entries()].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
}

function RunRound({ label, onRun, disabled }) {
  const [done, setDone] = useState(false);
  const run = async (event) => {
    event.stopPropagation();
    await onRun();
    setDone(true);
    setTimeout(() => setDone(false), 1600);
  };
  return html`<button type="button" class=${`round run${done ? " done" : ""}`} aria-label=${label} title=${label} disabled=${disabled} onClick=${run}>
    <${Icon} name=${done ? "check" : "play"} />
  </button>`;
}

function AutomationRow({ item }) {
  const down = isDown(item.state);
  const on = isOn(item.state);
  return html`<div class=${`row${on ? "" : " dim"}`}>
    <span class="row-icon"><${Icon} name="bolt" /></span>
    <span class="row-text">
      <b>${item.label}</b>
      <small>${item.state.a.last_triggered ? t("auto.ran", { when: ago(item.state.a.last_triggered) }) : t("auto.never")}</small>
    </span>
    <${RunRound} label=${`${t("auto.run")}: ${item.name}`} disabled=${down} onRun=${() => call("automation", "trigger", item.id)} />
    <${Toggle} on=${on} label=${item.name} disabled=${down} onChange=${(next) => call("automation", next ? "turn_on" : "turn_off", item.id)} />
  </div>`;
}

export function AutomationsView({ home }) {
  const groups = grouped(home.automations);
  const enabled = home.automations.filter((item) => isOn(item.state)).length;
  return html`
    ${home.runnables.length > 0 &&
    html`<section>
      <${SectionHead} title=${t("auto.scripts")} count=${home.runnables.length} />
      <div class="runnables">
        ${home.runnables.map((item) => {
          const kind = item.id.split(".")[0];
          return html`<${RunButton}
            key=${item.id}
            icon=${kind === "scene" ? "sparkles" : "play"}
            label=${item.name}
            onRun=${() => call(kind, "turn_on", item.id)}
          />`;
        })}
      </div>
    </section>`}
    <section>
      <${SectionHead} title=${t("auto.title")} count=${t("auto.enabled", { on: enabled, total: home.automations.length })} />
      ${home.automations.length === 0
        ? html`<div class="card empty">${t("auto.none")}</div>`
        : html`<div class="groups">
            ${groups.map(
              ([group, items]) => html`<div class="card rows" key=${group || "general"}>
                ${groups.length > 1 && html`<div class="rows-title">${group || t("auto.general")}</div>`}
                ${items.map((item) => html`<${AutomationRow} key=${item.id} item=${item} />`)}
              </div>`,
            )}
          </div>`}
    </section>
  `;
}
