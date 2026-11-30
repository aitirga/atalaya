// The shopping list on the page: the server keeps it and pushes every change; a tap shows at once.

import { refresh, store, toast } from "./store.js";

// The supermarket's order, and how each aisle looks.
export const AISLES = {
  produce: { emoji: "🥬", color: "#27a35c" },
  bakery: { emoji: "🥖", color: "#d99a2b" },
  meat_fish: { emoji: "🥩", color: "#e0525a" },
  dairy: { emoji: "🥛", color: "#3f8ee6" },
  pantry: { emoji: "🥫", color: "#e07a2c" },
  breakfast: { emoji: "☕", color: "#a4724d" },
  frozen: { emoji: "🧊", color: "#2fb4cf" },
  drinks: { emoji: "🧃", color: "#e0669e" },
  household: { emoji: "🧽", color: "#6e7fb3" },
  personal_care: { emoji: "🧴", color: "#16a395" },
  other: { emoji: "🛒", color: "#8a93a6" },
};
export const AISLE_ORDER = Object.keys(AISLES);
export const aisleOf = (item) => AISLES[item.category] || AISLES.other;

const url = (path) => new URL(path, document.baseURI);

async function send(body) {
  const response = await fetch(url("api/shopping"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.ok === false) throw new Error(payload?.error || `HTTP ${response.status}`);
  return payload;
}

/** Change the copy on the page now; the server's push replaces it, and a failure puts it back. */
async function optimistic(change, body) {
  const before = store.shopping;
  store.shopping = { ...before, items: change(before.items.map((item) => ({ ...item }))) };
  refresh();
  try {
    return await send(body);
  } catch (error) {
    store.shopping = before;
    refresh();
    toast(error.message);
    return null;
  }
}

export const pending = () => store.shopping.items.filter((item) => !item.done);
export const inCart = () => store.shopping.items.filter((item) => item.done);

/** Typed text: the server reads it (with the quick model when there is one) and answers with the items. */
export async function addText(text) {
  try {
    return await send({ op: "add", text });
  } catch (error) {
    toast(error.message);
    return null;
  }
}

export const addItem = (item, source = "page") => send({ op: "add_item", item, source }).catch((error) => toast(error.message));

export function setDone(id, done) {
  const now = Date.now() / 1000;
  return optimistic((items) => items.map((item) => (item.id === id ? { ...item, done, done_at: done ? now : null } : item)), { op: "done", id, done });
}

export const remove = (id) => optimistic((items) => items.filter((item) => item.id !== id), { op: "remove", id });

export const update = (id, changes) =>
  optimistic((items) => items.map((item) => (item.id === id ? { ...item, ...changes } : item)), { op: "update", id, ...changes });

export const clearCart = () => optimistic((items) => items.filter((item) => !item.done), { op: "clear_done" });

export function snooze(key) {
  const before = store.shopping;
  store.shopping = { ...before, suggestions: before.suggestions.filter((entry) => entry.key !== key) };
  refresh();
  return send({ op: "snooze", key }).catch((error) => {
    store.shopping = before;
    refresh();
    toast(error.message);
  });
}

export const stapleInfo = (key) => send({ op: "staple_info", key }).then((payload) => payload.staple);
export const setStaple = (key, every) => send({ op: "staple", key, every }).then((payload) => payload.staple);

/** Items grouped by aisle, in the supermarket's order. */
export function byAisle(items) {
  const groups = new Map();
  for (const item of items) {
    const aisle = AISLES[item.category] ? item.category : "other";
    if (!groups.has(aisle)) groups.set(aisle, []);
    groups.get(aisle).push(item);
  }
  return AISLE_ORDER.filter((aisle) => groups.has(aisle)).map((aisle) => [aisle, groups.get(aisle)]);
}

/** Where Siri's shortcut should post: the page's own address, over plain HTTP (the shortcut cannot vouch for a self-signed certificate). */
export function siriEndpoint() {
  const here = new URL(document.baseURI);
  if (here.protocol === "https:" && here.port && here.port !== "443") {
    here.protocol = "http:";
    here.port = "8099";
  }
  return new URL("api/shopping/siri", here).href;
}
