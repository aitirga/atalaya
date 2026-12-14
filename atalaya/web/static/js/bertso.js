// A bertso session as one timeline: bertsoa.eus keeps a session as one clip per exercise, played back to
// back (the server's bertso.py), and its phases (the greeting, each exercise, the scoring) are the chapters
// to jump along. Only reckoning here, no page, so Node can test it (tests/js/bertso.test.mjs); the player
// (views/player.js), the TV's page (bertso-tv.js) and the explorer (views/esports-bertso.js) use it.

/** How long the clips last, all together (seconds). */
export const totalOf = (clips) => clips.reduce((sum, clip) => sum + clip.seconds, 0);

/**
 * Where a moment of the session is: { index, offset } of the clip and the moment inside it. Before the
 * start is the start; past the end is the end of the last clip.
 */
export function locate(clips, at) {
  if (!clips.length) return { index: 0, offset: 0 };
  const moment = Math.max(0, Number(at) || 0);
  for (let index = 0; index < clips.length; index++) {
    const clip = clips[index];
    if (moment < clip.start + clip.seconds) return { index, offset: Math.max(0, moment - clip.start) };
  }
  const last = clips.length - 1;
  return { index: last, offset: clips[last].seconds };
}

/** The session's moment of `offset` seconds into clip `index`. */
export const sessionAt = (clips, index, offset) => (clips[index]?.start || 0) + Math.max(0, offset || 0);

/** The phase on at `at`: the last one begun, or -1 before the first. */
export function phaseAt(phases, at) {
  let found = -1;
  phases.forEach((phase, index) => {
    if (phase.start <= at) found = index;
  });
  return found;
}

/** The phases to show: without spoilers (`hidden`), not the ones that tell a result (the scoring, a winner). */
export const phasesShown = (phases, hidden) => (hidden ? phases.filter((phase) => phase.safe !== false) : phases);

/**
 * The phases grouped by exercise, for the timeline: the clips of one exercise (its three pairs, its six
 * singers alone) side by side, whatever each one's own label says («Agurra · Nerea Elustondo»): one
 * exercise is one kind in one meter. Its name is its first phase's label up to « · ».
 * [{ key, label, kind, meter, start, end, phases }].
 */
export function exercises(phases) {
  const groups = [];
  for (const phase of phases) {
    const meter = phase.meter || null;
    const kind = `${phase.kind}|${(meter || "").toLowerCase()}`;
    const last = groups.at(-1);
    if (last && last.same === kind) {
      last.phases.push(phase);
      last.end = phase.end ?? last.end;
      continue;
    }
    const label = (phase.label || phase.kind).split(" · ")[0];
    const shown = meter && meter.toLowerCase() !== label.toLowerCase() ? meter : null; // not «Zortziko handia» twice
    groups.push({ key: `${phase.start}`, same: kind, label, kind: phase.kind, meter: shown, start: phase.start, end: phase.end, phases: [phase] });
  }
  return groups;
}

/** A phase's verses as marks to jump to: [{ at, n, singer }], numbered from 1. */
export const verseMarks = (phase) => (phase.verses || []).map((verse, index) => ({ at: verse.start, n: index + 1, singer: verse.singer || null }));

/** Where each phase sits on a bar of the whole session: [{ left, width }] as fractions of `total`. */
export function spans(phases, total) {
  if (!total) return phases.map(() => ({ left: 0, width: 0 }));
  return phases.map((phase, index) => {
    const end = phase.end ?? phases[index + 1]?.start ?? total;
    const left = Math.min(1, Math.max(0, phase.start / total));
    return { left, width: Math.max(0, Math.min(1, end / total) - left) };
  });
}

/** «Arzallus, Pagonabarraga»: the singers by their surname, as a short line. */
export function singersLine(singers = [], max = 3) {
  const names = singers.map((name) => name.split(/\s+/).slice(1).join(" ") || name);
  return names.length > max ? `${names.slice(0, max).join(", ")}…` : names.join(", ");
}
