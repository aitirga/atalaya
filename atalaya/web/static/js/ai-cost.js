// Standard short-context USD per million tokens, 2026-12-19.
// https://developers.openai.com/api/docs/pricing — provider invoices can differ.
const rates = new Map([
  ["gpt-6.1-terra", [1, 0.05, 5]],
  ["gpt-6-luna", [0.10, 0.01, 0.50]],
]);

export function costEstimate(rows) {
  let tokens = 0, web = 0, calls = 0, excluded = 0;
  for (const row of rows) {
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
