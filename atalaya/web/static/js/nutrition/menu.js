import { calorieBalance, dayIndex, nutrients } from "./model.js";
import { portionOf, stepOf } from "./portions.js";

// The rest of the day as real dishes. The weight model sets the goal (model.js); here what is left of
// it is shared among the meals to come the way this person usually shares it, and each one takes the
// dish that fits best: their own first, then the ideas of foods.py.

const MOMENTS = [
  { slot: "Desayuno", until: 11, usual: 420, least: 200 },
  { slot: "Comida", until: 16, usual: 720, least: 350 },
  { slot: "Merienda", until: 20, usual: 220, least: 100 },
  { slot: "Cena", until: 24, usual: 600, least: 300 },
];
const SIZES = [0.7, 1.35]; // a dish is served smaller or larger than usual, never turned into another
const OPTIONS = 8;
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const total = (list, key) => list.reduce((sum, x) => sum + (x[key] || 0), 0);
const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const title = (name) => (name || "").trim().toLowerCase();

/** What each moment of the day usually holds: its kcal, and how many days it is eaten at all. */
export function habits(days, today) {
  const known = Object.values(days).filter((d) => {
    const ago = dayIndex(today) - dayIndex(d.day);
    return ago > 0 && ago <= 42 && d.closed && d.kcal > 0;
  });
  return MOMENTS.map((m) => {
    if (known.length < 5) return { ...m, share: 1 };
    const eaten = known.map((d) => total(d.meals.filter((x) => x.slot === m.slot).map((x) => nutrients(x.parts)), "kcal")).filter((kcal) => kcal >= 60);
    return { ...m, share: eaten.length / known.length, usual: eaten.length ? median(eaten) : m.usual };
  });
}

/**
 * Grams of protein for a day: 1.6 per kilo when training or losing weight, 1.3 otherwise (Morton 2018).
 * Fat needs little of it, so above a BMI of 25 the kilos are those of that BMI.
 */
export function proteinGoal(stats, cfg) {
  const weight = stats.fit?.estimate ?? stats.fit?.latest?.weight;
  if (!weight || !cfg.adult) return null;
  const kilos = cfg.height ? Math.min(weight, 25 * (cfg.height / 100) ** 2) : weight;
  return Math.round((kilos * (stats.desiredPace > 0 || stats.week?.minutes >= 90 ? 1.6 : 1.3)) / 5) * 5;
}

/** Every dish worth proposing, each once, with when it was eaten and at which moments. */
function dishes(entries, ideas, today) {
  const found = new Map();
  const put = (dish, more) => {
    const { kcal, protein } = nutrients(dish.parts || []);
    if (!title(dish.name) || !(kcal >= 60)) return null;
    const key = title(dish.name);
    const known = found.get(key) || { times: {}, ago: 99, slots: [], idea: true };
    found.set(key, { ...known, name: dish.name.trim(), parts: dish.parts, steps: dish.steps || known.steps, kcal, protein: protein || 0, ...more(known) });
  };
  for (const idea of ideas || []) put(idea, () => ({ slots: idea.slots || [] }));
  for (const r of entries) if (r.kind === "recipe") put(r, (d) => ({ idea: false, saved: true, slots: d.slots.length ? d.slots : ["Comida", "Cena"] }));
  const meals = entries.filter((r) => r.kind === "meal" && dayIndex(today) - dayIndex(r.day) <= 90 && r.day <= today);
  for (const r of meals.sort((a, b) => a.day.localeCompare(b.day)))
    put(r, (d) => ({
      idea: false,
      ago: dayIndex(today) - dayIndex(r.day),
      times: { ...d.times, [r.slot]: (d.times[r.slot] || 0) + 1 },
      // A saved dish keeps its own recipe. A meal is as it was served the last time.
      ...(d.saved && { parts: d.parts, kcal: d.kcal, protein: d.protein }),
    }));
  return [...found.values()];
}

/** Amounts people can serve: whole eggs, half apples, teaspoons, and the rest to five or ten grams. */
function serve(food, size) {
  const { id, low, high, ...part } = food;
  const portion = portionOf(food);
  const step = portion.kind === "count" ? stepOf(portion.unit) * portion.unit.grams : portion.kind === "spoon" ? portion.units[0].grams : food.grams >= 100 ? 10 : food.grams >= 30 ? 5 : 1;
  return { ...part, grams: Math.round(Math.max(step, Math.round((food.grams * size) / step) * step) * 10) / 10 };
}
const served = (dish, size) => {
  const parts = dish.parts.map((p) => serve(p, size));
  const { kcal, protein } = nutrients(parts);
  return { ...dish, parts, size, kcal, protein: protein || 0 };
};

