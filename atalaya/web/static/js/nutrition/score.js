import { calorieBalance, history, shift, trend, sum, model, dayIndex } from "./model.js";

export function evaluation(predictions, days, end, count = 30) {
  const window = predictions.filter((p) => p.day <= end && p.day > shift(end, -count));
  const values = window
    .filter((p) => days[p.day]?.weight)
    .map((p) => {
      const actual = days[p.day].weight,
        error = p.predicted - actual;
      const gain = Math.abs(p.baseline - actual) - Math.abs(error);
      return { ...p, actual, error, gain, hit: p.band == null ? null : Math.abs(error) <= p.band + 1e-9 };
    })
    .sort((a, b) => a.day.localeCompare(b.day));
  const bands = values.filter((v) => v.hit != null);
  const mean = (list, f) => (list.length ? list.reduce((v, p) => v + f(p), 0) / list.length : null);
  const mae = (list) => mean(list, (p) => Math.abs(p.error));
  const size = Math.floor(values.length / 2);
  return {
    values,
    missing: window.length - values.length,
    gain: mean(values, (p) => p.gain),
    bands: bands.length,
    hits: bands.filter((v) => v.hit).length,
    mae: mae(values),
    bias: mean(values, (p) => p.error),
    base: mean(values, (p) => Math.abs(p.baseline - p.actual)),
    change: size >= 4 ? mae(values.slice(-size)) - mae(values.slice(0, size)) : null,
  };
}

/**
 * The forecast to show on `day`: the next day's. Today, until the scale speaks, it is still the one
 * issued yesterday for today: tomorrow's is sharper with today's weight.
 */
export function upcoming(predictions, days, day, today) {
  const on = (date) => predictions.find((p) => p.day === date);
  return (day === today && !days[day]?.weight && on(day)) || on(shift(day, 1));
}

export function overview(data, days, cfg, end) {
  const s = model(days, end, cfg, data.energy, data.body),
    d = s.today;
  const out = [];
  function item(label, value, goal, status, tone = "neutral") {
    out.push({ label, value, goal, status, tone });
  }
  const grade = (a, b) =>
    a == null ? ["Sin datos"] : b == null ? ["Sin meta"] : a >= b ? ["Cumplido", "met"] : ["Pendiente", "near"];
  if (data.energy) {
    const limit = s.goal ? calorieBalance(s).limit : null;
    const value = d.meals.length ? Math.round(d.kcal) : null;
    const tag = !value
      ? ["Sin datos"]
      : !d.closed
        ? ["Por cerrar", "open"]
        : !limit
          ? ["Sin meta"]
          : Math.abs(value / limit - 1) <= 0.1
            ? ["En rango", "met"]
            : [value < limit ? "Por debajo" : "Por encima", "near"];
    item("Energía", value == null ? "—" : value + " kcal", limit ? "Meta " + limit + " ±10 %" : "Sin meta", ...tag);
  } else {
    const n = d.meals.length;
    item(
      "Comidas",
      n ? n + " apuntadas" : "—",
      cfg.meals ? cfg.meals + " al día" : "Diario",
      ...grade(n || null, cfg.meals),
    );
  }
  const fasts = data.entries.filter((r) => r.kind === "fast" && r.end && r.endDay === end);
  const hours = fasts.length ? Math.max(...fasts.map((x) => (x.end - x.start) / 3600000)) : null;
  item(
    "Ayuno",
    hours == null ? "—" : hours.toFixed(1).replace(".", ",") + " h",
    cfg.fastHours ? "Meta " + cfg.fastHours + " h" : "Finalizado",
    ...grade(hours, cfg.fastHours),
  );
  const mins = s.week.minutes;
  item(
    "Deporte",
    mins ? Math.round(mins) + " min" : "—",
    cfg.minutes ? cfg.minutes + " min / 7 días" : "Últimos 7 días",
    ...grade(mins || null, cfg.minutes),
  );
  if (data.entries.some(r => r.kind === "weightPrivacy" && r.hidden)) return out;
  const w = s.fit.latest;
  let tag = ["Sin datos"];
  if (d.weight && w && dayIndex(end) - w.time <= 6) {
    if (!cfg.target) tag = ["Sin meta"];
    else if (Math.abs(w.weight - cfg.target) < 0.5) tag = ["En meta", "met"];
    else if (s.fit.slope == null) tag = ["Aprendiendo", "open"];
    else if (Math.abs(s.fit.slope * 7) < 0.05) tag = ["Estable", "open"];
    else tag = (cfg.target - w.weight) * s.fit.slope > 0 ? ["Acercándote", "met"] : ["Revisar", "near"];
  }
  item(
    "Peso",
    d.weight ? d.weight.toLocaleString("es-ES", { maximumFractionDigits: 1 }) + " kg" : "—",
    cfg.target ? "Meta " + cfg.target + " kg" : "Tendencia",
    ...tag,
  );
  return out;
}

