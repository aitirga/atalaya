// Original rhythmic templates. Only timing, accents and playing techniques
// live here. The notes always come from the user's chord chart.
export const BASSES = [
  { value: "root", label: "Nota base", hint: "Mantiene el bajo escrito en cada acorde." },
  { value: "fifth", label: "Quintas", hint: "Alterna el bajo con la quinta del acorde." },
  { value: "octave", label: "Octavas", hint: "Alterna el bajo grave y su octava." },
  { value: "connect", label: "Enlace", hint: "Acerca la última nota al bajo del próximo acorde." },
];

// One cell per eighth note. `pulses` is what is counted (and what the BPM measure): two dotted
// quarters in 6/8, and every eighth in 5/8.
export const METERS = {
  "2/4": { cells: 4, group: 2, pulses: 2 },
  "3/4": { cells: 6, group: 2, pulses: 3 },
  "4/4": { cells: 8, group: 2, pulses: 4 },
  "6/8": { cells: 6, group: 3, pulses: 2 },
  "5/8": { cells: 5, group: 1, pulses: 5 },
};
/** Where the weight falls. A zortziko goes 1 + 2 + 2. */
export const strongCells = (meter) => meter === "5/8" ? [0, 1, 3]
  : Array.from({ length: METERS[meter].cells / METERS[meter].group }, (_, i) => i * METERS[meter].group);
/** The later half of each pair. At 75 a zortziko has its dotted eighths. */
export const maxSwing = (meter) => ({ "6/8": 50, "5/8": 75 })[meter] ?? 67;
/** The cell where each chord of a bar enters: equal shares, but on the weight of a 5/8. */
export const chordCells = (meter, count) => meter === "5/8" && { 2: [0, 3], 3: [0, 1, 3] }[count] ||
  Array.from({ length: count }, (_, i) => i * METERS[meter].cells / count);
const middle = (meter) => meter === "5/8" ? 3 : METERS[meter].cells / 2;

export const FAMILIES = [
  { value: "basque", label: "Vascos" }, { value: "xmas", label: "Navidad" }, { value: "popular", label: "Populares" },
];

// `rows` are the low drum, the high one and what rings over them. `kit` is a drum kit, a frame drum
// with its jingles or sleigh bells, and `voice` who has the chords: a guitar or a trikitixa.
function style(family, id, name, meter, bpm, kit, voice, drums, low, hand, bass, guitar, swing = 50) {
  return { family, id, name, meter, bpm, kit, voice, rows: drums.split(" "), low, hand, bass, guitar, swing };
}

