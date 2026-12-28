// What the shelf of games says with its figures (views/shelf.js); the prices are worked out by the server.

/** The readings that can be compared with the last one: sales with sales, asking prices with asking prices. */
export const newest = (history) => history.filter((point) => point.basis === history.at(-1).basis);

export const ranking = (games) => games.filter((game) => game.score > 0).sort((a, b) => b.score - a.score);

/** What the game was worth after each reading: the middle one of the last three, as the server's own (game_prices.worth). */
export const worths = (history) => newest(history).map((point, i, all) => {
  const last = all.slice(Math.max(0, i - 2), i + 1).map((one) => one.value).sort((a, b) => a - b);
  return { at: point.at, value: last[(last.length - 1) >> 1] };
});

/** The last months of that, the ones a game's change is worked out from (game_prices.change). */
export const lately = (history, now) => worths(history).filter((point) => now - point.at <= 90 * 86400);

export const followed = (games) => games.filter((game) => game.status === "ok" && !game.sold && game.worth != null);

/** What today's games were worth all together, from `since` to `now`. A game counts with its first price until it had one,
    so adding games does not look like a rise. */
export function together(games, since, now, steps = 60) {
  const lines = followed(games).map((game) => worths(game.history));
  if (!lines.length) return [];
  const from = Math.max(since, Math.min(...lines.map((line) => line[0].at)));
  if (now - from < 86400) return [];
  return Array.from({ length: steps + 1 }, (_, i) => {
    const at = from + ((now - from) * i) / steps;
    return { at, value: lines.reduce((sum, line) => sum + (line.findLast((point) => point.at <= at) || line[0]).value, 0) };
  });
}

/** Points as the places of a line in a box. A quiet price stays flat: the box is never closer than a tenth of the worth. */
export function drawn(points, width, height, air = 4) {
  const values = points.map((point) => point.value);
  const low = Math.min(...values), high = Math.max(...values), middle = (low + high) / 2;
  const span = Math.max(high - low, middle * 0.1) || 1;
  const first = points[0].at, long = points.at(-1).at - first || 1;
  return points.map((point) => [((point.at - first) / long) * width, height / 2 - ((point.value - middle) / span) * (height - 2 * air)]);
}

const MOVED = 0.05;
export const moving = (game) => (game.change >= MOVED ? "up" : game.change <= -MOVED ? "down" : "");

const percent = (share) => Math.round(Math.abs(share) * 100) + " %";

export function movement(game) {
  if (game.looking || (game.status === "ok" && !game.next && !game.sold)) return { text: "Buscando precio…", tone: "" };
  if (game.worth == null) return { text: "Sin precio todavía", tone: "" };
  if (game.keep) return { text: "No lo vendes", tone: "" };
  if (moving(game) === "up") return { text: `Sube ${percent(game.change)}`, tone: "up" };
  if (moving(game) === "down") return { text: `Baja ${percent(game.change)}`, tone: "down" };
  if (game.history.at(-1).n < 3) return { text: "Pocos precios", tone: "" };
  return { text: game.change == null ? "Seguido desde ahora" : "Estable", tone: "" };
}

export function totals(games) {
  const own = games.filter((game) => game.status === "ok" && !game.sold);
  const priced = own.filter((game) => game.worth != null);
  const sum = priced.reduce((total, game) => total + game.worth, 0);
  const compared = priced.filter((game) => game.change != null);
  const moved = compared.length ? compared.reduce((total, game) => total + game.worth - game.worth / (1 + game.change), 0) : null;
  return { own: own.length, priced: priced.length, sum, moved };
}

export function headline(moved, money) {
  if (moved == null) return "Es lo que valen hoy. El precio se sigue desde ahora.";
  if (Math.abs(moved) < 1) return "Sin cambios en los últimos meses";
  return `${moved > 0 ? "+" : "−"}${money(Math.abs(moved))} en los últimos meses`;
}

const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
export const matches = (game, words) =>
  plain(words).split(/\s+/).every((word) => plain(`${game.title} ${game.platform} ${game.edition}`).includes(word));

export function ago(at, now = Date.now() / 1000) {
  const days = Math.floor((now - at) / 86400);
  return days < 1 ? "hoy" : days === 1 ? "ayer" : `hace ${days} días`;
}
