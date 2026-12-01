// One shared copy of the home, kept current over a WebSocket to the Atalaya server.

import { useEffect, useState } from "../vendor/preact-htm.js";

export function readPref(key) {
  try {
    return localStorage.getItem(`atalaya.${key}`);
  } catch {
    return null; // storage can be blocked; the app works without it
  }
}

export function writePref(key, value) {
  try {
    if (value == null) localStorage.removeItem(`atalaya.${key}`);
    else localStorage.setItem(`atalaya.${key}`, value);
  } catch {
    /* see readPref */
  }
}

export const store = {
  link: "connecting", // connecting | open | closed (browser <-> Atalaya)
  connected: false, // Atalaya <-> Home Assistant
  mode: null,
  home: {},
  floors: [],
  areas: [],
  entities: {},
  states: {},
  weather: null,
  notifications: [], // Home Assistant's persistent notifications, newest first
  roomGroups: [], // areas shown as one block: [["Living room", "Kitchen"]]
  viewer: { address: "", person: null, everyone: false }, // who the server recognised this device as
  presence: { people: {}, household: null }, // where each visible person is, and how many are home (presence.py)
  assistant: { enabled: false }, // the AI chat and voice (see assistant.js)
  appliances: [], // oven, dishwasher, washer, TV... and which entity plays which role
  shopping: { items: [], suggestions: [], categories: [] }, // the shopping list (see shopping.js)
  vacuums: [], // robot vacuums, the same way (see vacuums.py)
  announce: { rooms: [], sounds: [], speaks: false }, // rooms with a speaker, sounds and voice (see announce.py)
  appVersion: null,
  lang: readPref("lang"), // this visitor's own choice
  defaultLang: null, // the language set in the app's options
  theme: readPref("theme"), // null follows the system
  toast: null,
};

const listeners = new Set();
let scheduled = false;

/** Draw again after changing the store by hand (an optimistic tick, say). */
export const refresh = () => changed();

function changed() {
  if (scheduled) return;
  scheduled = true;
  // Coalesce bursts of state changes into one render.
  setTimeout(() => {
    scheduled = false;
    for (const listener of listeners) listener((n) => n + 1);
  }, 16);
}

export function useStore() {
  const [, bump] = useState(0);
  useEffect(() => {
    listeners.add(bump);
    return () => listeners.delete(bump);
  }, []);
  return store;
}

// ---- preferences ----------------------------------------------------------

export function effectiveLang() {
  const wanted = store.lang || store.defaultLang || store.home.language || navigator.language || "en";
  return /^(es|ca|gl|eu)/i.test(wanted) ? "es" : "en";
}

export function setLang(lang) {
  store.lang = lang;
  writePref("lang", lang);
  document.documentElement.lang = lang;
  changed();
}

export function applyTheme() {
  if (store.theme) document.documentElement.dataset.theme = store.theme;
  else delete document.documentElement.dataset.theme;
}

export function isDark() {
  return store.theme ? store.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
}

export function toggleTheme() {
  store.theme = isDark() ? "light" : "dark";
  writePref("theme", store.theme);
  applyTheme();
  changed();
}

let toastTimer;
export function toast(message) {
  store.toast = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    store.toast = null;
    changed();
  }, 4000);
  changed();
}

// ---- connection -----------------------------------------------------------

let socket = null;
let nextId = 1;
let retry = 1000;
const waiting = new Map();

function socketUrl() {
  const url = new URL("api/ws", document.baseURI); // relative: works behind Home Assistant ingress
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url;
}

export function connect() {
  socket = new WebSocket(socketUrl());
  socket.onopen = () => {
    retry = 1000;
  };
  socket.onmessage = (event) => receive(JSON.parse(event.data));
  socket.onclose = () => {
    socket = null;
    store.link = "closed";
    for (const { reject } of waiting.values()) reject(new Error("disconnected"));
    waiting.clear();
    changed();
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 10000);
  };
}

function receive(message) {
  switch (message.type) {
    case "snapshot":
      store.link = "open";
      store.connected = message.connected;
      store.mode = message.mode;
      store.home = message.home || {};
      store.floors = message.floors || [];
      store.areas = message.areas || [];
      store.entities = message.entities || {};
      store.states = message.states || {};
      store.weather = message.weather;
      store.notifications = message.notifications || [];
      forgetGuesses();
      store.roomGroups = message.room_groups || [];
      store.viewer = message.viewer || { address: "", person: null, everyone: false };
      store.presence = message.presence || { people: {}, household: null };
      store.defaultLang = message.language || null;
      if (message.app_version) store.appVersion = message.app_version;
      store.assistant = message.assistant || { enabled: false };
      store.appliances = message.appliances || [];
      if (message.shopping) store.shopping = message.shopping;
      store.vacuums = message.vacuums || [];
      store.announce = message.announce || { rooms: [], sounds: [], speaks: false };
      document.documentElement.lang = effectiveLang();
      break;
    case "states":
      for (const [entityId, state] of Object.entries(message.changed)) {
        settle(entityId);
        if (state) store.states[entityId] = state;
        else delete store.states[entityId];
      }
      break;
    case "notifications":
      store.notifications = message.notifications || [];
      break;
    case "presence":
      store.presence = { people: message.people || {}, household: message.household || null };
      break;
    case "shopping":
      store.shopping = message.shopping;
      break;
    case "weather":
      store.weather = message.weather;
      break;
    case "status":
      store.connected = message.connected;
      break;
    case "result": {
      const pending = waiting.get(message.id);
      if (!pending) return;
      waiting.delete(message.id);
      if (message.ok) pending.resolve(message.data);
      else pending.reject(new Error(message.error || "failed"));
      return;
    }
    default:
      return;
  }
  changed();
}

