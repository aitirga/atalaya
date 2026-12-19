// The home's checkup (checkup.py): a card at the top of Sistema with the button that runs it, the
// report in a sheet, and a button in the top bar that only shows up when something needs a look.
//
// The report holds codes and names; the words are in strings-checkup.js.

import { cardAttrs } from "../blocks.js";
import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { ago, num, t } from "../i18n.js";
import { effectiveLang, toast } from "../store.js";
import { Sheet } from "../sheet.js";

const AREA_ICON = { ha: "home", system: "server", zigbee: "antenna", devices: "plug", automations: "auto", atalaya: "tower" };
const ITEMS_SHOWN = 4;
const WATCH_MS = 10 * 60_000; // the top bar's button looks again this often (the server answers from its cache)

const state = { report: null, loading: false, error: null, ai: null, thinking: false, open: false };
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener({}));

export function useCheckup() {
  const [, render] = useState(null);
  useEffect(() => {
    listeners.add(render);
    return () => listeners.delete(render);
  }, []);
  return state;
}

export async function loadCheckup(fresh = false) {
  if (state.loading) return;
  state.loading = true;
  state.error = null;
  changed();
  try {
    state.report = await getJson(`api/checkup${fresh ? "?fresh=1" : ""}`);
    if (fresh) state.ai = null;
  } catch (error) {
    state.error = error.message;
  } finally {
    state.loading = false;
    changed();
  }
}

export function openCheckup(fresh = true) {
  state.open = true;
  changed();
  if (fresh || !state.report) loadCheckup(fresh);
}

const closeCheckup = () => {
  state.open = false;
  changed();
};

/** Look now and then, so the top bar can say when something is wrong. */
export function useCheckupWatch(enabled) {
  useEffect(() => {
    if (!enabled) return undefined;
    loadCheckup();
    const timer = setInterval(() => document.visibilityState === "visible" && loadCheckup(), WATCH_MS);
    return () => clearInterval(timer);
  }, [enabled]);
}

// -- words ------------------------------------------------------------------------------------

/** A string if there is one for the key, else the fallback. */
const maybe = (key, fallback, vars) => {
  const text = t(key, vars);
  return text === key ? fallback : text;
};

/** "Una pila baja" for one, "3 pilas bajas" for more. */
const counted = (key, n) => (n === 1 ? maybe(`${key}.one`, null) : null) ?? t(key, { n: num(n) });

const when = (epoch) => (epoch ? ago(new Date(epoch * 1000).toISOString()) : null);

function verdict(report) {
  if (!report) return { level: "none", title: t("chk.never"), sub: "" };
  const { warn } = report.counts;
  const parts = ["bad", "warn", "info"].filter((level) => report.counts[level] > 0);
  const sub = parts.map((level) => counted(`chk.count.${level}`, report.counts[level])).join(" · ");
  if (report.level === "ok") return { level: "ok", title: t("chk.verdict.ok"), sub: t("chk.verdict.ok.sub") };
  return {
    level: report.level,
    title: report.level === "bad" ? t("chk.verdict.bad") : warn === 1 ? t("chk.verdict.warn.one") : t("chk.verdict.warn"),
    sub,
  };
}

function itemDetail(code, item) {
  if (code === "entities_down") return t("chk.entities_of", { n: num(item.n), of: num(item.of) });
  if (code === "unasked") return null;
  if (code === "robot") return maybe(`robot.notice.${item.detail}`, item.detail);
  if (code === "supervisor_issue") return null;
  if (["device_offline", "device_off", "zigbee_offline"].includes(code)) return null; // the platform says little
  return item.detail ? maybe(`chk.state.${item.detail}`, item.detail) : null;
}

function itemName(code, item) {
  if (code === "unasked") return maybe(`chk.unasked.${item.id}`, item.id);
  if (code === "supervisor_issue") return maybe(`chk.issue.${item.detail}`, String(item.detail).replaceAll("_", " "));
  if (code === "repair") return `${item.name} · ${String(item.detail).replaceAll("_", " ")}`;
  return item.name || maybe(`chk.item.${code}`, item.detail || item.id);
}

function areaFacts(id, facts) {
  const fact = facts?.[id] || {};
  if (id === "ha") return t("chk.fact.ha", { version: fact.version || "–", integrations: num(fact.integrations) });
  if (id === "system") {
    const parts = [];
    if (fact.disk_total) parts.push(t("chk.fact.system", { used: num(fact.disk_used, 1), total: num(fact.disk_total), addons: num(fact.addons) }));
    if (fact.backup) parts.push(t("chk.fact.system.backup", { when: when(fact.backup) }));
    return parts.join(" · ");
  }
  if (id === "zigbee") return fact.enabled && fact.channel ? t("chk.fact.zigbee", { channel: fact.channel, devices: num(fact.devices) }) : t("chk.fact.zigbee.off");
  if (id === "devices") return t("chk.fact.devices", { devices: num(fact.devices), entities: num(fact.entities) });
  if (id === "automations") return t("chk.fact.automations", { n: num(fact.automations) });
  if (id === "atalaya") return t("chk.fact.atalaya", { version: fact.version || "–" });
  return "";
}