// Lower is better. A quarter off the kcal weighs like having eaten it yesterday.
function cost(dish, moment) {
  const size = clamp(moment.kcal / dish.kcal, ...SIZES);
  const often = dish.times[moment.slot] || 0;
  return (
    (2 * Math.abs(dish.kcal * size - moment.kcal)) / moment.kcal +
    0.3 * Math.abs(1 - size) +
    (dish.ago < 1 ? 1 : dish.ago < 2 ? 0.5 : dish.ago < 3 ? 0.25 : 0) +
    (dish.idea ? 0.15 : dish.saved ? 0 : often < 2 ? 0.25 : 0) -
    0.3 * Math.min(1, often / 6)
  );
}

/** The cheapest set of one dish per moment, counting the protein they add up to and repeated dishes. */
function choose(moments, need) {
  let best = null;
  const walk = (i, picked, sum) => {
    if (i === moments.length) {
      const protein = picked.reduce((all, d, j) => all + d.protein * clamp(moments[j].kcal / d.kcal, ...SIZES), 0);
      const score = sum + (need > 0 ? 1.5 * Math.max(0, 1 - protein / need) : 0);
      if (!best || score < best.score) best = { score, picked };
      return;
    }
    for (const o of moments[i].options) walk(i + 1, [...picked, o.dish], sum + o.cost + (picked.includes(o.dish) ? 1 : 0));
  };
  walk(0, [], 0);
  return best.picked;
}

/**
 * The meals to come today, or null when none is left or there is no goal.
 * `swaps` {slot: n} takes the n-th alternative of a meal and leaves the others alone.
 */
export function menu({ entries, ideas, days, stats, cfg, today, hour, swaps = {} }) {
  const balance = calorieBalance(stats);
  if (!balance.limit) return null;
  const eatenAt = (slot) => total(stats.today.meals.filter((m) => m.slot === slot).map((m) => nutrients(m.parts)), "kcal");
  const open = habits(days, today).filter((m) => m.share >= 0.3 && eatenAt(m.slot) < 60);
  // A meal whose hour has gone is more likely eaten and not written down than skipped.
  const missing = open.filter((m) => hour >= m.until && m.share >= 0.6);
  const pending = open.filter((m) => hour < m.until);
  if (!pending.length || stats.today.closed) return null;
  const share = total([...missing, ...pending], "usual");
  const left = balance.remaining;
  const all = dishes(entries, ideas, today);
  const moments = pending
    .map((m) => {
      const kcal = Math.max(m.least, (left * m.usual) / share);
      const options = all
        .filter((d) => d.slots.includes(m.slot) || d.times[m.slot])
        .map((dish) => ({ dish, cost: cost(dish, { ...m, kcal }) }))
        .sort((a, b) => a.cost - b.cost);
      return { ...m, kcal, every: options, options: options.slice(0, OPTIONS) };
    })
    .filter((m) => m.options.length);
  if (!moments.length) return null;
  const goal = proteinGoal(stats, cfg);
  const eaten = stats.today.protein || 0;
  const reserved = total(missing, "usual") / share;
  const need = goal ? Math.max(0, goal - eaten) * (1 - reserved) : 0;
  const picked = choose(moments, need).map((dish, i) => {
    const turn = swaps[moments[i].slot] || 0;
    const others = moments[i].every.filter((o) => o.dish !== dish).slice(0, 11);
    const at = turn % (others.length + 1);
    return at ? others[at - 1].dish : dish;
  });
  let meals = picked.map((d, i) => served(d, clamp(moments[i].kcal / d.kcal, ...SIZES)));
  // What one dish could not take, the next ones can.
  const wanted = total(moments, "kcal");
  meals = meals.map((m, i) => {
    const off = wanted - total(meals, "kcal");
    if (Math.abs(off) < 0.04 * wanted) return m;
    const size = clamp((m.kcal + off) / picked[i].kcal, ...SIZES);
    return (meals[i] = served(picked[i], size));
  });
  const kcal = total(meals, "kcal"),
    protein = total(meals, "protein");
  return {
    meals: meals.map((m, i) => ({ slot: moments[i].slot, name: m.name, parts: m.parts, steps: m.steps, kcal: m.kcal, protein: m.protein, idea: m.idea, more: moments[i].every.length > 1 })),
    missing: missing.map((m) => ({ slot: m.slot, kcal: (Math.max(0, left) * m.usual) / share })),
    left,
    kcal,
    protein,
    goal,
    day: { kcal: balance.eaten + kcal, protein: eaten + protein, limit: balance.limit },
    free: left - kcal - Math.max(0, left) * reserved,
  };
}
