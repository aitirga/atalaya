// The rhythm of a whole song in a few choices: a style, who plays and how strong. Each part keeps its chords, its
// length and its levels. What is finer than this is done part by part, in Ajustes.
import { syllables, unfolded } from "../songbook/model.js";
import { METERS, STYLES, arrangePart, styleOf } from "./songs-styles.js";

export const GROUPS = [
  { value: "drums", label: "Solo ritmo" }, { value: "duo", label: "+ Bajo" }, { value: "band", label: "Grupo" },
];
export const ENERGIES = ["Suave", "Media", "Alta"].map((label, value) => ({ label, value }));

/** The style that all the parts have, or null. */
export function songStyle({ meter, parts }) {
  const first = styleOf(parts[0], meter);
  return first && parts.every((part) => part.style === first.id) ? first : null;
}

/** What to call it: a rhythm edited beyond a style, or of one that is no longer here, is theirs. */
export const rhythmName = (plan) => songStyle(plan)?.name ??
  (plan.parts.every((part) => styleOf(part, plan.meter)) ? "Varios" : "Propio");

export function groupOf({ parts }) {
  if (!parts.some((part) => part.on[0])) return null;
  if (parts.some((part) => part.on.slice(2).some(Boolean))) return "band";
  return parts.some((part) => part.on[1]) ? "duo" : "drums";
}

const dressed = (part, meter, energy, adapt = true) => {
  const style = styleOf(part, meter);
  return style && arrangePart(part, style, { group: "keep", energy, adapt }).rows;
};

/** How strong it is, or null once somebody has edited the hits. A new arrangement has the same ones in every part. */
export const energyOf = ({ meter, parts }) => [1, 0, 2].find((energy) => [true, false].some((adapt) =>
  parts.every((part) => dressed(part, meter, energy, adapt)?.every((row, i) => row === part.rows[i])))) ?? null;

export const withGroup = (plan, group) => ({ ...plan,
  parts: plan.parts.map((part) => ({ ...part, on: arrangePart(part, STYLES[0], { group }).on })) });

export const withEnergy = (plan, energy) => ({ ...plan,
  parts: plan.parts.map((part) => ({ ...part, rows: dressed(part, plan.meter, energy) ?? part.rows })) });

/** Another style in the whole song. Its own tempo comes with it, unless they had chosen one in this same meter. */
export function withStyle(plan, style) {
  const before = songStyle(plan), energy = energyOf(plan) ?? 1;
  const chosen = style.meter === plan.meter && plan.bpm !== before?.bpm;
  const { pickup, ...rest } = plan;
  return { ...rest, meter: style.meter, bpm: chosen ? plan.bpm : style.bpm,
    ...(pickup < METERS[style.meter].cells && { pickup }),
    parts: plan.parts.map((part) => arrangePart(part, style, { group: "keep", energy, adapt: true, fills: part.fills ?? true })) };
}

/** The eighths sung before the first bar. None is not written down. */
export function withPickup({ pickup, ...plan }, cells) {
  const next = Math.max(0, Math.min(METERS[plan.meter].cells - 1, cells));
  return next ? { ...plan, pickup: next } : plan;
}

/** Whether the words begin before the first chord, as with an upbeat. */
export function startsBefore(song) {
  const first = unfolded(song).sections.flatMap((section) => section.lines).find((line) => line.chords.length);
  if (!first) return false;
  const at = Math.min(...first.chords.map((chord) => chord.at));
  return syllables(first.text).some((beat) => beat.after <= at);
}
