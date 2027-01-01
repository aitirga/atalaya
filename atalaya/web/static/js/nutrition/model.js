export const MAX_WEEKLY_LOSS = 1.25;
const KCAL_PER_KG = 7700;
const LEARNED_BOUNDS = [0.65, 1.3]; // of what the equations and the watch say
const DAILY_PER_WEEKLY_KG = KCAL_PER_KG / 7;

export function validGuidance(cfg) {
  const maximum = cfg.autoBase ? 6500 : cfg.base;
  return Number.isFinite(cfg.intakeFloor) && cfg.intakeFloor >= 1200 && cfg.intakeFloor <= maximum &&
    Number.isFinite(cfg.deficitLimit) && cfg.deficitLimit >= 0 && cfg.deficitLimit <= maximum;
}

// Calendar arithmetic deliberately ignores DST. Dates in the journal belong to the home's day.
export const dayIndex = (day) => Math.round(Date.parse(day) / 86400000);
export const shift = (day, n) => new Date((dayIndex(day) + n) * 86400000).toISOString().slice(0, 10);
export const sum = (rows, key) => rows.reduce((total, row) => total + (row[key] || 0), 0);
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
export const median = (xs) => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  return (s[Math.floor(s.length / 2)] + s[Math.floor((s.length - 1) / 2)]) / 2;
};
export function nutrients(parts) {
  return Object.fromEntries(
    ["kcal", "protein", "carbs", "fat"].map((k) => [
      k,
      parts.some((p) => p[k] == null) ? null : parts.reduce((s, p) => s + (p[k] * p.grams) / 100, 0),
    ]),
  );
}

export function daysOf(entries, energy) {
  const days = {};
  for (const r of entries) {
    if (!r.day) continue;
    const d = (days[r.day] ??= { day: r.day, meals: [], workouts: [], measures: [], fasts: [] });
    if (r.kind === "meal") d.meals.push(r);
    if (r.kind === "workout") d.workouts.push(r);
    if (r.kind === "event") d.event = r;
    if (r.kind === "closed") d.closed = r;
    if (r.kind === "fast") d.fasts.push(r);
    if (r.kind === "measure") d.measures.push(r);
    if (energy && r.kind === "energy") {
      if (r.exercise != null) d.exercise = r.exercise;
      if (r.steps != null) d.steps = r.steps;
      if (r.active != null) d.active = r.active;
      if (r.workoutKcal != null) d.appleWorkouts = { kcal: r.workoutKcal, minutes: r.workoutMinutes, cut: r.workoutCut };
      if (r.resting != null) {
        d.resting = r.resting;
        d.restingHour = r.restingHour;
      }
      for (const k of ["distanceKm", "floors", "standHours"]) if (r[k] != null) d[k] = r[k];
    }
  }
  for (const d of Object.values(days)) {
    const weights = d.measures.filter((x) => x.weight);
    d.weight = (weights.filter((x) => x.source !== "Apple").at(-1) || weights.at(-1))?.weight;
    d.sessionMinutes = sum(d.workouts, "minutes");
    // Apple exercise can overlap any session. Use the larger total, never their sum.
    d.minutes = Math.max(d.sessionMinutes, d.exercise ?? 0);
    if (energy) {
      Object.assign(d, nutrients(d.meals.flatMap((m) => m.parts)));
      // Apple active totals already include workout calories. Never add resting or total workout energy.
      const logged = d.workouts.some((x) => x.kcal != null) ? sum(d.workouts, "kcal") : null;
      d.motion = d.active ?? logged;
      // The phone stopped halfway through the workout: what it never sent is in the session written by hand.
      if (d.active != null && logged != null && d.appleWorkouts?.cut) d.motion += Math.max(0, logged - d.appleWorkouts.kcal);
    }
  }
  return days;
}

