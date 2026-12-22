// The draw of a championship with nobody's name on it (views/esports-bracket.js): its stages in order, each as a
// tree when PandaScore says which match leads to which, or else as its rounds in rows. No drawing and no
// imports, so Node can test it (tests/js/esports-bracket.test.mjs).

const byName = (a, b) => (a.round || "").localeCompare(b.round || "", "en", { numeric: true }) || (a.start || 0) - (b.start || 0);

/** «Upper bracket quarterfinal 2» as «quarterfinal 2»: the half of the bracket it is in is said once, over it. */
export const inHalf = (round) => String(round || "").replace(/^(?:upper|lower) bracket\s+/i, "").replace(/^\p{L}/u, (letter) => letter.toUpperCase());

/** The round a match is of, without its number: «Quarterfinal 2» as «Quarterfinal»; «Round 2» stays. */
export function roundOf(round) {
  const said = String(round || "").trim().replace(/(\d)[\s,]+match\s+\d+$/i, "$1"); // «Round 1 match 2»
  const bare = said.replace(/\s+\d+$/, "");
  return /^(?:round|week|day|group|ronda|semana|d[ií]a|grupo)$/i.test(bare) ? said : bare;
}

/**
 * A stage as a tree: { nodes: [{ match, x, y, lower }], edges: [{ from, to }], columns, rows, split }. `x` is how
 * many matches lead to it, `y` the row (halves allowed); the lower bracket goes under the upper one, from
 * the row `split` (null without one).
 */
export function treeOf(matches) {
  const all = new Map(matches.map((match) => [match.id, match]));
  const from = (match, kind) => {
    const prev = (match.prev || []).filter(([id]) => all.has(id));
    const winners = new Set(prev.filter(([, how]) => how === "winner").map(([id]) => id));
    // A final played again comes from both sides of the first one: it is not the lower bracket's.
    const ids = kind === "winner" ? [...winners] : prev.filter(([id, how]) => how === "loser" && !winners.has(id)).map(([id]) => id);
    return ids.map((id) => all.get(id));
  };
  const memo = (make, blank) => {
    const known = new Map();
    const get = (match) => {
      if (!known.has(match.id)) {
        known.set(match.id, blank); // a ring in the data ends here instead of never
        known.set(match.id, make(match, get));
      }
      return known.get(match.id);
    };
    return get;
  };
  const depth = memo((match, get) => {
    const before = [...from(match, "winner"), ...from(match, "loser")];
    return before.length ? 1 + Math.max(...before.map(get)) : 0;
  }, 0);
  const lower = memo((match, get) => {
    const winners = from(match, "winner");
    return from(match, "loser").length > 0 || (winners.length > 0 && winners.every(get));
  }, false);

  const rows = new Map();
  let slot = 0;
  const place = (match) => {
    if (rows.has(match.id)) return rows.get(match.id);
    rows.set(match.id, 0);
    const kids = from(match, "winner").filter((one) => lower(one) === lower(match) && !rows.has(one.id)).sort(byName);
    const own = kids.map(place);
    const row = own.length ? (Math.min(...own) + Math.max(...own)) / 2 : slot++;
    rows.set(match.id, row);
    return row;
  };
  const half = (under) => matches.filter((match) => lower(match) === under).sort((a, b) => depth(b) - depth(a) || byName(a, b));
  half(false).forEach(place);
  const upperRows = slot;
  half(true).forEach(place);
  const split = slot > upperRows && upperRows ? upperRows : null;
  return {
    nodes: matches.map((match) => ({ match, x: depth(match), y: rows.get(match.id), lower: lower(match) })),
    edges: matches.flatMap((match) => from(match, "winner").map((one) => ({ from: one.id, to: match.id }))),
    columns: Math.max(...matches.map(depth), 0) + 1,
    rows: slot,
    split,
  };
}

/** A stage with no tree, in rows: [{ round, date, matches }], by its rounds when they all say one, else by days. */
export function roundsOf(matches) {
  const named = matches.every((match) => match.round);
  const rows = [];
  for (const match of matches) {
    const key = named ? roundOf(match.round) : match.date || "";
    const row = rows.find((one) => one.key === key);
    if (row) row.matches.push(match);
    else rows.push({ key, round: named ? key : null, matches: [match] });
  }
  return rows.map(({ round, matches: own }) => {
    const dates = [...new Set(own.map((match) => match.date).filter(Boolean))].sort();
    return { round, dates, matches: own };
  });
}

/** The championship's stages in the order played: [{ stage, tree } or { stage, rounds }]. */
export function drawOf(matches) {
  const stages = [];
  for (const match of matches) {
    const stage = stages.find((one) => one.stage === (match.stage || null));
    if (stage) stage.matches.push(match);
    else stages.push({ stage: match.stage || null, matches: [match] });
  }
  return stages.map(({ stage, matches: own }) => {
    const ids = new Set(own.map((match) => match.id));
    const joined = own.some((match) => (match.prev || []).some(([id]) => ids.has(id)));
    return joined ? { stage, count: own.length, tree: treeOf(own) } : { stage, count: own.length, rounds: roundsOf(own) };
  });
}

/**
 * How a match stands for the house by the broadcasts it is in: "seen" (watched past it), "half" (left in it) or
 * null. `state(session)` is episodes-model's stateOf.
 */
export function matchPlace(match, sessions, state) {
  let found = null;
  for (const spot of match.in || []) {
    const session = sessions.find((one) => one.id === spot.session);
    const place = session ? state(session) : {};
    if (place.done) return "seen";
    if (!place.started || !(place.at >= spot.at)) continue;
    const next = (session.chapters || []).find((chapter) => chapter.a && chapter.at > spot.at);
    if (next && place.at >= next.at) return "seen";
    found = "half";
  }
  return found;
}
