// A championship day by day, as its page draws it (views/esports-explorer.js): the days in their stages, which
// broadcast of each is offered first, where everybody was left, the moment of every match inside a broadcast,
// and what each device remembers of where it was. No drawing and no imports, so Node can test it
// (tests/js/esports-timeline.test.mjs).

// What the sites and PandaScore call each part of a championship, said in Spanish. The longer ones first.
const IN_SPANISH = [
  [/\bswiss(?: stage| round)?\b/i, "Fase suiza"],
  [/\bgroups? stage\b/i, "Fase de grupos"],
  [/\bplay[- ]?ins?(?: stage)?\b/i, "Play-in"],
  [/\bregular season\b/i, "Fase regular"],
  [/\bknockouts?(?: stage)?\b/i, "Eliminatorias"],
  [/\bplay-?offs?\b/i, "Eliminatorias"],
  [/\bround of 16\b/i, "Octavos"],
  [/\bround of (\d+)\b/i, "Ronda de $1"],
  [/\bqualification match\b/i, "Partido de clasificación"],
  [/\bqualif(?:ying|ication)(?: series| stage)?\b/i, "Clasificatoria"],
  [/\belimination match\b/i, "Partido de eliminación"],
  [/\bdeci(?:der|ding)(?: match)?\b/i, "Partido decisivo"],
  [/\bwinner(?:s|'s|s')? match\b/i, "Partido de ganadores"],
  [/\bopening match\b/i, "Primer partido"],
  [/\belimination\b/i, "eliminatoria"],
  [/\bquarter-?finals?\b/i, "Cuartos"],
  [/\bsemi-?final (\d+)\b/i, "Semifinal $1"],
  [/\bsemi-?finals?\b(?! \d)/i, "Semifinales"],
  [/\bgrand finals?\b/i, "Gran final"],
  [/\bfinals?\b/i, "Final"],
  [/\bupper bracket\b\s*/i, "Cuadro superior · "],
  [/\blower bracket\b\s*/i, "Cuadro inferior · "],
  [/\bthird place(?: match)?\b/i, "Tercer puesto"],
  [/\btie-?break(?:er)?s?\b/i, "Desempates"],
  [/\bqualifiers?\b/i, "Clasificatoria"],
  [/\bmain event\b/i, "Fase final"],
  [/\bopening\b/i, "Apertura"],
  [/\bgroup ([a-z0-9]{1,2})\b/i, "Grupo $1"],
  [/\bweek (\d+)\b/i, "Semana $1"],
  [/\bround (\d+)\b/i, "Ronda $1"],
  [/\bday (\d+)\b/i, "Día $1"],
  [/\bboard (\d+)\b/i, "Tablero $1"],
  [/\s+match (\d+)\b/i, ", partido $1"],
  [/\bwomen\b/i, "Femenino"],
  [/\brapid\b/i, "Rápidas"],
];

/** A stage as this page says it: «Group Stage 2 - Group A» as «Fase de grupos 2 · Grupo A» in Spanish. */
export function stageName(raw, lang = "es") {
  const parts = String(raw || "").split(/\s+[-–|]\s+/).map((part) => part.trim()).filter(Boolean);
  if (!lang.startsWith("es")) return parts.join(" · ");
  return parts
    .map((part) => {
      let said = part;
      for (const [pattern, spanish] of IN_SPANISH) {
        // What is Spanish already stays as it was written: «Fase final».
        said = said.replace(pattern, (found, one) => (found.toLowerCase() === spanish.toLowerCase() ? found : spanish.replace("$1", one)));
      }
      return said.replace(/ · $/, "");
    })
    .join(" · ");
}

/** A stage without which of its groups it is, for groups that take turns: «Play-In Group B» as «Play-In». */
export function wholeStage(stage) {
  const whole = String(stage || "").replace(/(?:^|\s*[-–·:]\s*|\s+)groups? [a-z0-9]{1,2}$/i, "").trim();
  return whole || (stage ? "Group Stage" : null);
}

