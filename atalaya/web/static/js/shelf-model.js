// What the shelf of games says with its figures (views/shelf.js); the prices are worked out by the server.

/** The readings that can be compared with the last one: sales with sales, asking prices with asking prices. */
export const newest = (history) => history.filter((point) => point.basis === history.at(-1).basis);

export const ranking = (games) => games.filter((game) => game.score > 0).sort((a, b) => b.score - a.score);

const percent = (share) => Math.round(Math.abs(share) * 100) + " %";

export function movement(game) {
  if (game.looking || (game.status === "ok" && !game.next && !game.sold)) return { text: "Buscando precio…", tone: "" };
  if (game.worth == null) return { text: "Sin precio todavía", tone: "" };
  if (game.keep) return { text: "No lo vendes", tone: "" };
  if (game.change >= 0.05) return { text: `Sube ${percent(game.change)}`, tone: "up" };
  if (game.change <= -0.05) return { text: `Baja ${percent(game.change)}`, tone: "down" };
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