// The first one is what a song starts with. The first of each meter, when only the meter is chosen.
export const STYLES = [
  style("popular", "pop", "Pop suave", "4/4", 100, "drums", "guitar", "20000100 00100010 21112111", "20001100", "20110101", "root", "strum"),
  style("popular", "ballad", "Balada", "4/4", 74, "drums", "guitar", "20001000 00002000 10110101", "20001000", "20111010", "connect", "pick"),
  style("popular", "acoustic", "Canción de autor", "4/4", 92, "drums", "guitar", "20000010 00001000 10101010", "20000010", "21110111", "fifth", "pick"),
  style("popular", "march", "Marcha", "4/4", 108, "drums", "guitar", "20002000 00200021 10101010", "20002000", "00200020", "fifth", "strum"),
  style("popular", "habanera", "Habanera", "4/4", 116, "pandero", "guitar", "20001000 00020010 10101010", "20012010", "00100210", "root", "strum"),
  style("popular", "waltz", "Vals", "3/4", 108, "drums", "guitar", "200000 001010 201010", "200010", "001020", "fifth", "strum"),
  style("popular", "slow-waltz", "Vals lento", "3/4", 78, "drums", "guitar", "200000 000010 101101", "200000", "201101", "root", "pick"),
  style("popular", "polka", "Polka", "2/4", 116, "drums", "reed", "2010 0101 1111", "2010", "0101", "fifth", "strum"),
  style("basque", "zortziko", "Zortziko", "5/8", 152, "pandero", "reed", "20010 01101 21121", "20010", "01101", "fifth", "strum", 75),
  style("basque", "slow-zortziko", "Zortziko lento", "5/8", 108, "pandero", "reed", "20000 01010 10011", "20010", "01010", "root", "strum", 75),
  style("basque", "arin-arin", "Arin-arin", "2/4", 138, "pandero", "reed", "2010 0111 2121", "2010", "0101", "fifth", "strum"),
  style("basque", "porrusalda", "Porrusalda", "2/4", 146, "pandero", "reed", "2001 0201 1212", "2020", "0101", "octave", "strum"),
  style("basque", "trikitixa", "Trikitixa", "2/4", 124, "pandero", "reed", "2020 0102 1121", "2010", "0112", "connect", "strum"),
  style("basque", "biribilketa", "Biribilketa", "2/4", 112, "pandero", "reed", "2010 1011 0101", "2010", "0111", "fifth", "strum"),
  style("basque", "fandango", "Fandango", "3/4", 168, "pandero", "reed", "200000 001011 211111", "200000", "001010", "root", "strum"),
  style("basque", "jota", "Jota", "3/4", 152, "pandero", "reed", "200100 001002 212112", "200010", "001011", "fifth", "strum"),
  style("basque", "kalejira", "Kalejira", "6/8", 110, "pandero", "reed", "200100 001001 201201", "200100", "001001", "fifth", "strum"),
  style("basque", "ezpatadantza", "Ezpatadantza", "6/8", 96, "pandero", "reed", "200200 001012 100110", "200200", "001011", "octave", "strum"),
  style("xmas", "carol", "Villancico", "2/4", 104, "pandero", "guitar", "2010 0010 2112", "2010", "0111", "fifth", "strum"),
  style("xmas", "olentzero", "Olentzero", "2/4", 92, "pandero", "reed", "2020 0001 1011", "2020", "0101", "root", "strum"),
  style("xmas", "sleigh", "Cascabeles", "4/4", 112, "bells", "guitar", "20001000 00100010 21212121", "20001000", "00100010", "fifth", "strum"),
  style("xmas", "choral", "Coral", "4/4", 72, "bells", "guitar", "20000000 00001000 10001000", "20001000", "20101010", "connect", "pick"),
  style("xmas", "lullaby", "Nana", "6/8", 50, "bells", "guitar", "200000 000100 100101", "200100", "211111", "root", "pick"),
  style("xmas", "shepherds", "Pastores", "6/8", 72, "pandero", "reed", "200001 000100 101201", "200100", "201101", "root", "strum"),
];

const named = new Map(STYLES.map((one) => [one.id, one]));
/** An edited pattern keeps its sound, and one of a style that is gone has the usual kit and guitar. */
export const kitOf = (part) => named.get(part.style)?.kit ?? "drums";
export const voiceOf = (part) => named.get(part.style)?.voice ?? "guitar";

export const stylesFor = (meter) => STYLES.filter((one) => one.meter === meter);
export const styleOf = (part, meter) => STYLES.find((one) => one.id === part.style && one.meter === meter);

export function intensityOf(part, style) {
  if (part.style !== style.id) return 1;
  return [1, 0, 2].find((energy) => styleRows(style, energy).every((row, i) => row === part.rows[i])) ?? 1;
}

// Keep the accents that define a groove. A light take leaves space between
// pulses, a denser one answers the kick with a pickup and a bass attack.
export function styleRows(style, energy = 1) {
  const [kick, snare, hat] = style.rows;
  const { group, cells: size } = METERS[style.meter];
  const strong = strongCells(style.meter);
  const hold = "1".padEnd(size, "0");
  const rows = [kick, snare, hat, style.low, style.hand, hold, hold];
  if (energy === 1) return rows;
  if (energy === 0) return rows.map((row, i) => {
    const light = [...row].map((hit, j) => {
      if (hit === "0") return "0";
      if (!strong.includes(j) && hit === "1" && i !== 4) return "0";
      if (i === 4 && group === 3 && j % group === 1) return "0";
      return "1";
    }).join("");
    return /1/.test(light) ? light : row.replaceAll("2", "1");
  });
  const answer = (row, at) => row[at] === "0" ? `${row.slice(0, at)}1${row.slice(at + 1)}` : row;
  rows[0] = answer(kick, size - 1);
  rows[2] = [...hat].map((hit, i) => strong.includes(i) ? "2" : hit === "0" ? "1" : hit).join("");
  rows[3] = [...style.low].map((hit, i) => hit === "0" && rows[0][i] !== "0" ? "1" : hit).join("");
  rows[4] = answer(style.hand, size - 1);
  rows[5] = answer(hold, middle(style.meter));
  return rows;
}