/** The championship's days in stretches of the same stage: [{ stage, days }], in order. */
export function stretches(days) {
  const found = [];
  for (const day of days) {
    const stage = wholeStage(day.stages[0]);
    const last = found.at(-1);
    if (last && (last.stage === stage || !stage)) last.days.push(day);
    else found.push({ stage, days: [day] });
  }
  return found;
}

/** The ones in `lang` first; the rest after, so nothing disappears for a language switch. */
export function byLanguage(items, lang) {
  if (!lang || lang === "all") return items;
  return [...items.filter((item) => item.language === lang), ...items.filter((item) => item.language !== lang)];
}

/** The broadcasts of a day in the order offered: the one picked by hand for it, then this language's. */
export function versionsOf(day, sessions, lang) {
  const own = (day?.sessions || []).map((id) => sessions.find((session) => session.id === id)).filter(Boolean);
  return byLanguage(own, lang);
}

/** The broadcast a day opens with: the one chosen, else the one half watched, else the first in the language. */
export function sessionOf(versions, { picked = null, state = () => ({}) } = {}) {
  return versions.find((one) => one.id === picked)
    || versions.find((one) => state(one).started)
    || versions[0]
    || null;
}

/** How a day stands for the house: "seen", "half" or null. `state(session)` is episodes-model's stateOf. */
export function dayPlace(day, sessions, state) {
  const own = versionsOf(day, sessions).map(state);
  if (own.some((one) => one.done)) return "seen";
  return own.some((one) => one.started) ? "half" : null;
}

/**
 * The day the timeline opens at: the one this device was at; else the last one half watched; else the one
 * after the last seen; else today's while it is on; else the first that can be watched.
 */
export function openingDay(days, sessions, { kept = null, state = () => ({}), status = "over" } = {}) {
  if (!days.length) return null;
  if (days.some((day) => day.date === kept)) return kept;
  const playable = days.filter((day) => day.sessions.length);
  const places = playable.map((day) => dayPlace(day, sessions, state));
  const half = places.lastIndexOf("half");
  if (half >= 0) return playable[half].date;
  const seen = places.lastIndexOf("seen");
  if (seen >= 0) return (playable[seen + 1] || playable[seen]).date;
  if (status === "live") {
    const today = days.find((day) => day.state === "today" && (day.matches.length || day.sessions.length));
    const last = playable.at(-1) || days.filter((day) => day.state !== "soon").at(-1);
    return (today || last || days[0]).date;
  }
  return (playable[0] || days[0]).date;
}

/**
 * The moments of a match's games, for the buttons that jump to them; [] with fewer than two. While results are hidden
 * there are as many as the best of says, five of a best of five, played or not: any other number would say how it
 * went. One with no moment is null, and nothing tells it apart until somebody taps it.
 */
export function gamesShown(games, format, hidden) {
  const known = games || [];
  if (known.length < 2) return [];
  if (!hidden) return known;
  const best = Number(/^Bo(\d+)$/i.exec(format || "")?.[1]) || 0; // not known: nothing can be said
  return best > 1 ? Array.from({ length: best }, (_, n) => known[n] ?? null) : [];
}

/**
 * What a day has, in order: its matches, each with its moment in the broadcast (`at`, null when it has none)
 * and its games, and the marks of the broadcast that are of no match («Round 3»). While results are hidden
 * only the marks that give nothing away, and as many games as could be played.
 */
