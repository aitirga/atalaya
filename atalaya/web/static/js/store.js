// One shared copy of the home, kept current over a WebSocket to the Atalaya server.

import { useEffect, useState } from "../vendor/preact-htm.js";
import { hasBase, setBase, view } from "./outbox.js";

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
  shopping: view(), // the shopping list, with what this device still has to send on top (see shopping.js, outbox.js)
  shoppingKept: hasBase(), // whether this device has a list from before, to show without a connection
  late: false, // the server is taking its time to answer the first time
  floorplan: null, // the plan of the house for the 3D model: { plan, custom } (see floorplan.py)
  vacuums: [], // robot vacuums, the same way (see vacuums.py)
  announce: { rooms: [], sounds: [], speaks: false }, // rooms with a speaker, sounds and voice (see announce.py)
  made: [], // the small pages the assistant made (made.py)
  creations: { items: [], people: [] }, // what the assistant wrote and whose it is (see creations.py)
  watched: [], // the series watched lately on the TV's Apple TV, newest first (see watching.py)
  wanted: [], // «Mi lista»: the series saved to watch one day, newest first, with who saved each ({ by, by_name })
  tvPeople: [], // the household by name ({ id, name }), whom a title of «Mi lista» can be given to
  tracked: [], // the series followed for new episodes: { key, catalog, title, poster, app, by, by_name, fresh, latest, next }
  pc: null, // the Windows PC on the TV: { pcs: [...], pairing } (see pc.py)
  esports: null, // the day's esports briefing, the games and who is followed (see esports_brief.py)
  creators: null, // { channels, me, smart, limits }: the YouTube and Twitch channels this device's person sees (creators.py)
  cinema: null, // { active: {tv id: {since, paused}}, held: [tv ids] }: the cinema mode (cinema.py)
  ownTools: [], // [{ id, person, title, url, emoji, note, shared }]: one's own links and webs, and the shared ones (own_tools.py)
  reminders: null, // { items: [{ key, title, line, start, end, lead, phone, voice, by, done }] }: «Avísame» (reminders.py)
  tvSleep: {}, // TV id -> { until } or { after: "episode" }: when it turns itself off (tv.py)
  radars: [], // presence radars: where people are and the zones (see radar.py)
  robotKeeper: {}, // by robot: when today's clean is due and what needs somebody (see robot_keeper.py)
  zigbee: null, // what the Zigbee guard sees and is doing, when it is on (see zigbee.py)
  split: null, // the shared expenses, once the Gastos page asked for them (see split.py); kept live here
  boosts: {}, // climate units at full power for an hour: { entity_id: { mode, until, started } } (see boost.py)
  guest: null, // a party guest's page: { name, end } of the party (guests.py); null for the house's own
  appVersion: null,
  lang: readPref("lang"), // this visitor's own choice
  defaultLang: null, // the language set in the app's options
  cards: readPref("cards") !== "off",
  theme: readPref("theme"), // null follows the system
  toast: null,
  toastAction: null,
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

export function setCards(enabled) {
  store.cards = enabled;
  writePref("cards", enabled ? null : "off");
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
  setTheme(isDark() ? "light" : "dark");
}

/** "light", "dark", or "auto" (null): follow the device, day and night. */
export function setTheme(theme) {
  store.theme = theme === "light" || theme === "dark" ? theme : null;
  writePref("theme", store.theme);
  applyTheme();
  changed();
}

// Following the device: the CSS changes by itself, but what is drawn with isDark() (the 3D house) is drawn again.
try {
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!store.theme) changed();
  });
} catch {
  /* an old browser without it keeps the theme it started with */
}

let toastTimer;
/** A short message; `action` ({ label, run, ms }) adds a button, such as Deshacer, and keeps it longer. */
export function toast(message, action = null) {
  store.toast = message;
  store.toastAction = action;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => {
      store.toast = null;
      store.toastAction = null;
      changed();
    },
    action ? action.ms || 6000 : 4000,
  );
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

// Without coverage a connection can take half a minute to fail: after this long the page stops
// waiting and shows what it keeps (the shopping list).
const LATE_MS = 3500;
let lateTimer = null;

/**
 * The socket would not open. From outside the home that may be the door: this device's key was
 * taken back (or never given), and then the page to show is the one that asks to be let in.
 */
let knocking = false;
async function knock() {
  if (knocking) return;
  knocking = true;
  try {
    const response = await fetch(new URL("api/health", document.baseURI), { cache: "no-store" });
    if (response.status === 401) location.reload();
  } catch {
    // no connection: nothing to learn
  }
  knocking = false;
}