// -- pieces -----------------------------------------------------------------------------------

function Ring({ report, loading }) {
  const level = report?.level || "none";
  const score = report?.score ?? 0;
  const length = 2 * Math.PI * 42;
  return html`<div class=${`checkup-ring lvl-${level}${loading ? " busy" : ""}`} role="img" aria-label=${report ? `${score} ${t("chk.score")}` : t("chk.never")}>
    <svg viewBox="0 0 100 100" aria-hidden="true">
      <circle class="track" cx="50" cy="50" r="42" />
      <circle class="fill" cx="50" cy="50" r="42" style=${`stroke-dasharray:${(score / 100) * length} ${length}`} />
    </svg>
    <span class="checkup-score">${report ? score : "–"}</span>
  </div>`;
}

function AreaDots({ report, onOpen }) {
  return html`<div class="checkup-areas">
    ${(report?.areas || []).map(
      (area) => html`<button type="button" key=${area.id} class=${`checkup-area lvl-${area.level}`} onClick=${onOpen} title=${t(`chk.area.${area.id}`)}>
        <${Icon} name=${AREA_ICON[area.id]} /><span>${t(`chk.area.${area.id}`)}</span><i aria-hidden="true"></i>
      </button>`,
    )}
  </div>`;
}

/** The card at the top of Sistema: how the house is, and the button that checks it. */
export function CheckupCard() {
  const checkup = useCheckup();
  useEffect(() => {
    if (!checkup.report && !checkup.loading) loadCheckup();
  }, []);
  const { report, loading, error } = checkup;
  const said = verdict(report);
  return html`<section class=${`card checkup-card lvl-${said.level}`}>
    <div class="checkup-top">
      <${Ring} report=${report} loading=${loading} />
      <div class="checkup-words">
        <h2>${said.title}</h2>
        ${said.sub && html`<p>${said.sub}</p>`}
        <small>${error ? t("chk.error", { error }) : report ? t("chk.checked", { when: when(report.at) }) : loading ? t("chk.running") : ""}</small>
      </div>
    </div>
    <${AreaDots} report=${report} onOpen=${() => openCheckup(false)} />
    <div class="checkup-buttons">
      <button type="button" class="btn checkup-run" disabled=${loading} onClick=${() => openCheckup(true)}>
        <${Icon} name="pulse" /><span>${loading ? t("chk.running") : t("chk.run")}</span>
      </button>
      ${report && html`<button type="button" class="btn small" onClick=${() => openCheckup(false)}><span>${t("chk.open")}</span><${Icon} name="chevron" /></button>`}
    </div>
  </section>`;
}

/** In the top bar, only while something needs a look. */
export function CheckupButton() {
  const { report } = useCheckup();
  if (!report || report.level === "ok") return null;
  const said = verdict(report);
  return html`<button type="button" class=${`iconbtn checkup-bar lvl-${report.level}`} title=${t("chk.button", { verdict: said.title })} aria-label=${t("chk.button", { verdict: said.title })} onClick=${() => openCheckup(false)}>
    <${Icon} name="pulse" /><span class="dot" aria-hidden="true"></span>
  </button>`;
}

function Item({ code, item, onIgnore }) {
  const detail = itemDetail(code, item);
  const since = item.since ? t("chk.since", { when: when(item.since) }) : null;
  const sub = [detail, since].filter(Boolean).join(" · ");
  return html`<li class="checkup-item">
    <span class="checkup-item-text"><b>${itemName(code, item)}</b>${sub && html`<small>${sub}</small>`}</span>
    ${item.url && html`<a class="btn small quiet" href=${item.url} target="_blank" rel="noreferrer" aria-label="Info"><${Icon} name="external" /></a>`}
    <button type="button" class="btn small quiet checkup-ignore" title=${t("chk.ignore.title")} onClick=${() => onIgnore(item.key)}>
      <${Icon} name="eyeoff" /><span>${t("chk.ignore")}</span>
    </button>
  </li>`;
}

