// The shopping list on the page: the server keeps it and pushes every change; a tap shows at once.
// Every change goes through a queue kept on the device (outbox.js), so the list also works in a
// supermarket without coverage: what was ticked or added there is sent when the server is back.

import { alreadyDone, bodies, push, queued, settle, view } from "./outbox.js";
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
const RETRY_MS = 20_000;

/**
 * Send one request. `{ payload }` when the server did it, `{ refused }` when it never will
 * (the item is gone, the text says nothing), `{ later: true }` when it could not be asked:
 * no network, the server restarting, or a device that has to be let in again.
 */
async function post(body) {
  let response;
  // Bad coverage answers nothing for a long time: past this, the change waits in the queue.
  const patience = AbortSignal.timeout?.(body.op === "add" ? 20_000 : 10_000);
  try {
    response = await fetch(url("api/shopping"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: patience,
    });
  } catch {
    return { later: true };
  }
  if (response.status >= 500 || response.status === 401 || response.status === 403) return { later: true };
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.ok === false) return { refused: payload?.error || `HTTP ${response.status}` };
  return { payload: payload || {} };
}

const waiting = new Map(); // change id -> who is waiting for its answer
let flushing = false;
let retry = null;

function show() {
  store.shopping = view();
  refresh();
}

function answer(opId, value) {
  waiting.get(opId)?.(value);
  waiting.delete(opId);
}

/** Send what is queued, oldest first; stops at the first change that cannot be sent now. */
export async function flush() {
  if (flushing) return;
  flushing = true;
  clearTimeout(retry);
  try {
    while (queued().length) {
      const op = queued()[0];
      if (alreadyDone(op.id)) {
        settle(op.id); // sent before, its answer was lost: the server's list already has it
        answer(op.id, {});
        continue;
      }
      let first = null;
      let refused = null;
      for (const body of bodies(op)) {
        const result = await post(body);
        if (result.later) {
          for (const pending of queued()) answer(pending.id, { queued: true });
          retry = setTimeout(flush, RETRY_MS);
          return;
        }
        if (result.refused) refused = result.refused;
        else first = first || result.payload;
      }
      const made = (first?.items || []).map((item) => item.id).concat(first?.ids || []);
      settle(op.id, made);
      if (refused && waiting.has(op.id)) toast(refused); // only while whoever asked is still looking
      answer(op.id, refused ? null : first || {});
    }
  } finally {
    flushing = false;
    show();
  }
}

/**
 * Make a change: it shows at once, is kept on the device and is sent as soon as the server can
 * be reached. Resolves with the server's answer, `{ queued: true }` when it has to wait for a
 * connection, or null when the server refused it (the list goes back to what it was).
 */
function change(body) {
  const op = push(body);
  show();
  const done = new Promise((resolve) => waiting.set(op.id, resolve));
  flush();
  return done;
}

// Back in reach: the socket is open again (store.js says so), or the device has a network again.
addEventListener("atalaya:online", flush);
addEventListener("online", flush);
if (queued().length) retry = setTimeout(flush, 1500);

export const pending = () => store.shopping.items.filter((item) => !item.done);
export const inCart = () => store.shopping.items.filter((item) => item.done);
/** How many changes wait for a connection. */
export const unsent = () => queued().length;

/** Typed text: the server reads it (with the quick model when there is one) and answers with the items. */
export const addText = (text) => change({ op: "add", text });

export const addItem = (item, source = "page") => change({ op: "add_item", item, source });

export const setDone = (id, done) => change({ op: "done", id, done });

export const remove = (id) => change({ op: "remove", id });

export const update = (id, changes) => change({ op: "update", id, ...changes });

export const clearCart = () => change({ op: "clear_done" });

export const snooze = (key) => change({ op: "snooze", key });

/** What only the server knows (how often a product runs out): asked, never queued. */
async function ask(body) {
  const result = await post(body);
  if (result.payload) return result.payload;
  throw new Error(result.refused || "offline");
}

export const stapleInfo = (key) => ask({ op: "staple_info", key }).then((payload) => payload.staple);
export const setStaple = (key, every) => ask({ op: "staple", key, every }).then((payload) => payload.staple);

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
