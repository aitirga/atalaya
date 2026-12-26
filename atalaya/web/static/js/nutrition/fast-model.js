// Fasts as the editor handles them: days of the calendar and clock times, always in local time.

import { shift } from "./model.js";

export const HOUR = 3600000;
const USUAL = { start: "21:00", end: "11:00" };

export const clock = (ms) => {
  const d = new Date(ms);
  return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
};
export const dayOf = (ms) => {
  const d = new Date(ms);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
};
export const at = (day, time) => new Date(day + "T" + time).getTime();
export const duration = (ms) => {
  const minutes = Math.max(0, Math.round(ms / 60000));
  return Math.floor(minutes / 60) + " h " + String(minutes % 60).padStart(2, "0") + " min";
};

export const running = (entries) => entries.find((r) => r.kind === "fast" && !r.end);
/** The finished ones by the day they ended, which is the day they count for, oldest first. */
export function finished(entries) {
  const days = {};
  for (const r of entries) if (r.kind === "fast" && r.end) (days[dayOf(r.end)] ??= []).push(r);
  for (const list of Object.values(days)) list.sort((a, b) => a.end - b.end);
  return days;
}

/** The usual hours: those of the last fast that ended before `day`, or else of the closest one after it. */
export function habit(entries, day) {
  const done = entries.filter((r) => r.kind === "fast" && r.end).sort((a, b) => b.end - a.end);
  const last = done.find((r) => dayOf(r.end) <= day) || done.at(-1);
  return last && last.end - last.start < 24 * HOUR ? { start: clock(last.start), end: clock(last.end) } : USUAL;
}

/** A first guess for a fast that ended on `day`, at the usual hours and never in the future. */
export function propose(entries, day, now) {
  const usual = habit(entries, day);
  const end = Math.min(at(day, usual.end), Math.floor(now / 60000) * 60000);
  const same = at(day, usual.start);
  return { start: same < at(day, usual.end) && same < end ? same : at(shift(day, -1), usual.start), end };
}

/** Since when somebody who forgot to say so is fasting: the usual hour, or a while ago if that one is taken. */
export function since(entries, now) {
  const today = dayOf(now), { start } = habit(entries, today);
  const usual = at(today, start) < now ? at(today, start) : at(shift(today, -1), start);
  if (!problem(entries, { start: usual, end: null }, now)) return usual;
  const last = Math.max(0, ...entries.filter((r) => r.kind === "fast" && r.end).map((r) => r.end));
  return Math.max(last, Math.floor((now - HOUR) / 60000) * 60000);
}

/** Why these hours cannot be saved, or null. `other` is the fast they run into. */
export function problem(entries, { id, start, end }, now) {
  if (!Number.isFinite(start) || (end !== null && !Number.isFinite(end))) return { text: "Pon las dos horas." };
  if (start > now || (end !== null && end > now)) return { text: "Esa hora aún no ha llegado." };
  if (end !== null && end <= start) return { text: "El final tiene que ir después del inicio." };
  const other = entries.find(
    (r) => r.kind === "fast" && r.id !== id && (end ?? Infinity) > r.start && (r.end ?? Infinity) > start,
  );
  return other ? { text: "Se cruza con otro ayuno", other } : null;
}