function Finding({ finding, onIgnore }) {
  const [all, setAll] = useState(false);
  const items = all ? finding.items : finding.items.slice(0, ITEMS_SHOWN);
  const hidden = finding.items.length - items.length;
  return html`<div class=${`checkup-finding lvl-${finding.level}`}>
    <div class="checkup-finding-head">
      <span class=${`tag ${finding.level === "info" ? "" : finding.level}`}>${t(`chk.level.${finding.level}`)}</span>
      <b>${counted(`chk.${finding.code}`, finding.n)}</b>
    </div>
    <p>${t(`chk.${finding.code}.hint`)}</p>
    ${finding.items.length > 0 &&
    html`<ul class="checkup-items">
      ${items.map((item) => html`<${Item} key=${item.key} code=${finding.code} item=${item} onIgnore=${onIgnore} />`)}
    </ul>`}
    ${hidden > 0 && html`<button type="button" class="btn small checkup-more" onClick=${() => setAll(true)}>${t("chk.more", { n: num(hidden) })}</button>`}
  </div>`;
}

function Area({ area, facts, onIgnore }) {
  const fine = area.findings.length === 0;
  return html`<section class=${`checkup-block lvl-${area.level}`}>
    <div class="checkup-block-head">
      <span class="row-icon"><${Icon} name=${AREA_ICON[area.id]} /></span>
      <span class="row-text"><b>${t(`chk.area.${area.id}`)}</b><small>${areaFacts(area.id, facts)}</small></span>
      ${fine && html`<span class="tag ok"><${Icon} name="check" />${t("chk.all_ok")}</span>`}
    </div>
    ${area.findings.map((finding) => html`<${Finding} key=${finding.code + finding.level} finding=${finding} onIgnore=${onIgnore} />`)}
  </section>`;
}

function Advice({ checkup }) {
  const { ai, thinking } = checkup;
  const ask = async () => {
    state.thinking = true;
    changed();
    try {
      state.ai = await post("api/checkup/explain", { lang: effectiveLang() });
    } catch (error) {
      toast(error.message);
    } finally {
      state.thinking = false;
      changed();
    }
  };
  return html`<div class="checkup-ai">
    ${ai &&
    html`<div class="checkup-ai-card" ...${cardAttrs(ai.design)}>
      <div class="checkup-ai-title"><${Icon} name="sparkles" />${t("chk.ai.title")}</div>
      <p>${ai.summary}</p>
      ${ai.steps?.length > 0 &&
      html`<ol>
        ${ai.steps.map((step) => html`<li><b>${step.title}</b><span>${step.why}</span></li>`)}
      </ol>`}
    </div>`}
    <button type="button" class="btn small checkup-ai-button" disabled=${thinking} onClick=${ask}>
      <${Icon} name="sparkles" /><span>${thinking ? t("chk.ai.thinking") : ai ? t("chk.ai.again") : t("chk.ai")}</span>
    </button>
  </div>`;
}

export function CheckupSheet() {
  const checkup = useCheckup();
  if (!checkup.open) return null;
  const { report, loading, error } = checkup;
  const said = verdict(report);
  const change = async (body) => {
    try {
      state.report = await post("api/checkup/ignore", body);
      state.ai = null;
      changed();
    } catch (failure) {
      toast(failure.message);
    }
  };
  const ignored = report?.ignored || 0;
  return html`<${Sheet}
    label=${t("chk.title")}
    title=${t("chk.title")}
    subtitle=${report ? t("chk.checked", { when: when(report.at) }) : ""}
    onClose=${closeCheckup}
    className="checkup-sheet"
  >
    <div class=${`checkup-summary lvl-${said.level}`}>
      <${Ring} report=${report} loading=${loading} />
      <div class="checkup-words">
        <h2>${loading && !report ? t("chk.running") : said.title}</h2>
        ${said.sub && html`<p>${said.sub}</p>`}
        ${error && html`<small class="checkup-error">${t("chk.error", { error })}</small>`}
      </div>
      <button type="button" class="btn small" disabled=${loading} onClick=${() => loadCheckup(true)} title=${t("chk.run")}>
        <${Icon} name="refresh" class=${`icon${loading ? " spin" : ""}`} /><span>${loading ? t("chk.running") : t("chk.run")}</span>
      </button>
    </div>
    ${report?.explains && report.level !== "ok" && html`<${Advice} checkup=${checkup} />`}
    ${(report?.areas || [])
      .slice()
      .sort((a, b) => rank(b.level) - rank(a.level))
      .map((area) => html`<${Area} key=${area.id} area=${area} facts=${report.facts} onIgnore=${(key) => change({ key, ignore: true })} />`)}
    ${ignored > 0 &&
    html`<div class="checkup-ignored">
      <span>${ignored === 1 ? t("chk.ignored.one") : t("chk.ignored", { n: num(ignored) })}</span>
      <button type="button" class="btn small" onClick=${() => change({ all: true })}>${t("chk.unignore")}</button>
    </div>`}
  <//>`;
}

const rank = (level) => ({ ok: 0, info: 0, warn: 2, bad: 3 })[level] ?? 0;
