// Short-context USD per million tokens, 2026-12-24: read, read from the cache, written.
// https://developers.openai.com/api/docs/pricing — provider invoices can differ.
const rates = new Map([
  ["gpt-6.1-terra", [1, 0.05, 5]],
  ["gpt-6.1-terra flex", [0.5, 0.025, 2.5]], // the slow tier, for what nobody waits for (ai.py)
  ["gpt-6.2-sol", [2, 0.1, 10]], // reads the songbook's sheets
  ["gpt-6-luna", [0.10, 0.01, 0.50]],
]);

export function costEstimate(rows) {
  let tokens = 0, web = 0, calls = 0, excluded = 0;
  for (const row of rows) {
    if (row.who.endsWith(" plan")) continue; // answered by the owner's own plan (agents/): the key paid nothing
    const price = rates.get(row.who.split(" · ").at(-1));
    if (!price) {
      excluded += row.calls;
      continue;
    }
    const cached = Math.min(row.input, row.cached);
    tokens += ((row.input - cached) * price[0] + cached * price[1] + row.output * price[2]) / 1e6;
    web += row.web / 100;
    calls += row.calls;
  }
  return { tokens, web, calls, excluded, total: tokens + web };
}