// Pairwise median slopes (Theil–Sen) resist single weigh-in outliers.
// Smooth the observations separately, keeping time gaps instead of imputing missed days.
export function trend(series) {
  const values = series.filter((d) => d.weight != null);
  const slopes = [];
  let smooth, prev;
  const points = values.map((d) => {
    const time = dayIndex(d.day);
    const alpha = prev == null ? 1 : 1 - Math.exp(-(time - prev) / 4);
    smooth = smooth == null ? d.weight : smooth + alpha * clamp(d.weight - smooth, -2, 2);
    prev = time;
    return { ...d, time, smooth };
  });
  for (let i = 0; i < points.length; i++)
    for (let j = i + 1; j < points.length; j++) {
      const gap = points[j].time - points[i].time;
      if (gap >= 5) slopes.push((points[j].weight - points[i].weight) / gap);
    }
  const span = points.length ? points.at(-1).time - points[0].time : 0;
  const slope = span >= 7 && points.length >= 4 ? median(slopes) : null;
  const latest = points.at(-1);
  const estimate = slope == null ? null : median(points.map((p) => p.weight + slope * (latest.time - p.time)));
  const spread =
    slope == null ? null : 1.4826 * median(points.map((p) => Math.abs(p.weight + slope * (latest.time - p.time) - estimate)));
  return { points, slope, latest, estimate, span, spread };
}

// Spearman with average ranks for ties. Reject degenerate samples.
export function association(pairs) {
  const n = pairs.length;
  if (n < 10) return null;
  function ranks(k) {
    const v = pairs.map((p) => p[k]);
    return v.map((t) => v.filter((x) => x < t).length + (v.filter((x) => x === t).length - n) / 2);
  }
  const [a, b] = [ranks(0), ranks(1)];
  const dot = (x, y) => x.reduce((s, v, i) => s + v * y[i], 0);
  const scale = Math.sqrt(dot(a, a) * dot(b, b));
  return scale ? { r: dot(a, b) / scale, n } : null;
}
export function history(days, end, count) {
  return Array.from({ length: count }, (_, i) => {
    const day = shift(end, i - count + 1);
    return days[day] || { day, workouts: [], meals: [], measures: [], fasts: [] };
  });
}

function activityTotals(list) {
  return {
    minutes: sum(list, "minutes"),
    sessions: list.reduce((n, d) => n + d.workouts.length, 0),
    days: list.filter((d) => d.minutes > 0).length,
    motion: sum(list, "motion"),
    steps: sum(list, "steps"),
  };
}

/** When the phone stopped sending halfway through that day's workout, until its kcal are written by hand. */
export const workoutCut = (d) => (d?.workouts.some((r) => r.kcal != null) ? null : d?.appleWorkouts?.cut) || null;

// The live card follows the home's date, even while inspecting a past day.
export function activityWeek(days, end) {
  const fortnight = history(days, end, 14);
  const values = fortnight.slice(7);
  return { values, week: activityTotals(values), before: activityTotals(fortnight.slice(0, 7)) };
}

