// The shopping list without a connection: the last list the server sent and the changes made
// since, both kept on the device. What the page shows is that list with those changes on top;
// shopping.js sends them when the server can be reached and the server's next push replaces them.
//
// Nothing here touches the page or the network, so it runs the same under a test.

const BASE_KEY = "atalaya.shopping";
const OUTBOX_KEY = "atalaya.shopping.outbox";
const IDS_KEY = "atalaya.shopping.ids";
const LOCAL = "local:"; // the id of an item the server has not seen yet, followed by its change's id
export const MAX_QUEUED = 300;

const EMPTY = { items: [], suggestions: [], categories: [], applied: {} };

function read(key, fallback) {
  try {
    const text = globalThis.localStorage?.getItem(key);
    return text ? JSON.parse(text) : fallback;
  } catch {
    return fallback; // private mode, or something that is not ours under that name
  }
}

function write(key, value) {
  try {
    globalThis.localStorage?.setItem(key, JSON.stringify(value));
  } catch {
    // no room or no storage: the page still works while it stays open
  }
}

let base = read(BASE_KEY, null); // what the server last said, null before it ever did
let queue = read(OUTBOX_KEY, []); // [{ id, at, body }], oldest first
let ids = read(IDS_KEY, {}); // change id -> the ids the server gave to what it added
if (!Array.isArray(queue)) queue = [];
if (!ids || typeof ids !== "object") ids = {};

export const isLocal = (id) => typeof id === "string" && id.startsWith(LOCAL);
export const localId = (opId) => `${LOCAL}${opId}`;
export const hasBase = () => base !== null;
export const queued = () => queue;

const newId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

/** Whether the server already did this change: by its id, or by the ids of its parts (see bodies). */
export function isApplied(applied, opId) {
  if (!applied) return false;
  return opId in applied || `${opId}:0` in applied;
}

/** The server ids of an item: itself, or what the server made of an item added here. null: not sent yet. */
function realIds(id, known) {
  if (!isLocal(id)) return [id];
  return known[id.slice(LOCAL.length)] || null;
}

/** The item a change adds, as it shows until the server has read it. */
function localItem(op) {
  const body = op.body;
  const entry = body.op === "add" ? { name: body.text } : body.item || {};
  return {
    id: localId(op.id),
    name: String(entry.name || "").trim(),
    quantity: entry.quantity || null,
    category: entry.category || "other",
    emoji: entry.emoji || null,
    done: false,
    done_at: null,
    added: op.at,
    local: true,
  };
}

/** A list with a change on top. `known` says which server items the items added here became. */
function applyOne(shopping, op, known) {
  const body = op.body;
  let { items, suggestions } = shopping;
  if (body.op === "add" || body.op === "add_item") {
    items = [...items, localItem(op)];
    if (body.op === "add_item") {
      const name = String(body.item?.name || "").toLowerCase();
      suggestions = suggestions.filter((entry) => String(entry.name || "").toLowerCase() !== name);
    }
  } else if (body.op === "clear_done") {
    items = items.filter((item) => !item.done);
  } else if (body.op === "snooze") {
    suggestions = suggestions.filter((entry) => entry.key !== body.key);
  } else {
    const targets = new Set(realIds(body.id, known) || [body.id]);
    if (body.op === "remove") items = items.filter((item) => !targets.has(item.id));
    else if (body.op === "done") items = items.map((item) => (targets.has(item.id) ? { ...item, done: !!body.done, done_at: body.done ? op.at : null } : item));
    else if (body.op === "update") {
      const { op: _op, id: _id, ...changes } = body;
      items = items.map((item) => (targets.has(item.id) ? { ...item, ...changes } : item));
    }
  }
  return { ...shopping, items, suggestions };
}

/** The server's list with the changes still to send on top. */
export function replay(shopping, ops, known = {}) {
  const start = shopping || EMPTY;
  const applied = start.applied || {};
  const learnt = { ...known };
  for (const [opId, made] of Object.entries(applied)) if (Array.isArray(made) && made.length) learnt[opId] = made;
  let list = { ...start, items: start.items || [], suggestions: start.suggestions || [] };
  for (const op of ops) if (!isApplied(applied, op.id)) list = applyOne(list, op, learnt);
  return list;
}

/** What to show now. */
export const view = () => replay(base, queue, ids);

function forget() {
  // The ids of added items matter only while a later change still points at them.
  const wanted = new Set(queue.map((op) => op.body.id).filter(isLocal).map((id) => id.slice(LOCAL.length)));
  for (const opId of Object.keys(ids)) if (!wanted.has(opId)) delete ids[opId];
  write(IDS_KEY, ids);
}

/** The server said how the list is: keep it for the next time without a connection. */
export function setBase(shopping) {
  base = shopping || EMPTY;
  write(BASE_KEY, base);
  for (const [opId, made] of Object.entries(base.applied || {})) {
    if (Array.isArray(made) && made.length && queue.some((op) => op.body.id === localId(opId))) ids[opId] = made;
  }
  write(IDS_KEY, ids);
  return view();
}

/** Queue a change made on this device. */
export function push(body, at = Date.now() / 1000) {
  const op = { id: newId(), at, body };
  queue = [...queue, op].slice(-MAX_QUEUED);
  write(OUTBOX_KEY, queue);
  return op;
}

/** The change was sent (or refused for good); `made` are the server ids of what it added. */
export function settle(opId, made = null) {
  queue = queue.filter((op) => op.id !== opId);
  write(OUTBOX_KEY, queue);
  if (made?.length) ids[opId] = made;
  forget();
}

/** Whether the server's last list already includes this change (its answer was lost on the way). */
export const alreadyDone = (opId) => isApplied(base?.applied, opId);

/**
 * What to send for a change: one request, or one per item when it points at a line typed here
 * that the server split in several ("leche y pan"). Empty: its item never reached the server.
 */
export function bodies(op) {
  const body = op.body;
  if (!("id" in body) || !isLocal(body.id)) return [{ ...body, op_id: op.id, at: op.at }];
  const made = { ...ids };
  for (const [opId, list] of Object.entries(base?.applied || {})) if (Array.isArray(list) && list.length) made[opId] = list;
  const targets = realIds(body.id, made) || [];
  return targets.map((id, index) => ({ ...body, id, op_id: `${op.id}:${index}`, at: op.at }));
}

/** Only for tests: start from nothing. */
export function reset() {
  base = null;
  queue = [];
  ids = {};
}