export function request(type, payload = {}) {
  return new Promise((resolve, reject) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      reject(new Error("disconnected"));
      return;
    }
    const id = nextId++;
    waiting.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, type, ...payload }));
  });
}

// ---- acting before Home Assistant answers ----------------------------------
//
// A tap should show its effect at once, not after the round trip to Home
// Assistant and the device. For the services whose outcome is predictable the
// store takes a guess straight away. Home Assistant's own state replaces the
// guess as soon as it arrives; a guess nothing confirms is rolled back.

const GUESS_MS = 5000;
const guesses = new Map(); // entity id -> { before, timer }

function settle(entityId) {
  const guess = guesses.get(entityId);
  if (!guess) return;
  clearTimeout(guess.timer);
  guesses.delete(entityId);
}

function forgetGuesses() {
  for (const guess of guesses.values()) clearTimeout(guess.timer);
  guesses.clear();
}

function rollBack(entityId) {
  const guess = guesses.get(entityId);
  if (!guess) return;
  clearTimeout(guess.timer);
  guesses.delete(entityId);
  if (guess.before) store.states[entityId] = guess.before;
  changed();
}

const ONOFF = { turn_on: true, turn_off: false };

/** The state an entity is about to be in, or null when it cannot be told in advance. */
function predict(domain, service, state, data) {
  const attributes = state.a;
  const on = service === "toggle" ? state.s !== "on" : ONOFF[service];
  if (domain === "light") {
    if (on === undefined) return null;
    if (!on) return { s: "off", a: { ...attributes, brightness: null } };
    const next = { ...attributes };
    if (data.brightness_pct != null) next.brightness = Math.max(1, Math.round(data.brightness_pct * 2.55));
    else if (next.brightness == null) next.brightness = 255;
    if (data.color_temp_kelvin != null) Object.assign(next, { color_temp_kelvin: data.color_temp_kelvin, color_mode: "color_temp" });
    if (data.rgb_color) Object.assign(next, { rgb_color: data.rgb_color, color_mode: "rgb" });
    return { s: "on", a: next };
  }
  if (["switch", "input_boolean", "fan", "automation"].includes(domain)) {
    return on === undefined ? null : { s: on ? "on" : "off", a: attributes };
  }
  if (domain === "climate") {
    if (service === "set_temperature" && data.temperature != null) return { s: state.s, a: { ...attributes, temperature: data.temperature } };
    if (service === "set_hvac_mode") return { s: data.hvac_mode, a: attributes };
    if (service === "set_fan_mode") return { s: state.s, a: { ...attributes, fan_mode: data.fan_mode } };
  }
  return null;
}

function guess(domain, service, entityIds, data) {
  let any = false;
  for (const entityId of entityIds) {
    const state = store.states[entityId];
    const next = state && predict(domain, service, state, data);
    if (!next) continue;
    const before = guesses.get(entityId)?.before || state;
    settle(entityId);
    guesses.set(entityId, { before, timer: setTimeout(() => rollBack(entityId), GUESS_MS) });
    store.states[entityId] = { ...state, ...next };
    any = true;
  }
  if (any) changed();
}

/** Ask Home Assistant to do something; the page shows it at once, and failures surface as a toast. */
export function call(domain, service, target, data = {}) {
  const normalized = typeof target === "string" || Array.isArray(target) ? { entity_id: target } : target;
  const ids = [].concat(normalized.entity_id || []);
  guess(domain, service, ids, data);
  return request("call", { domain, service, target: normalized, data }).catch((error) => {
    ids.forEach(rollBack);
    toast(error.message);
  });
}

/** Dismiss a Home Assistant notification; it leaves the page at once. */
export function dismiss(notificationId) {
  const before = store.notifications;
  store.notifications = before.filter((item) => item.id !== notificationId);
  changed();
  return request("dismiss", { notification_id: notificationId }).catch((error) => {
    store.notifications = before;
    toast(error.message);
  });
}
