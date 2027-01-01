import { dayIndex, history, median, shift, trend } from "./model.js";

// Gregorian computus (Meeus/Jones/Butcher).
export function easter(year) {
  const div = Math.floor;
  const a = year % 19, b = div(year / 100), c = year % 100;
  const f = div((b + 8) / 25), g = div((b - f + 1) / 3);
  const h = (19 * a + b - div(b / 4) - g + 15) % 30;
  const l = (32 + 2 * (b % 4) + 2 * div(c / 4) - h - c % 4) % 7;
  const m = div((a + 11 * h + 22 * l) / 451);
  return shift(year + "-03-22", h + l - 7 * m);
}

export function occasions(year, entries) {
  const sunday = easter(year);
  const fixed = [
    ["Semana Santa", shift(sunday, -7), shift(sunday, 1)],
    ["Día del Trabajo", year + "-05-01"],
    ["San Juan", year + "-06-23", year + "-06-24"],
    ["15 de agosto", year + "-08-15"],
    ["Fiesta Nacional", year + "-10-12"],
    ["Todos los Santos", year + "-11-01"],
    ["Puente de diciembre", year + "-12-06", year + "-12-08"],
    ["Navidad y Reyes", year + "-12-24", (year + 1) + "-01-06"],
  ];
  return [
    ...fixed.map(([name, from, to = from]) => ({ name, from, to })),
    ...entries.filter(r => r.kind === "occasion" && +r.from.slice(0, 4) === year),
  ].sort((a, b) => b.from.localeCompare(a.from));
}

export function direction(kg) {
  if (kg == null) return "Faltan pesajes";
  return Math.abs(kg) < 0.1 - 1e-8 ? "Estable" : kg > 0 ? "Al alza" : "A la baja";
}

export function weightTrend(days, day, span) {
  const { latest, slope } = trend(history(days, day, span));
  if (slope == null || dayIndex(day) - latest.time > 6) return direction(null);
  return direction(slope * 7);
}

export function effect(days, today, { from, to }) {
  const readings = (end, count = 7) => history(days, end, count)
    .filter(d => d.day <= today && d.weight != null).map(d => d.weight);
  const before = readings(shift(from, -1));
  const ongoing = today >= from && today <= to;
  const after = ongoing
    ? readings(today, Math.min(7, dayIndex(today) - dayIndex(from) + 1))
    : readings(shift(to, 7));
  const pending = today < from ? "Próximamente" : ongoing && after.length < 3 ? "En curso" : null;
  const change = !pending && before.length >= 3 && after.length >= 3
    ? Math.round((median(after) - median(before)) * 100) / 100 : null;
  return { before: before.length, after: after.length, pending, change, ongoing, partial: today < shift(to, 7) };
}