export function connect() {
  if (store.mode === null && lateTimer === null) {
    lateTimer = setTimeout(() => {
      store.late = store.mode === null;
      changed();
    }, LATE_MS);
  }
  socket = new WebSocket(socketUrl());
  socket.onopen = () => {
    retry = 1000;
  };
  socket.onmessage = (event) => receive(JSON.parse(event.data));
  socket.onclose = () => {
    socket = null;
    if (store.link !== "open") knock();
    store.link = "closed";
    for (const { reject } of waiting.values()) reject(new Error("disconnected"));
    waiting.clear();
    changed();
    // The arrangement API may already be back while a cold-start tab still
    // waits for the house snapshot. Wake the pending retry once on reconnect.
    const resume = () => {
      clearTimeout(timer);
      removeEventListener("online", resume);
      connect();
    };
    const timer = setTimeout(resume, retry);
    addEventListener("online", resume);
    retry = Math.min(retry * 2, 10000);
  };
}

function receive(message) {
  switch (message.type) {
    case "snapshot":
      store.link = "open";
      store.late = false;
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
      if (message.shopping) {
        store.shopping = setBase(message.shopping);
        store.shoppingKept = true;
      }
      dispatchEvent(new Event("atalaya:online")); // whoever queued changes can send them now
      store.vacuums = message.vacuums || [];
      store.floorplan = message.floorplan || null;
      store.announce = message.announce || { rooms: [], sounds: [], speaks: false };
      store.boosts = message.boosts || {};
      store.radars = message.radars || [];
      store.robotKeeper = message.robot_keeper || {};
      store.zigbee = message.zigbee || null;
      store.creations = message.creations || { items: [], people: [] };
      store.made = message.made || [];
      store.watched = message.watched || [];
      store.wanted = message.wanted || [];
      store.tracked = message.tracked || [];
      store.tvPeople = message.tv_people || [];
      store.tvSleep = message.tv_sleep || {};
      store.pc = message.pc || null;
      store.esports = message.esports || null;
      store.creators = message.creators || null;
      store.cinema = message.cinema || null;
      store.reminders = message.reminders || null;
      store.ownTools = message.own_tools || [];
      store.guest = message.guest || null;
      document.documentElement.lang = effectiveLang();
      break;
    case "states":
      for (const [entityId, state] of Object.entries(message.changed)) {
        if (heldBack(entityId, state)) continue;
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
      store.shopping = setBase(message.shopping);
      store.shoppingKept = true;
      break;
    case "split":
      if (store.split) store.split = message.split;
      break;
    case "boosts":
      store.boosts = message.boosts || {};
      break;
    case "radars":
      store.radars = message.radars || [];
      break;
    case "robot_keeper":
      store.robotKeeper = message.robot_keeper || {};
      break;
    case "zigbee":
      store.zigbee = message.zigbee || null;
      break;
    case "radar": {
      const index = store.radars.findIndex((radar) => radar.id === message.radar.id);
      if (index >= 0) store.radars[index] = message.radar;
      else store.radars.push(message.radar);
      break;
    }
    case "made":
      store.made = message.made || [];
      break;
    case "made_state": // one of those pages keeps something new: the frame that shows it is told (views/made.js)
      dispatchEvent(new CustomEvent("atalaya:made", { detail: { id: message.id, state: message.state || {} } }));
      return;
    case "creations":
      store.creations = message.creations || { items: [], people: [] };
      break;
    case "watched":
      store.watched = message.watched || [];
      store.wanted = message.wanted || [];
      store.tracked = message.tracked || [];
      break;
    case "pc":
      store.pc = message.pc || null;
      break;
    case "esports":
      store.esports = message.esports || null;
      break;
    case "creators":
      store.creators = message.creators || null;
      break;
    case "cinema":
      store.cinema = message.cinema || null;
      break;
    case "own_tools":
      store.ownTools = message.items || [];
      break;
    case "reminders":
      store.reminders = message.reminders || null;
      break;
    case "tv_sleep":
      store.tvSleep = message.tv_sleep || {};
      break;
    case "floorplan":
      store.floorplan = message.floorplan || null;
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
// A tap or a slider should show its effect at once, not after the round trip to
// Home Assistant and the device. For the services whose outcome is predictable
// the store shows it straight away and keeps showing it until Home Assistant
// reports it: a light fading, a TV stepping its volume or a first echo with the
// old value do not pull the control back. Every real state that arrives in the
// meantime is kept, and shown if the change is never confirmed (after the
// guess's time) or the call fails.

const GUESS_MS = 10_000;
const guesses = new Map(); // entity id -> { want, real, timer }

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
  if (guess.real) store.states[entityId] = guess.real;
  changed();
}

const shownWith = (state, want) => ({ ...state, s: want.s ?? state.s, a: { ...state.a, ...want.a } });
const close = (a, b, tolerance) => (typeof a === "number" && typeof b === "number" ? Math.abs(a - b) <= tolerance : a === b);

/** Whether a state Home Assistant reports is the change that was asked for. */
function confirms(want, state) {
  if (want.s != null && state.s !== want.s) return false;
  return Object.entries(want.check).every(([key, tolerance]) => close(state.a[key], want.a[key], tolerance));
}

/** A state from Home Assistant: true when it is kept behind a guess it does not confirm yet. */
function heldBack(entityId, state) {
  const guess = guesses.get(entityId);
  if (!guess) return false;
  if (!state || state.s === "unavailable" || confirms(guess.want, state)) {
    settle(entityId);
    return false;
  }
  guess.real = state;
  store.states[entityId] = shownWith(state, guess.want);
  return true;
}

const ONOFF = { turn_on: true, turn_off: false };

/**
 * What a call is about to change, or null when it cannot be told in advance:
 * { s, a: attributes to show, check: { attribute: tolerance } that must match before
 * the guess gives way, ms: how long to wait for that }. A guess is only checked on
 * what Home Assistant reports faithfully: a colour comes back converted, so only
 * the state and the brightness hold a light's guess.
 */
function predict(domain, service, state, data) {
  const attributes = state.a;
  const on = service === "toggle" ? state.s !== "on" : ONOFF[service];
  if (domain === "light") {
    if (on === undefined) return null;
    if (!on) return { s: "off", a: { brightness: null }, check: {} };
    const a = {};
    const check = {};
    if (data.brightness_pct != null) {
      a.brightness = Math.max(1, Math.round(data.brightness_pct * 2.55));
      check.brightness = 3;
    } else if (attributes.brightness == null) a.brightness = 255;
    if (data.color_temp_kelvin != null) Object.assign(a, { color_temp_kelvin: data.color_temp_kelvin, color_mode: "color_temp" });
    if (data.rgb_color) Object.assign(a, { rgb_color: data.rgb_color, color_mode: "rgb" });
    return { s: "on", a, check };
  }
  if (["switch", "input_boolean", "fan", "automation"].includes(domain)) {
    return on === undefined ? null : { s: on ? "on" : "off", a: {}, check: {} };
  }
  if (domain === "climate") {
    if (service === "set_temperature" && data.temperature != null) return { a: { temperature: data.temperature }, check: { temperature: 0.05 } };
    if (service === "set_hvac_mode") return { s: data.hvac_mode, a: {}, check: {} };
    if (service === "set_fan_mode") return { a: { fan_mode: data.fan_mode }, check: { fan_mode: 0 } };
  }
  // Helpers report their value as the state: a number as Python writes a float ("21.0"), a time as "07:15:00".
  if (domain === "input_select" && service === "select_option") return { s: String(data.option), a: {}, check: {} };
  if (domain === "input_number" && service === "set_value" && Number.isFinite(Number(data.value))) {
    const value = Number(data.value);
    return { s: Number.isInteger(value) ? value.toFixed(1) : String(value), a: {}, check: {} };
  }
  if (domain === "input_datetime" && service === "set_datetime" && (data.datetime || data.time)) return { s: String(data.datetime || data.time), a: {}, check: {} };
  if (domain === "media_player") {
    // A TV that only steps its volume takes a few seconds to get there (see volume.py).
    if (service === "volume_set" && data.volume_level != null) return { a: { volume_level: data.volume_level }, check: { volume_level: 0.005 }, ms: 30_000 };
    if (service === "volume_mute") return { a: { is_volume_muted: !!data.is_volume_muted }, check: { is_volume_muted: 0 } };
  }
  return null;
}

function guess(domain, service, entityIds, data) {
  let any = false;
  for (const entityId of entityIds) {
    const state = store.states[entityId];
    const want = state && predict(domain, service, state, data);
    if (!want) continue;
    const real = guesses.get(entityId)?.real || state;
    settle(entityId);
    guesses.set(entityId, { want, real, timer: setTimeout(() => rollBack(entityId), want.ms || GUESS_MS) });
    store.states[entityId] = shownWith(real, want);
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