export function periodStats(days, end, count) {
  const period = history(days, end, count);
  const complete = period.filter((x) => x.closed && x.kcal > 0);
  const weights = period.filter((d) => d.weight);
  return {
    meals: period.reduce((n, d) => n + d.meals.length, 0),
    logged: period.filter((d) => d.meals.length).length,
    kcal: complete.length ? sum(complete, "kcal") / complete.length : null,
    closed: complete.length,
    minutes: sum(period, "minutes"),
    workouts: period.reduce((n, d) => n + d.workouts.length, 0),
    weight: weights.at(-1)?.weight,
    change: weights.length >= 2 ? weights.at(-1).weight - weights[0].weight : null,
    slope: trend(period).slope,
  };
}

export function calendarRange(day, mode, today, offset = 0) {
  let start, next;
  if (mode === "month") {
    const [y, m] = day.split("-").map(Number);
    const first = (i) => new Date(Date.UTC(y, m - 1 + offset + i, 1)).toISOString().slice(0, 10);
    start = first(0);
    next = first(1);
  } else {
    start = shift(day, offset * 7 - ((new Date(day).getUTCDay() + 6) % 7));
    next = shift(start, 7);
  }
  const last = shift(next, -1);
  const end = last < today ? last : today;
  return {
    start,
    end,
    last,
    next,
    n: dayIndex(end) - dayIndex(start) + 1,
    size: dayIndex(next) - dayIndex(start),
    current: next > today,
  };
}

export function calendarStats(days, entries, range, limit = range.n) {
  const n = Math.min(range.n, limit);
  const end = shift(range.start, n - 1);
  const stats = periodStats(days, end, n);
  const weights = history(days, end, n).filter((d) => d.weight);
  const fasts = entries.filter((f) => f.kind === "fast" && f.end && f.endDay >= range.start && f.endDay <= end);
  return {
    ...range,
    ...stats,
    n,
    end,
    fasts,
    meanWeight: weights.length ? sum(weights, "weight") / weights.length : null,
    weighed: weights.length,
    hours: fasts.length ? fasts.reduce((a, f) => a + (f.end - f.start) / 3600000, 0) / fasts.length : null,
    mealsPerDay: stats.logged ? stats.meals / stats.logged : null,
    pace: stats.minutes ? (stats.minutes * 7) / n : null,
  };
}

export function comparePeriods(days, data, day, mode) {
  const range = calendarRange(day, mode, data.today);
  const previous = calendarRange(day, mode, data.today, -1);
  const current = calendarStats(days, data.entries, range);
  // Compare ongoing periods at equal elapsed time, including March after a short February.
  const length = range.current ? Math.min(range.n, previous.n) : undefined;
  const baseline = calendarStats(days, data.entries, previous, length);
  const sample = length && length < range.n ? calendarStats(days, data.entries, range, length) : current;
  return { current, baseline, sample };
}
