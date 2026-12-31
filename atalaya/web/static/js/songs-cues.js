// The stand follows the actual arrangement, even after moving a part or making
// a variation. Song text and row numbers never belong in the arrangement itself.
import { MAX_BARS, barCount } from "./songs-arrangement.js";

const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
const named = (part, cue) => cue.kind === part.kind && cue.name === part.name;

function positions(part, cue, offset) {
  const count = part.bars.reduce((sum, bar) => sum + Math.max(1, bar.length), 0);
  const out = [];
  let i = 0;
  for (const [bar, notes] of part.bars.entries()) {
    for (let chord = 0; chord < Math.max(1, notes.length); chord++, i++) {
      const at = offset == null ? Math.floor(i * cue.points.length / count) : i + offset;
      const { row, index } = cue.points[at];
      // On a custom accompaniment, follow the row but never light a different chord.
      out.push({ bar, chord, row, name: notes[chord], index: notes[chord] && notes[chord] === cue.bars[at][0] ? index : null });
    }
  }
  return out;
}

export function linkSheet(plan, sheet) {
  const used = new Set();
  const matches = plan.parts.map((part) => {
    const options = sheet.parts.filter((cue) => !used.has(cue) && named(part, cue));
    const cue = options.find((one) => same(one.bars, part.bars)) ?? options[0];
    if (cue) used.add(cue);
    return cue;
  });
  return plan.parts.map((part, i) => {
    const candidates = sheet.parts.filter((cue) => cue.kind === part.kind);
    const copy = candidates.find((cue) => part.name.startsWith(`${cue.name.slice(0, 40)} · `));
    const equivalent = candidates.filter((cue) => same(cue.bars, part.bars));
    const cue = matches[i] ?? copy ?? (equivalent.length === 1 ? equivalent[0] : null);
    if (!cue) return null;
    const exact = same(part.bars, cue.bars);
    const previous = plan.parts[i - 1], next = plan.parts[i + 1];
    let offset = null;
    if (copy === cue && matches[i - 1] === cue && same([...previous.bars, ...part.bars], cue.bars)) offset = previous.bars.length;
    if (next?.name === `${part.name.slice(0, 40)} · 2` && same([...part.bars, ...next.bars], cue.bars)) offset = 0;
    return { cue, exact, split: offset != null, points: positions(part, cue, offset) };
  });
}

// For repeated takes prefer the part the player is already working on.
export function findBar(links, current, section, row = 0, index = null) {
  let best = Infinity, at = null;
  for (const [i, link] of links.entries()) {
    if (link?.cue.section !== section) continue;
    for (const point of link.points) {
      const distance = Math.abs(row - point.row) * 4 + (index != null && point.index !== index ? 2 : 0) + (i === current ? 0 : 1);
      if (distance < best) {
        best = distance;
        at = { section: i, bar: point.bar };
      }
    }
  }
  return at;
}

// Only propagate changes made here to a 1:1, unmodified import. Never rewrite a
// loaded arrangement on open, or guess after a structural edit to either side.
export function followEdits(plan, before, after) {
  if (!before || before.overflow || after.overflow || before.parts.length !== after.parts.length ||
    plan.parts.length !== before.parts.length || before.parts.some((cue, i) =>
      !named(plan.parts[i], cue) || !named(after.parts[i], cue) || cue.section !== after.parts[i].section)) return plan;
  let touched = false;
  const parts = plan.parts.map((part, i) => {
    const old = before.parts[i].bars, bars = after.parts[i].bars;
    if (same(old, bars) || !same(part.bars, old)) return part;
    touched = true;
    return { ...part, bars };
  });
  return touched && barCount({ parts }) <= MAX_BARS ? { ...plan, parts } : plan;
}
