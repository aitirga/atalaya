import { history, shift, trend, sum, model, dayIndex } from "./model.js";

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

export function overview(data, days, cfg, end) {
  const s = model(days, end, cfg, data.energy),
    d = s.today;
  const out = [];
  function item(label, value, goal, status, tone = "neutral") {
    out.push({ label, value, goal, status, tone });
  }
  const grade = (a, b) =>
    a == null ? ["Sin datos"] : b == null ? ["Sin meta"] : a >= b ? ["Cumplido", "met"] : ["Pendiente", "near"];
  if (data.energy) {
    const value = d.meals.length ? Math.round(d.kcal) : null;
    const tag = !value
      ? ["Sin datos"]
      : !d.closed
        ? ["Por cerrar", "open"]
        : !s.goal
          ? ["Sin meta"]
          : Math.abs(value / s.goal - 1) <= 0.1
            ? ["En rango", "met"]
            : [value < s.goal ? "Por debajo" : "Por encima", "near"];
    item("Energía", value == null ? "—" : value + " kcal", s.goal ? "Meta " + s.goal + " ±10 %" : "Sin meta", ...tag);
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