export function trackOf(day, session, matches, hidden) {
  const chapters = (session?.chapters || []).filter((chapter) => !hidden || chapter.safe);
  const rows = (day?.matches || [])
    .map((id) => matches.find((match) => match.id === id))
    .filter(Boolean)
    .map((match, n) => {
      const chapter = chapters.find((one) => one.match === match.id) || null;
      return { kind: "match", id: match.id, n: n + 1, match, at: chapter ? chapter.at : null, exact: chapter?.exact !== false, games: gamesShown(chapter?.games, match.format, hidden) };
    });
  const known = new Set(rows.map((row) => row.id));
  const told = new Set();
  for (const chapter of chapters) {
    if (chapter.match && (known.has(chapter.match) || told.has(chapter.match))) continue;
    if (chapter.match) told.add(chapter.match);
    if (rows.some((row) => row.kind === "match") && !chapter.a) continue; // «Intro», with the matches known
    rows.push({ kind: "mark", id: `at${chapter.at}`, chapter, at: chapter.at, exact: chapter.exact !== false, games: [] });
  }
  // In the order played; those with no moment stay after the one before them.
  const place = (row, index) => row.at ?? (rows.slice(0, index).reverse().find((one) => one.at !== null)?.at ?? -1) + 0.5;
  return rows.map((row, index) => [place(row, index), index, row]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, , row]) => row);
}

/** What is on at a moment of a broadcast, of rows or chapters with their `at`: { index, now, prev, next }.
 * `prev` is the start of the one on, or the one before when it has only just begun. */
export function placeIn(rows, at) {
  const timed = rows.filter((row) => row.at !== null && row.at !== undefined);
  if (typeof at !== "number") return { index: -1, now: null, prev: null, next: timed[0] || null };
  let index = -1;
  timed.forEach((row, n) => { if (row.at <= at + 3) index = n; });
  const now = timed[index] || null;
  return { index, now, prev: now && at - now.at < 20 ? timed[index - 1] || null : now, next: timed[index + 1] || null };
}

/** An edition said among its sisters: its year when only that changes, else its name without the championship's. */
export function editionLabel(edition, name) {
  const bare = (text) => text.replace(/\b(?:19|20)\d\d\b/g, " ").replace(/\s+/g, " ").trim();
  const year = /\b(?:19|20)\d\d\b/.exec(edition.name)?.[0] || edition.start.slice(0, 4);
  if (bare(edition.name).toLowerCase() === bare(name).toLowerCase()) return year;
  const mine = new Set(bare(name).toLowerCase().split(" "));
  const rest = bare(edition.name).split(" ").filter((word) => !mine.has(word.toLowerCase())).join(" ");
  return rest ? `${rest} ${year}` : year;
}

// ---- what a device remembers: which championship was open, at which day and with which broadcast --------

const LAST = "esports.tn.last";
const PLACES = "esports.tn.places";
const KEPT = 24;
const REOPEN_MS = 30 * 60_000; // left open and come back to within this: it opens where it was
const FIELDS = ["id", "game", "name", "tier", "status", "start", "end", "place"];

const read = (get, key) => {
  try {
    const found = JSON.parse(get(key) || "null");
    return found && typeof found === "object" ? found : null;
  } catch {
    return null;
  }
};

/** Where this device was in a championship: { day, session, tab } or {}. `get`/`set` are readPref/writePref. */
export const placeKept = (get, id) => read(get, PLACES)?.[id] || {};

export function keepPlace(get, set, id, place, now = Date.now()) {
  const all = { ...(read(get, PLACES) || {}), [id]: { ...placeKept(get, id), ...place, when: now } };
  const kept = Object.entries(all).sort(([, a], [, b]) => (b.when || 0) - (a.when || 0)).slice(0, KEPT);
  set(PLACES, JSON.stringify(Object.fromEntries(kept)));
}

/** The championship open when the page was left, to open it again; null once closed by hand or long after. */
export function leftOpen(get, now = Date.now()) {
  const last = read(get, LAST);
  return last?.item?.id && now - last.when < REOPEN_MS ? last.item : null;
}

export function keepOpen(set, item, now = Date.now()) {
  if (!item) return set(LAST, null);
  return set(LAST, JSON.stringify({ item: Object.fromEntries(FIELDS.map((field) => [field, item[field] ?? null])), when: now }));
}
