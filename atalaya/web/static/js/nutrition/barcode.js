// EAN-13, UPC-A and EAN-8 from camera pixels, for browsers without BarcodeDetector (Safari on iPhone).
// Food packaging uses these symbologies. Each line is read on its own and a code counts only when
// several lines agree and the check digit holds.

// Bar and space widths, in modules, of the L code for each digit. The R code has the same widths
// starting with a bar, and the G code is the L code reversed.
const WIDTHS = ["3211", "2221", "2122", "1411", "1132", "1231", "1114", "1312", "1213", "3112"].map((w) =>
  [...w].map(Number),
);
const PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];
const LIMIT = 0.38; // worst accepted mean error per module within a digit

/** Is the last digit the GS1 check digit of the rest? */
export function checksum(code) {
  if (!/^\d{8}$|^\d{12,14}$/.test(code)) return false;
  const digits = [...code].map(Number);
  const last = digits.pop();
  const total = digits.reverse().reduce((s, d, i) => s + d * (i % 2 ? 1 : 3), 0);
  return (10 - (total % 10)) % 10 === last;
}

function digit(runs, at, reversed) {
  const size = runs[at] + runs[at + 1] + runs[at + 2] + runs[at + 3];
  let best = null;
  for (let d = 0; d < 10; d++)
    for (const g of reversed ? [false, true] : [false]) {
      const w = WIDTHS[d];
      let error = 0;
      for (let k = 0; k < 4; k++) error += Math.abs((runs[at + k] * 7) / size - w[g ? 3 - k : k]);
      error /= 4;
      if (!best || error < best.error) best = { d, g, error };
    }
  return best.error <= LIMIT ? best : null;
}

const guard = (runs, at, n, module) => {
  for (let k = 0; k < n; k++) if (Math.abs(runs[at + k] / module - 1) > 0.7) return false;
  return true;
};

// `runs` alternate starting with a bar at index `at`. Returns the digits or null.
function decodeAt(runs, at, half) {
  const count = 3 + 4 * half + 5 + 4 * half + 3;
  if (at + count > runs.length) return null;
  let width = 0;
  for (let k = 0; k < count; k++) width += runs[at + k];
  const module = width / (half === 6 ? 95 : 67);
  if (module < 0.8) return null;
  // A quiet zone of a few modules before the start guard.
  if (at > 0 && runs[at - 1] < module * 3) return null;
  if (!guard(runs, at, 3, module)) return null;
  const middle = at + 3 + 4 * half;
  if (!guard(runs, middle, 5, module) || !guard(runs, middle + 5 + 4 * half, 3, module)) return null;
  let left = "",
    parity = "",
    right = "";
  for (let i = 0; i < half; i++) {
    // Left digits start with a space; runs[at + 3] is the first space after the start guard.
    const hit = digit(runs, at + 3 + 4 * i, half === 6);
    if (!hit) return null;
    left += hit.d;
    parity += hit.g ? "G" : "L";
  }
  for (let i = 0; i < half; i++) {
    const hit = digit(runs, middle + 5 + 4 * i, false);
    if (!hit) return null;
    right += hit.d;
  }
  if (half === 4) return checksum(left + right) ? left + right : null;
  const first = PARITY.indexOf(parity);
  if (first < 0) return null;
  const code = first + left + right;
  return checksum(code) ? code : null;
}

/** Run lengths of a binarized line, starting with the first bar (dark run). */
function runsOf(dark) {
  const runs = [];
  let i = 0;
  while (i < dark.length && !dark[i]) i++;
  const lead = i;
  let current = true,
    length = 0;
  for (; i < dark.length; i++) {
    if (dark[i] === current) length++;
    else {
      runs.push(length);
      current = dark[i];
      length = 1;
    }
  }
  runs.push(length);
  return { runs, lead };
}

/** Codes found on one line of luminance values (0 dark … 255 light). */
export function decodeLine(values) {
  const n = values.length;
  if (n < 60) return [];
  const smooth = new Float32Array(n);
  for (let i = 0; i < n; i++)
    smooth[i] = (values[Math.max(0, i - 1)] + 2 * values[i] + values[Math.min(n - 1, i + 1)]) / 4;
  // A local threshold copes with uneven light across the label.
  const window = Math.max(16, Math.round(n / 14));
  const dark = new Array(n);
  for (let i = 0; i < n; i++) {
    let lo = 255,
      hi = 0;
    for (let k = Math.max(0, i - window); k <= Math.min(n - 1, i + window); k++) {
      if (smooth[k] < lo) lo = smooth[k];
      if (smooth[k] > hi) hi = smooth[k];
    }
    dark[i] = hi - lo > 24 && smooth[i] < (lo + hi) / 2;
  }
  const found = new Set();
  for (const line of [dark, dark.slice().reverse()]) {
    const { runs, lead } = runsOf(line);
    // A first bar touching the edge has no quiet zone, so it is skipped unless lead space exists.
    const prefix = lead > 0 ? [lead, ...runs] : runs;
    const offset = lead > 0 ? 1 : 0;
    for (let at = offset; at < prefix.length; at += 2)
      for (const half of [6, 4]) {
        const code = decodeAt(prefix, at, half);
        if (code) found.add(code);
      }
  }
  return [...found];
}

const luminance = (data, i) => (data[i] * 77 + data[i + 1] * 150 + data[i + 2] * 29) >> 8;

/**
 * The code that most scan lines of an ImageData agree on, read across and down. Needs `votes`
 * agreeing lines, so a lucky checksum on noise is not taken for a product.
 */
export function decodeImage({ data, width, height }, votes = 2) {
  const tally = new Map();
  const count = (codes) => codes.forEach((c) => tally.set(c, (tally.get(c) || 0) + 1));
  const lines = 24;
  for (let l = 0; l < lines; l++) {
    const y = Math.round(height * (0.2 + (0.6 * l) / (lines - 1)));
    const row = new Uint8Array(width);
    for (let x = 0; x < width; x++) row[x] = luminance(data, (y * width + x) * 4);
    count(decodeLine(row));
  }
  for (let l = 0; l < lines / 2; l++) {
    const x = Math.round(width * (0.25 + (0.5 * l) / (lines / 2 - 1)));
    const col = new Uint8Array(height);
    for (let y = 0; y < height; y++) col[y] = luminance(data, (y * width + x) * 4);
    count(decodeLine(col));
  }
  let best = null;
  for (const [code, n] of tally) if (n >= votes && (!best || n > best[1])) best = [code, n];
  return best ? best[0] : null;
}

