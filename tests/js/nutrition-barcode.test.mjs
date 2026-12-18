import test from "node:test";
import assert from "node:assert/strict";
import { checksum, decodeImage, decodeLine } from "../../atalaya/web/static/js/nutrition/barcode.js";

const L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"];
const R = L.map((p) => [...p].map((b) => (b === "0" ? "1" : "0")).join(""));
const G = R.map((p) => [...p].reverse().join(""));
const PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];

function modules(code) {
  const d = [...code].map(Number);
  if (code.length === 8)
    return "101" + d.slice(0, 4).map((x) => L[x]).join("") + "01010" + d.slice(4).map((x) => R[x]).join("") + "101";
  const parity = PARITY[d[0]];
  const left = d.slice(1, 7).map((x, i) => (parity[i] === "L" ? L[x] : G[x])).join("");
  return "101" + left + "01010" + d.slice(7).map((x) => R[x]).join("") + "101";
}

// One scan line: quiet zones, `scale` pixels a module, a blur and some noise, like a phone camera.
function line(code, { scale = 3, blur = 1, noise = 18, seed = 7, reverse = false } = {}) {
  let rnd = seed;
  const random = () => ((rnd = (rnd * 16807) % 2147483647) / 2147483647);
  const bits = "0".repeat(12) + modules(code) + "0".repeat(12);
  const raw = [];
  for (const b of bits) for (let k = 0; k < scale; k++) raw.push(b === "1" ? 40 : 215);
  const out = raw.map((_, i) => {
    let s = 0,
      n = 0;
    for (let k = -blur; k <= blur; k++) if (raw[i + k] != null) (s += raw[i + k]), n++;
    return Math.max(0, Math.min(255, s / n + (random() - 0.5) * noise));
  });
  return Uint8Array.from(reverse ? out.reverse() : out);
}

test("GS1 check digit", () => {
  assert.ok(checksum("8410076472960"));
  assert.ok(checksum("96385074"));
  assert.ok(checksum("036000291452"));
  assert.ok(!checksum("8410076472961"));
  assert.ok(!checksum("123"));
});

test("reads EAN-13, UPC-A and EAN-8 lines, also upside down", () => {
  for (const code of ["8410076472960", "5449000000996", "0036000291452", "3017620422003"]) {
    assert.deepEqual(decodeLine(line(code)), [code], code);
    assert.deepEqual(decodeLine(line(code, { reverse: true, seed: 3 })), [code], code + " reversed");
    assert.deepEqual(decodeLine(line(code, { scale: 2, blur: 0, noise: 8 })), [code], code + " small");
  }
  assert.deepEqual(decodeLine(line("96385074")), ["96385074"]);
});

test("noise and plain text give nothing", () => {
  let rnd = 11;
  const random = () => ((rnd = (rnd * 16807) % 2147483647) / 2147483647);
  for (let t = 0; t < 40; t++) {
    const values = Uint8Array.from({ length: 640 }, () => (random() < 0.5 ? 30 : 220));
    assert.deepEqual(decodeLine(values), []);
  }
  assert.deepEqual(decodeLine(new Uint8Array(400).fill(200)), []);
});

test("a whole frame needs agreeing lines", () => {
  const row = line("8410076472960", { scale: 4 });
  const width = row.length + 40,
    height = 120;
  const data = new Uint8ClampedArray(width * height * 4).fill(230);
  for (let y = 30; y < 90; y++)
    for (let x = 0; x < row.length; x++) {
      const i = (y * width + x + 20) * 4;
      data[i] = data[i + 1] = data[i + 2] = row[x];
    }
  assert.equal(decodeImage({ data, width, height }), "8410076472960");
  assert.equal(decodeImage({ data: new Uint8ClampedArray(width * height * 4).fill(230), width, height }), null);
});
