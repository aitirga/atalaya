import { dayIndex, shift } from "./model.js";

// Pure sums over what the server estimates (evolution.py): `days` {day: [level, margin]} and `ahead`,
// one point a week for a year with the usual course and what each extra 1,000 kcal a day would change.

/** The weeks to come at the pace of the last four weeks, which is what "at this rate" means. */
export const steady = (body) =>
  body?.ahead?.length
    ? [{ days: 0, kg: body.now.level, margin: body.now.margin }, ...body.ahead.map((p) => ({ days: p.days, kg: p.steady, margin: p.error }))]
    : [];

/** The weeks to come. Without an intake, the likely course; with one, eating that much every day. */
export function project(body, intake = null) {
  if (!body?.ahead?.length) return [];
  const start = { days: 0, kg: body.now.level, margin: body.now.margin };
  const extra = intake == null || !body.energy ? null : (intake - body.energy.total) / 1000;
  return [
    start,
    ...body.ahead.map((p) =>
      extra == null
        ? { days: p.days, kg: p.mid, margin: p.margin }
        : { days: p.days, kg: body.now.level + p.per * extra, margin: p.error },
    ),
  ];
}

/** A point between weeks, on a straight line. */
export function at(points, days) {
  const i = points.findIndex((p) => p.days >= days);
  if (i < 0) return points.at(-1);
  if (!i) return points[0];
  const [a, b] = [points[i - 1], points[i]];
  const part = (days - a.days) / (b.days - a.days);
  return { days, kg: a.kg + part * (b.kg - a.kg), margin: a.margin + part * (b.margin - a.margin) };
}

function crossing(points, target, side, down) {
  const gap = (p) => (p.kg + side * p.margin - target) * (down ? 1 : -1);
  for (let i = 1; i < points.length; i++) {
    const [a, b] = [gap(points[i - 1]), gap(points[i])];
    if (b <= 0) return a <= 0 ? points[i - 1].days : points[i - 1].days + (a / (a - b)) * (points[i].days - points[i - 1].days);
  }
  return null;
}

/**
 * Days until the target: the expected ones, and the first and last inside the margin.
 * Null for a value past the year. Nothing at all when the target is already there.
 */
export function reach(points, target) {
  if (!target || points.length < 2 || Math.abs(points[0].kg - target) < 0.3) return null;
  const down = points[0].kg > target;
  const days = [0, down ? -1 : 1, down ? 1 : -1].map((side) => crossing(points, target, side, down));
  return { days: days[0], early: days[1], late: days[2], down };
}

/** Weigh-ins, level and margin of the last `count` days up to `end`. */
export function levels(body, end, count) {
  const first = dayIndex(end) - count + 1;
  return Array.from({ length: count }, (_, i) => {
    const day = shift(end, i - count + 1);
    const known = body?.days?.[day];
    return known && { i, time: first + i, day, kg: known[0], margin: known[1] };
  }).filter(Boolean);
}
