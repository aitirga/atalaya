// Automations, grouped by the "Group · name" prefix when they use one.

import { html } from "../../vendor/preact-htm.js";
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

export function AutomationsView({ home }) {
  const groups = grouped(home.automations);
  const enabled = home.automations.filter((item) => isOn(item.state)).length;
  const showGroups = groups.length > 1;
  return html`
    <section>
      <${SectionHead} title=${t("auto.title")} count=${t("auto.enabled", { on: enabled, total: home.automations.length })} />
      ${home.automations.length === 0
        ? html`<div class="card empty">${t("auto.none")}</div>`
        : html`<div class="card table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>${t("auto.name")}</th>
                  <th class="hide-s">${t("auto.last")}</th>
                  <th class="tight"></th>
                  <th class="tight">${t("auto.active")}</th>
                </tr>
              </thead>
              <tbody>
                ${groups.map(
                  ([group, items]) => html`
                    ${showGroups && html`<tr class="group"><td colspan="4">${group || t("auto.general")}</td></tr>`}
                    ${items.map(
                      (item) => html`<tr key=${item.id}>
                        <td>${item.label}</td>
                        <td class="hide-s sub">${ago(item.state.a.last_triggered) || t("auto.never")}</td>
                        <td class="tight">
                          <${RunButton} small label=${t("auto.run")} disabled=${isDown(item.state)} onRun=${() => call("automation", "trigger", item.id)} />
                        </td>
                        <td class="tight">
                          <${Toggle}
                            on=${isOn(item.state)}
                            label=${item.name}
                            disabled=${isDown(item.state)}
                            onChange=${(next) => call("automation", next ? "turn_on" : "turn_off", item.id)}
                          />
                        </td>
                      </tr>`,
                    )}
                  `,
                )}
              </tbody>
            </table>
          </div>`}
    </section>
    ${home.runnables.length > 0 &&
    html`<section>
      <${SectionHead} title=${t("auto.scripts")} count=${home.runnables.length} />
      <div class="card table-wrap">
        <table class="table">
          <tbody>
            ${home.runnables.map((item) => {
              const kind = item.id.split(".")[0];
              return html`<tr key=${item.id}>
                <td>${item.name}</td>
                <td class="tight"><span class="tag">${t(`kind.${kind}`)}</span></td>
                <td class="tight"><${RunButton} small label=${t("auto.run")} onRun=${() => call(kind, "turn_on", item.id)} /></td>
              </tr>`;
            })}
          </tbody>
        </table>
      </div>
    </section>`}
  `;
}