/** `body` is what the server estimates (evolution.py). Its maintenance goes first, day by day. */
export function model(days, end, cfg, energy, body = null) {
  const period = history(days, end, 43),
    today = period.at(-1),
    past = period.slice(0, -1);
  const fit = trend(period);
  const result = { fit, week: activityTotals(period.slice(-7)), before: activityTotals(period.slice(-14, -7)), today };
  if (!energy) return result;
  // The daily activity sensor includes movement outside workouts. Only sessions
  // earn credit: recorded ones with kcal, otherwise the workouts Atalaya detected
  // in Apple's exercise minutes. Never both, so a session counts once.
  const logged = (d) => d.workouts.filter((r) => r.kcal != null);
  const credit = (d) => (logged(d).length ? sum(logged(d), "kcal") : d.appleWorkouts?.kcal || 0);
  result.estimated = !logged(today).length && today.appleWorkouts?.kcal > 0;
  result.credit = Math.round(credit(today));
  result.usualCredit = Math.round(mean(past.slice(-28).map(credit)));
  const valid = (d) => d.closed && d.kcal > 0;
  const pairs = past.filter((d) => valid(d) && d.motion != null);
  const deltas = past
    .slice(0, -6)
    .map((d, i) => {
      const block = period.slice(i, i + 7),
        last = period[i + 7];
      if (!last.weight || !d.weight || block.filter(valid).length < 6 || block.filter((p) => p.active != null).length < 6)
        return null;
      const net =
        mean(block.filter(valid).map((p) => p.kcal)) - mean(block.filter((p) => p.active != null).map((p) => p.active));
      return [net, last.weight - d.weight];
    })
    .filter(Boolean);
  result.correlations = [association(pairs.map((d) => [d.minutes, d.kcal])), association(deltas)];
  // The phone reports cumulative resting energy. A recent midday sync is
  // not a full day. Legacy entries have no hour, so apply the range checks.
  const rests = past.slice(-28).filter((d) => d.resting >= 1000 && d.resting <= 6500 &&
    (d.restingHour == null || d.restingHour >= 22));
  const watch = rests.filter((d) => dayIndex(end) - dayIndex(d.day) <= 14 &&
    Number.isFinite(d.active) && d.active >= 0 && d.resting + d.active >= 1200 && d.resting + d.active <= 6500);
  result.watchDays = watch.length;
  result.resting = median(rests.map((d) => d.resting));
  result.restDays = rests.length;
  // Separate medians keep the movement term reversible on variable days.
  if (watch.length >= 7) result.appleBase = Math.round(median(watch.map((d) => d.resting)) +
    median(watch.map((d) => d.active)));
  if (!cfg.adaptive || !cfg.adult) {
    if (cfg.base) result.goal = cfg.base;
    return result;
  }
  const fitted = trend(past);
  const measured = fitted.points;
  const window = measured.length ? past.filter((d) => d.day >= measured[0].day && d.day < measured.at(-1).day) : [];
  const closed = window.filter(valid),
    avg = mean(closed.map((d) => d.kcal));
  const fresh = fitted.latest && dayIndex(end) - fitted.latest.time <= 7;
  const recent = fit.latest && dayIndex(end) - fit.latest.time <= 6;
  const ready =
    fresh &&
    recent &&
    fitted.span >= 28 &&
    measured.length >= 20 &&
    closed.length >= Math.ceil(0.9 * window.length) &&
    fitted.slope != null &&
    Math.abs(fitted.slope) < (cfg.autoBase ? 0.2 : 0.15) &&
    fitted.spread < 1.6;
  // Local energy-balance approximation, never an RMR/BMR measurement or a long-term weight model.
  const estimate = ready ? avg - fitted.slope * KCAL_PER_KG : null;
  const observed = estimate >= 1200 && estimate <= 6500 ? estimate : null;
  const movement = closed.filter((d) => d.active != null);
  if (observed && movement.length >= 0.9 * closed.length) {
    const remainder = observed - mean(movement.map((d) => d.active));
    if (remainder > 0) result.remainder = remainder;
  }
  const apple = cfg.autoBase && result.appleBase ? watch : past.filter((d) => d.active != null && d.active >= 0 && d.active <= 6500);
  const sessions = past.filter((d) => d.active == null && valid(d));
  const appleActivity = apple.length >= 7 ? median(apple.map((d) => d.active)) : null;
  const sessionActivity = sessions.length >= 7 ? mean(sessions.map((d) => d.motion || 0)) : null;
  const seeded = cfg.autoBase && Number.isFinite(cfg.basal) && cfg.basal >= 1000 && cfg.basal <= 6500;
  let base = cfg.autoBase ? result.appleBase ?? observed : cfg.base;
  const usualActivity = appleActivity ?? sessionActivity ?? 0;
  if (seeded) {
    // The editable starting estimate keeps the weight of seven readings.
    // Recompute from original inputs, never feed yesterday's estimate back in.
    const weight = rests.length / (rests.length + 7);
    result.basal = Math.round(cfg.basal + weight * clamp((result.resting ?? cfg.basal) - cfg.basal, -500, 500));
    base = result.basal + usualActivity;
  }
  Object.assign(result, { observed, closed: closed.length, span: fitted.span, weights: measured.length });
  if (!base && !(cfg.autoBase && body?.upkeep?.[end])) return result;
  // Food and weight estimate total expenditure, not basal metabolism.
  let learned = observed != null ? clamp((observed - base) * 0.5, -250, 250) : 0;
  const filtered = cfg.autoBase && body?.upkeep?.[end];
  if (filtered) {
    // The equations and the watch set the ground, the diary and the scale correct it, in the kcal
    // of the diary: most people write down less than they eat. The bounds stop a wild one.
    base = filtered[3];
    learned = clamp(filtered[0], LEARNED_BOUNDS[0] * base, LEARNED_BOUNDS[1] * base) - base;
    result.margin = filtered[1];
    result.basal = filtered[2];
  }
  const total = base + learned;
  const selectedPace = clamp(cfg.pace || 0, 0, MAX_WEEKLY_LOSS);
  const review = cfg.review?.pace === selectedPace && cfg.review.target === cfg.target ? cfg.review : null;
  const relaxed = !!review?.relaxedOn && end >= review.relaxedOn && selectedPace > 1;
  const desiredPace = relaxed ? 1 : selectedPace;
  let paceReason = null;
  if (desiredPace > 0) {
    // The summary omits height after server validation. Only the editor has an unvalidated profile.
    if (!cfg.target || ("height" in cfg && (!cfg.height || cfg.target < 18.5 * (cfg.height / 100) ** 2)))
      paceReason = "profile";
    else if (!recent) paceReason = "weight";
    else if (Math.min(fit.latest.weight, fit.estimate ?? fit.latest.weight) <= cfg.target) paceReason = "target";
  }
  const remaining = paceReason || !desiredPace ? 0 : Math.min(fit.latest.weight, fit.estimate ?? fit.latest.weight) - cfg.target;
  const requested = Math.min(desiredPace, remaining) * DAILY_PER_WEEKLY_KG;
  // Keep the starting goal independent of today's activity sensor.
  const reference = usualActivity < total ? usualActivity : 0;
  const baseline = total - reference;
  // The closest feasible deficit is the smallest of the requested amount and each upper bound.
  const guided = cfg.guided === true && validGuidance(cfg);
  if (cfg.guided && !guided && desiredPace) paceReason = "guidance";
  const floor = guided ? cfg.intakeFloor : Math.max(1200, 0.8 * (filtered ? total : base));
  const limit = guided ? cfg.deficitLimit : total * 0.18;
  const planned = paceReason ? 0 : Math.min(requested, limit);
  const room = Math.max(0, baseline - floor);
  const deficit = Math.min(planned, room);
  if (!paceReason && deficit < requested) {
    paceReason = room < limit ? "floor" : guided ? "limit" : "percent";
  } else if (!paceReason && remaining < desiredPace) paceReason = "remaining";
  // Apply the minimum before crediting workouts so it cannot absorb a session.
  const startingGoal = Math.max(Math.ceil(floor), Math.round(baseline - planned));
  return {
    ...result,
    goal: startingGoal + result.credit,
    base,
    learned,
    total,
    deficit,
    startingGoal,
    baseline,
    reference,
    desiredPace,
    review,
    relaxed,
    paceReason,
    floor,
    appliedPace: deficit / DAILY_PER_WEEKLY_KG,
    paceLimited: paceReason !== null,
  };
}

/** What was eaten lately, newest first and each food once, with the amount it had then. */
export function recentFoods(entries, limit = 10) {
  const seen = new Set(),
    out = [];
  const meals = (entries || []).filter((r) => r.kind === "meal").sort((a, b) => (b.day || "").localeCompare(a.day || "") || (b.at || 0) - (a.at || 0));
  for (const m of meals)
    for (const p of m.parts || []) {
      const key = (p.name || "").trim().toLowerCase();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(p);
      if (out.length >= limit) return out;
    }
  return out;
}

// Keep the ring target fixed and compare gross food intake in the recap.
export function calorieBalance(stats, meal = 0, additional = 0) {
  const base = stats.startingGoal ?? stats.goal;
  const credit = stats.credit + additional;
  const eaten = Math.round(stats.today.kcal || 0) + meal;
  const net = eaten - credit;
  return { base, net, limit: base ? base + credit : null, eaten, credit, remaining: base ? base - net : null };
}

export function mealMargin(stats, meal = 0, additional = 0) {
  return calorieBalance(stats, meal, additional).remaining;
}
