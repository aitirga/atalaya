// The physique goal: a few proportions read from the front scan, each with a demanding classical target,
// on a personal scale where the starting point is the level the person gives himself (4.5 by default)
// and 10 is the goal. Everything comes from front widths, which every scan has, so sessions stay comparable.
// The canon numbers follow the classic V-taper ideals (golden-ratio shoulders, read here between the joints;
// McCallum's chest/waist,
// a flat abdomen and arms in proportion to the frame). They are aims, not health measures.

const shoulders = (row) => row?.shoulderSpan ?? row?.shoulderWidth ?? null;
const ratio = (a, b) => (a && b ? a / b : null);

export const CRITERIA = [
  {
    key: "vtaper",
    name: "Forma en V",
    detail: "hombros ÷ cintura",
    up: true,
    // Between the shoulder joints, not the deltoids: 1.5 here is a strong V (about 1.6 in circumferences).
    canon: 1.5,
    min: 1,
    max: 2.2,
    digits: 2,
    read: (row) => ratio(shoulders(row), row?.waistWidth),
  },
  {
    key: "chest",
    name: "Pecho",
    detail: "pecho ÷ cintura",
    up: true,
    canon: 1.3,
    min: 0.9,
    max: 1.8,
    digits: 2,
    read: (row) => ratio(row?.chestWidth, row?.waistWidth),
  },
  {
    key: "belly",
    name: "Abdomen plano",
    detail: "abdomen − cintura · cm",
    up: false,
    canon: -0.5,
    min: -5,
    max: 8,
    digits: 1,
    read: (row) => (row?.bellyWidth != null && row?.waistWidth != null ? row.bellyWidth - row.waistWidth : null),
  },
  {
    key: "arm",
    name: "Brazos",
    detail: "bíceps ÷ hombros",
    up: true,
    canon: 0.32,
    min: 0.15,
    max: 0.6,
    digits: 2,
    read: (row) => ratio(row?.armWidth, shoulders(row)),
  },
  {
    key: "definition",
    name: "Definición",
    detail: "relieve del abdomen · /10",
    up: true,
    canon: 8,
    min: 0,
    max: 10,
    digits: 1,
    // Only the current algorithm: older readings used another scale.
    read: (row) => (row?.definitionV === 2 ? (row.definition ?? null) : null),
  },
];
export const DEFAULT_LEVEL = 4.5;

export const goalsOf = (physique) =>
  Object.fromEntries(CRITERIA.map((c) => [c.key, physique?.goals?.[c.key] ?? c.canon]));

/**
 * The personal score of one value: the starting value sits at `level`, the goal at 10, in a straight line.
 * Past the goal it stays at 10; going backwards it keeps falling, down to 0.
 */
export function criterionScore(value, base, goal, level, up, reach = 1) {
  if (value == null || base == null || goal == null) return null;
  const dir = up ? 1 : -1;
  let span = (goal - base) * dir;
  // Already at the goal when it was set: measure any slip against `reach` instead.
  if (span <= 0) span = reach;
  const missing = (goal - value) * dir;
  if (missing <= 0) return 10;
  const score = 10 - (10 - level) * (missing / span);
  return Math.max(0, Math.min(10, Math.round(score * 10) / 10));
}

/** The scans with front widths, oldest first. */
export const scans = (entries) =>
  entries.filter((r) => r.kind === "measure" && r.scene && r.waistWidth != null).sort((a, b) => a.day.localeCompare(b.day));

/**
 * Where a row stands: each criterion's value, base, goal and score, and the mean score.
 * The base is the saved starting point, or for a criterion missing there, its first value since then;
 * with nothing saved yet, `fallback` (the latest scan) is the starting point.
 */
export function evaluate(row, physique, history, fallback = null) {
  const goals = goalsOf(physique);
  const level = physique?.level ?? DEFAULT_LEVEL;
  const since = physique?.since;
  const items = CRITERIA.map((c) => {
    let base = physique?.base?.[c.key];
    if (base == null && since) base = history.filter((r) => r.day >= since).map(c.read).find((v) => v != null);
    if (base == null && !since) base = c.read(fallback);
    const value = c.read(row);
    return { ...c, value, base: base ?? null, goal: goals[c.key], score: criterionScore(value, base, goals[c.key], level, c.up, (c.max - c.min) / 10) };
  });
  const scored = items.filter((i) => i.score != null);
  const score = scored.length ? Math.round((10 * scored.reduce((s, i) => s + i.score, 0)) / scored.length) / 10 : null;
  return { items, score, level };
}

/** What a criterion still lacks, said plainly in centimetres of the scan it was read from. */
export function gap(item, row) {
  if (item.value == null || item.score === 10) return null;
  const s = shoulders(row),
    w = row.waistWidth;
  const cm = (x) => Math.abs(Math.round(x * 10) / 10).toLocaleString("es-ES");
  if (item.key === "vtaper") return "Cintura −" + cm(w - s / item.goal) + " cm de ancho con estos hombros";
  if (item.key === "chest") return "Pecho +" + cm(w * item.goal - row.chestWidth) + " cm de ancho con esta cintura";
  if (item.key === "belly") return "Abdomen −" + cm(item.value - item.goal) + " cm respecto a la cintura";
  if (item.key === "arm") return "Bíceps +" + cm(s * item.goal - row.armWidth) + " cm de ancho";
  if (item.key === "definition") return "+" + cm(item.goal - item.value) + " puntos de relieve";
  return null;
}

// Section levels of the 25-slice stack (geometry.js: shoulder→hip fractions 0.39…1.04).
export const AT = { chest: 0, waist: (0.6 - 0.39) * (24 / 0.65), belly: (0.78 - 0.39) * (24 / 0.65), hip: 24 };

/**
 * The same body reshaped to the goals: shoulders and hips (the frame) stay, the waist narrows to the V-taper,
 * the chest widens to its ratio and the abdomen flattens. Each slice is scaled by the factor of the nearest
 * levels; depths follow, the chest's only part of the way.
 */
export function idealRow(row, physique) {
  if (!row?.sections?.length || !row.waistWidth) return null;
  const goals = goalsOf(physique);
  const s = shoulders(row);
  const waist = s ? Math.min(row.waistWidth, s / goals.vtaper) : row.waistWidth;
  const chest = row.chestWidth ? Math.max(row.chestWidth, waist * goals.chest) : null;
  const belly = row.bellyWidth != null ? Math.min(row.bellyWidth, waist + goals.belly) : null;
  const keys = [
    [AT.chest, chest && chest / row.chestWidth],
    [AT.waist, waist / row.waistWidth],
    [AT.belly, belly && belly / row.bellyWidth],
    [AT.hip, 1],
  ].filter(([, f]) => f);
  const factor = (i) => {
    const after = keys.findIndex(([at]) => at >= i);
    if (after <= 0) return keys[after < 0 ? keys.length - 1 : 0][1];
    const [a, fa] = keys[after - 1],
      [b, fb] = keys[after];
    return fa + ((fb - fa) * (i - a)) / (b - a);
  };
  const sections = row.sections.map((v, i) => (v ? v * factor(i) : v));
  const depths = row.depths?.map((v, i) => {
    if (!v) return v;
    const f = factor(i);
    return v * (f > 1 ? 1 + (f - 1) * 0.5 : f);
  });
  return { ...row, sections, depths };
}
