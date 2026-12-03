// Automations, grouped by the "Group · name" prefix when they use one. What the assistant
// wrote (store.creations) has a group of its own, where each one belongs to a person,
// can be handed to somebody else and can be deleted.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { assignCreation, deleteCreation } from "../assistant.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import { isDown, isOn } from "../model.js";
import { Sheet } from "../sheet.js";
import { call, effectiveLang, store, toast } from "../store.js";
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

/** The automations and scripts the assistant wrote that Home Assistant still has, by owner and name. */
function assistantMade(home) {
  const made = new Map(store.creations.items.map((creation) => [`${creation.kind}:${creation.id}`, creation]));
  const names = new Map(store.creations.people.map((person) => [person.id, person.name]));
  const entries = [];
  const add = (kind, key, item) => {
    const creation = made.get(`${kind}:${key}`);
    if (creation) entries.push({ key: `${kind}:${key}`, kind, item, creation, owner: names.get(creation.person) || null });
  };
  for (const item of home.automations) add("automation", item.state.a.id, item);
  for (const item of home.runnables) if (item.id.startsWith("script.")) add("script", item.id.slice(7), item);
  return entries.sort((a, b) => (a.owner || "\uffff").localeCompare(b.owner || "\uffff") || a.item.name.localeCompare(b.item.name));
}

function Owner({ name }) {
  if (!name) return html`<span class="who nobody">${t("made.unassigned")}</span>`;
  return html`<span class="who"><i aria-hidden="true">${name.charAt(0).toUpperCase()}</i>${name}</span>`;
}

function MadeRow({ entry, onOpen }) {
  const { item, kind } = entry;
  const down = isDown(item.state);
  const on = kind === "script" || isOn(item.state);
  const last = item.state.a.last_triggered;
  return html`<div class=${`row${on ? "" : " dim"}`}>
    <button type="button" class="row-main" aria-label=${t("made.open", { name: item.name })} onClick=${onOpen}>
      <span class="row-icon"><${Icon} name=${kind === "script" ? "play" : "sparkles"} /></span>
      <span class="row-text">
        <b>${item.name}</b>
        <small><${Owner} name=${entry.owner} /> · ${last ? ago(last) : t("auto.never").toLowerCase()}</small>
      </span>
    </button>
    <${RunRound}
      label=${`${t("auto.run")}: ${item.name}`}
      disabled=${down}
      onRun=${() => (kind === "script" ? call("script", "turn_on", item.id) : call("automation", "trigger", item.id))}
    />
    ${kind === "automation" &&
    html`<${Toggle} on=${on} label=${item.name} disabled=${down} onChange=${(next) => call("automation", next ? "turn_on" : "turn_off", item.id)} />`}
  </div>`;
}

/** One of the assistant's: what it does, whose it is, and the way to delete it. */
function MadeSheet({ entry, onClose }) {
  const { item, creation, kind } = entry;
  const [arming, setArming] = useState(false);
  const [busy, setBusy] = useState(false);
  const disarm = useRef(null);
  useEffect(() => () => clearTimeout(disarm.current), []);

  const give = async (person) => {
    if (person === (creation.person || null)) return;
    try {
      await assignCreation(creation, person);
    } catch (error) {
      toast(error.message);
    }
  };
  const remove = async () => {
    if (!arming) {
      setArming(true);
      disarm.current = setTimeout(() => setArming(false), 4000);
      return;
    }
    setBusy(true);
    try {
      await deleteCreation(creation);
      toast(t("made.deleted", { name: item.name }));
      onClose();
    } catch (error) {
      toast(error.message);
      setBusy(false);
      setArming(false);
    }
  };

  const day = new Date(creation.at * 1000).toLocaleDateString(effectiveLang(), { day: "numeric", month: "long" });
  return html`<${Sheet}
    label=${item.name}
    className="made-sheet"
    onClose=${onClose}
    title=${item.name}
    subtitle=${html`<span class="made-kind"><${Icon} name="sparkles" />${t(`draft.${kind}`)} · ${t("made.since", { day })}</span>`}
  >
    ${creation.description && html`<p class="made-about">${creation.description}</p>`}
    <h3 class="made-label">${t("made.owner")}</h3>
    <div class="chips" role="group" aria-label=${t("made.owner")}>
      ${store.creations.people.map(
        (person) => html`<button type="button" key=${person.id} class="chip" aria-pressed=${String(creation.person === person.id)} onClick=${() => give(person.id)}>
          ${person.name}
        </button>`,
      )}
      <button type="button" class="chip" aria-pressed=${String(!creation.person)} onClick=${() => give(null)}>${t("made.nobody")}</button>
    </div>
    <div class="made-foot">
      <p class="hint">${t("made.delete_hint")}</p>
      <button type="button" class=${`btn danger${arming ? " arming" : ""}`} disabled=${busy} onClick=${remove}>
        <${Icon} name="trash" /><span>${t(arming ? "made.delete_confirm" : "made.delete")}</span>
      </button>
    </div>
  <//>`;
}

export function AutomationsView({ home }) {
  const made = assistantMade(home);
  const [openKey, setOpenKey] = useState(null);
  const opened = made.find((entry) => entry.key === openKey);
  const theirs = new Set(made.filter((entry) => entry.kind === "automation").map((entry) => entry.item.id));
  const groups = grouped(home.automations.filter((item) => !theirs.has(item.id)));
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
            ${made.length > 0 &&
            html`<div class="card rows made" key="assistant">
              <div class="rows-title"><${Icon} name="sparkles" />${t("made.title")}</div>
              ${made.map((entry) => html`<${MadeRow} key=${entry.key} entry=${entry} onOpen=${() => setOpenKey(entry.key)} />`)}
            </div>`}
            ${groups.map(
              ([group, items]) => html`<div class="card rows" key=${group || "general"}>
                ${(groups.length > 1 || made.length > 0) && html`<div class="rows-title">${group || t("auto.general")}</div>`}
                ${items.map((item) => html`<${AutomationRow} key=${item.id} item=${item} />`)}
              </div>`,
            )}
          </div>`}
    </section>
    ${opened && html`<${MadeSheet} entry=${opened} onClose=${() => setOpenKey(null)} />`}
  `;
}