// A style changes the backing, never the length, key, chord names, gain or
// identifiers of the parts. Applying it to the whole song is one undo step.
export function arrangePart(part, style, settings = {}) {
  let { energy = 1, bass = style.bass, swing = style.swing, fills = true, group = "duo", adapt = false } = settings;
  if (adapt) {
    if (part.kind === "chorus") energy = Math.min(2, energy + 1);
    if (["intro", "bridge", "end"].includes(part.kind)) energy = Math.max(0, energy - 1);
  }
  const band = group === "band", soft = ["intro", "bridge", "end"].includes(part.kind);
  const on = group === "keep" ? part.on : [true, group !== "drums", band, band && !soft, band && soft];
  return { ...part, style: style.id, on, bass, fills, ...(settings.vary != null && { vary: settings.vary }),
    swing: Math.min(swing, maxSwing(style.meter)),
    guitar: style.guitar, rows: styleRows(style, energy) };
}

// Keep the target's form, harmony and gain unless the musician explicitly
// asks for the original levels. A named base never carries a song identity.
export function applyBase(part, base, settings = {}) {
  const { pattern } = base;
  const { keepTracks, useLevels, swing = pattern.swing, bass = pattern.bass, fills = pattern.fills, vary = pattern.vary } = settings;
  const { style, ...target } = part;
  return { ...target, ...pattern, swing, bass, fills, vary, on: keepTracks ? part.on : pattern.on,
    levels: useLevels ? pattern.levels : part.levels };
}

export const samePattern = (one, other) => one.guitar === other.guitar &&
  (one.bass ?? "root") === (other.bass ?? "root") && (one.swing ?? 50) === (other.swing ?? 50) &&
  !!one.fills === !!other.fills && !!one.vary === !!other.vary &&
  kitOf(one) === kitOf(other) && voiceOf(one) === voiceOf(other) &&
  (one.rows === other.rows || one.rows.every((row, i) => row === other.rows[i]));

// The grid is the first bar of the phrase. On bars two and four the bass
// and kick answer together and the guitar takes the other offbeat. Preserve
// strong accents, rests before the first hit and fully silent voices.
export function phraseRows(part, bar, meter) {
  if ((!part.vary && !part.fills) || part.bars.length < 2) return part.rows;
  const rows = part.rows.slice();
  const group = meter === "6/8" ? 3 : 2; // the last beat, also the last two of a 5/8
  const last = bar === part.bars.length - 1;
  const fourth = (bar + 1) % 4 === 0;
  if (part.vary && bar % 2) {
    const tail = rows[0].length - 1;
    const pickup = fourth ? tail - group : tail;
    const answer = fourth ? tail : tail - group;
    const accent = (track, at) => {
      const row = rows[track], first = row.search(/[12]/);
      if (first < 0 || first >= at || row[at] === "2") return;
      const hit = row[at] === "1" ? "2" : "1";
      rows[track] = row.slice(0, at) + hit + row.slice(at + 1);
    };
    accent(0, pickup);
    accent(3, pickup);
    accent(4, answer);
    accent(2, answer);
  }
  if (!part.fills || !last && !fourth) return rows;
  if (/[^0]/.test(rows[1])) rows[1] = rows[1].slice(0, -group) + (last ? group === 3 ? "112" : "12" : group === 3 ? "211" : "21");
  if (/[^0]/.test(rows[2])) rows[2] = rows[2].slice(0, -1) + (last ? "0" : "2");
  return rows;
}

export const drumRows = (part, bar, meter) => phraseRows(part, bar, meter).slice(0, 3);
