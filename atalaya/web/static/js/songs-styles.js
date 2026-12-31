// Original rhythmic templates. Only timing, accents and playing techniques
// live here. The notes always come from the user's chord chart.
export const BASSES = [
  { value: "root", label: "Nota base", hint: "Mantiene el bajo escrito en cada acorde." },
  { value: "fifth", label: "Quintas", hint: "Alterna el bajo con la quinta del acorde." },
  { value: "octave", label: "Octavas", hint: "Alterna el bajo grave y su octava." },
  { value: "connect", label: "Enlace", hint: "Acerca la última nota al bajo del próximo acorde." },
];

function style(id, name, meter, bpm, kit, low, hand, bass, guitar, swing = 50) {
  return { id, name, meter, bpm, rows: kit.split(" "), low, hand, bass, guitar, swing };
}

export const STYLES = [
  style("pop", "Pop", "4/4", 106, "20000100 00100010 21112111", "20001100", "20110101", "root", "strum"),
  style("ballad", "Balada", "4/4", 74, "20001000 00002000 10110101", "20001000", "20111010", "connect", "pick"),
  style("waltz", "Vals", "3/4", 108, "200000 001010 201010", "200010", "001020", "fifth", "strum"),
  style("sway", "Balanceo", "6/8", 76, "200001 000200 211211", "200101", "211101", "connect", "pick"),
  style("rock", "Rock", "4/4", 122, "20012001 00200020 21212121", "20112001", "20212020", "octave", "strum"),
  style("bossa", "Bossa", "4/4", 88, "20012001 10010100 10121012", "20012001", "20010110", "fifth", "pick"),
  style("funk", "Funk", "4/4", 102, "21000101 00201020 11210121", "21000102", "01021001", "octave", "strum", 55),
  style("reggae", "Reggae", "4/4", 80, "00002000 00001000 01020102", "21002001", "01010101", "connect", "strum"),
  style("disco", "Disco", "4/4", 118, "20102010 00200020 12121212", "21112111", "01020102", "octave", "strum"),
  style("swing", "Swing", "4/4", 126, "10001000 00100020 10211021", "20102010", "00101001", "connect", "pick", 66),
  style("acoustic", "Acústico", "4/4", 94, "20000010 00001000 10101010", "20000010", "21110111", "fifth", "pick"),
  style("slow-waltz", "Vals lento", "3/4", 78, "200000 000010 101101", "200000", "201101", "root", "pick"),
  style("three", "Jazz en tres", "3/4", 124, "100010 001001 102110", "201010", "010010", "connect", "pick", 64),
  style("folk", "Folk", "6/8", 98, "200201 001100 210211", "201200", "201211", "fifth", "strum"),
  style("slow-six", "Balada en seis", "6/8", 62, "200100 000100 101101", "200100", "211110", "root", "pick"),
  style("blues", "Blues", "6/8", 84, "201100 000201 201201", "201201", "100201", "connect", "strum"),
];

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
  const group = style.meter === "6/8" ? 3 : 2;
  const size = kick.length;
  const hold = "1".padEnd(size, "0");
  const rows = [kick, snare, hat, style.low, style.hand, hold, hold];
  if (energy === 1) return rows;
  if (energy === 0) return rows.map((row, i) => {
    const light = [...row].map((hit, j) => {
      if (hit === "0") return "0";
      if (j % group && hit === "1" && i !== 4) return "0";
      if (i === 4 && j % group && j % group !== group - 1) return "0";
      return "1";
    }).join("");
    return /1/.test(light) ? light : row.replaceAll("2", "1");
  });
  const answer = (row, at, hit = "1") => row.slice(0, at) + hit + row.slice(at + 1);
  rows[0] = answer(kick, size - 1);
  rows[2] = [...hat].map((hit, i) => i % group === 0 ? "2" : hit === "0" ? "1" : hit).join("");
  rows[3] = [...style.low].map((hit, i) => hit === "0" && rows[0][i] !== "0" ? "1" : hit).join("");
  rows[4] = answer(style.hand, size - 1);
  rows[5] = answer(hold, Math.floor(size / 2));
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
  return { ...part, style: style.id, on, bass, fills, swing: style.meter === "6/8" ? 50 : swing,
    guitar: style.guitar, rows: styleRows(style, energy) };
}

// Only vary the final pulse. A manually silent voice stays silent.
export function drumRows(part, bar, meter) {
  const rows = part.rows.slice(0, 3);
  if (!part.fills || part.bars.length < 2) return rows;
  const last = bar === part.bars.length - 1;
  if (!last && (bar + 1) % 4) return rows;
  const group = meter === "6/8" ? 3 : 2;
  if (/[^0]/.test(rows[1])) rows[1] = rows[1].slice(0, -group) + (last ? group === 3 ? "112" : "12" : group === 3 ? "211" : "21");
  if (/[^0]/.test(rows[2])) rows[2] = rows[2].slice(0, -1) + (last ? "0" : "2");
  return rows;
}
