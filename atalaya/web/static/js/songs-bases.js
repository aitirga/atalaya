// Personal patterns stay in this browser. Keep an allowlist both when
// saving a part and when reopening an entry from potentially stale storage.
import { cleanName, validPlan } from "./songs-arrangement.js";

export const MAX_BASES = 24;
export const baseName = (text) => cleanName(text).slice(0, 32).trimEnd();

export function makeBase(name, plan, part) {
  const { meter, bpm } = plan;
  const { rows, on, levels, guitar, style, bass = "root", swing = 50, fills = false, vary = false } = part;
  return { name: baseName(name), meter, bpm, pattern: {
    rows: rows.slice(), on: on.slice(), levels: levels.slice(), guitar, ...(style && { style }), bass, swing, fills, vary,
  } };
}

export function readBases(raw) {
  const bases = [];
  if (!raw || raw.length > 65536) return bases;
  try {
    const stored = JSON.parse(raw);
    if (!Array.isArray(stored)) return bases;
    for (const base of stored.slice(0, MAX_BASES)) {
      if (!base?.pattern || typeof base.name !== "string" || !base.name || base.name !== baseName(base.name)) continue;
      const part = { ...base.pattern, id: "base", name: base.name, kind: "verse", bars: [[]] };
      if (!validPlan({ meter: base.meter, bpm: base.bpm, parts: [part] })) continue;
      if (bases.some((one) => one.name.toLowerCase() === base.name.toLowerCase())) continue;
      bases.push(makeBase(base.name, base, part));
    }
  } catch { /* A damaged local library must never prevent opening the style browser. */ }
  return bases;
}
