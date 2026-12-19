// «Avísame»: a hold on a match to come (Esports' agenda) opens RemindSheet, which keeps a reminder on
// the server (reminders.py): on the phone of who asks, said by Alexa, or both, when it starts or a few
// minutes before. A bell marks the match in the agenda, and Life shows the next ones (life.js),
// leading to «Esports».

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { dayLabel, hourLabel, untilLabel } from "../blocks.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { readPref, store, toast, writePref } from "../store.js";
import { Sheet } from "../sheet.js";
import "../strings-reminders.js";

const LAST = "remind.last"; // how the last one was asked for: the next starts the same way
const LEADS = [0, 5, 15, 30];

/** The reminder kept for an event, by its key. */
export const reminderOf = (key) => (store.reminders?.items || []).find((item) => item.key === key) || null;

/** How it reminds, in a few words: «Móvil y Alexa · 5 min antes». */
export function reminderLine(item) {
  const how = item.phone && item.voice ? t("remind.both") : item.voice ? t("remind.voice") : t("remind.phone");
  return `${how} · ${item.lead ? t("remind.lead_n", { n: item.lead }) : t("remind.lead_0")}`;
}

async function keep(body) {
  try {
    store.reminders = await post("api/reminders", body);
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  }
}

export const dropReminder = (key) => drop(key);

async function drop(key) {
  try {
    store.reminders = await post(`api/reminders?key=${encodeURIComponent(key)}`, undefined, "DELETE");
    return true;
  } catch (error) {
    toast(error.message);
    return false;
  }
}

/**
 * What a hold on an event offers: where to be told (the phone, Alexa, both) and when, then «Avisarme»;
 * once kept, the same sheet changes it or takes it away. event: { key, title, line, start, end, url,
 * kind } (start and end in ms).
 */
export function RemindSheet({ event, onClose }) {
  const kept = reminderOf(event.key);
  const last = readPref(LAST) || {};
  const [phone, setPhone] = useState(kept ? kept.phone : last.phone ?? true);
  const [voice, setVoice] = useState(kept ? kept.voice : last.voice ?? false);
  const [lead, setLead] = useState(kept ? kept.lead : last.lead ?? 5);
  const [busy, setBusy] = useState(false);
  const now = Date.now();
  const away = event.start - now;
  // The minutes before that are still ahead (all of them for a match that has not started).
  const leads = LEADS.filter((n) => n === 0 || away > n * 60_000);
  const chosen = leads.includes(lead) ? lead : 0;
  const when = [dayLabel(event.start, now), hourLabel(event.start), untilLabel(event.start, now)].filter(Boolean).join(" · ");

  const save = async () => {
    if (!phone && !voice) return;
    setBusy(true);
    writePref(LAST, { phone, voice, lead: chosen });
    const done = await keep({ ...event, start: event.start / 1000, end: event.end ? event.end / 1000 : null, phone, voice, lead: chosen });
    setBusy(false);
    if (done) {
      toast(chosen ? t("remind.kept_n", { n: chosen }) : t("remind.kept_0"));
      onClose();
    }
  };
  const remove = async () => {
    setBusy(true);
    const done = await drop(event.key);
    setBusy(false);
    if (done) {
      toast(t("remind.dropped"));
      onClose();
    }
  };

  const how = (name, icon, on, set) =>
    html`<button type="button" class="remind-how" aria-pressed=${String(on)} onClick=${() => set(!on)}>
      <span class="remind-how-icon"><${Icon} name=${icon} /></span>
      <span class="remind-how-text"><b>${t(`remind.${name}`)}</b><small>${t(`remind.${name}.sub`)}</small></span>
      <span class="remind-check" aria-hidden="true">${on && html`<${Icon} name="check" />`}</span>
    </button>`;

  return html`<${Sheet} label=${t("remind.title")} title=${event.title} subtitle=${[when, event.line].filter(Boolean).join(" · ")} className="remind-sheet" onClose=${onClose}>
    <div class="remind">
      <div class="group-title"><span>${t("remind.how")}</span></div>
      <div class="remind-hows">
        ${how("phone", "phone", phone, setPhone)}
        ${how("voice", "speaker", voice, setVoice)}
      </div>
      <div class="group-title"><span>${t("remind.when")}</span></div>
      <div class="seg remind-leads" role="group" aria-label=${t("remind.when")}>
        ${leads.map(
          (n) => html`<button type="button" key=${n} aria-pressed=${String(n === chosen)} onClick=${() => setLead(n)}>${n ? t("remind.lead_short", { n }) : t("remind.lead_0")}</button>`,
        )}
      </div>
      <div class="remind-actions">
        <button type="button" class=${`btn primary${busy ? " busy" : ""}`} disabled=${busy || (!phone && !voice)} onClick=${save}>
          <${Icon} name="bell" />${t(kept ? "remind.change" : "remind.keep")}
        </button>
        ${kept && html`<button type="button" class="btn" disabled=${busy} onClick=${remove}><${Icon} name="x" />${t("remind.drop")}</button>`}
      </div>
      ${!phone && !voice && html`<small class="hint">${t("remind.none")}</small>`}
    </div>
  </${Sheet}>`;
}

/** The reminders whose match has not ended, the soonest first (Life shows the first two). */
export const remindersAhead = (now) =>
  (store.reminders?.items || []).filter((item) => (item.end ? item.end * 1000 : item.start * 1000 + 3 * 3600_000) > now);

/** Under it in Life: «hoy · 18:00 · en 35 min · Móvil · 5 min antes», or «Ya ha empezado». */
export function reminderSub(item, now) {
  const start = item.start * 1000;
  if (start <= now) return t("remind.live");
  return [dayLabel(start, now), hourLabel(start), untilLabel(start, now), reminderLine(item)].filter(Boolean).join(" · ");
}
