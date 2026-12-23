import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

// Two functions of the page, taken out of their modules (which need a browser) with what they use.
const source = (file) => readFileSync(new URL(`../../atalaya/web/static/js/views/${file}.js`, import.meta.url), "utf8");
const cut = (text, name) => {
  const start = text.indexOf(`export function ${name}(`);
  return text.slice(start, text.indexOf("\n}\n", start) + 3);
};
const helpers = `
const sum = (values) => values.reduce((a, b) => a + b, 0);
const dayOf = (iso) => Number(iso.slice(8, 10));
const running = (values) => values.reduce((out, v) => [...out, (out[out.length - 1] || 0) + v], []);
`;
const code = `${helpers}${cut(source("spending"), "houseFigures")}${cut(source("bill-insights"), "billParts")}`;
const { houseFigures, billParts } = await import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);

const days = ["2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02"];
const figures = { days, totals: [2, 2, 3, 2], todayForecast: 4, monthIdx: [2, 3], lastIdx: [0, 1], daysInMonth: 31, dayOfMonth: 2, doneToday: 0.5 };
const report = {
  price_per_kwh: 0.2,
  power_terms: { price: 0.1, fixed_per_day: 1 },
  house: { power: { rest: [8, 8, 7], rest_day: 6, day: 10, measured_share: 0.4 } },
};

test("the whole house is what is counted plus what the model says is not, day by day", () => {
  const house = houseFigures(report, figures);
  assert.equal(house.monthKwh, 3 + 7 + 2 + 6 * 0.5);
  assert.ok(Math.abs(house.month - (15 * 0.1 + 1.5)) < 1e-9);
  assert.ok(Math.abs(house.monthForecast - ((10 + 10 + 10 * 29) * 0.1 + 31)) < 1e-9);
  assert.equal(house.lastMonth, 20 * 0.1 + 2);
  assert.equal(house.run.length, 2);
  assert.equal(house.unmeasured, 6);
});

test("without a model there is no whole house, and without a bill the option's price holds", () => {
  assert.equal(houseFigures({ ...report, house: { power: null } }, figures), null);
  assert.equal(houseFigures({ ...report, house: null }, figures), null);
  assert.equal(houseFigures({ ...report, power_terms: null }, figures).price, 0.2);
});

test("a bill splits in measured, estimated and what only it knows, and never adds up to more than itself", () => {
  const parts = billParts({ actual: 100, measured: 40, basal: 10, estimated: 10 });
  assert.deepEqual([parts.measured, parts.estimated, parts.rest, parts.restKwh], [0.4, 0.2, 0.4, 40]);
  const over = billParts({ actual: 50, measured: 80, basal: 10, estimated: 10 });
  assert.equal(over.rest, 0);
  assert.ok(Math.abs(over.measured + over.estimated - 1) < 1e-9);
});
