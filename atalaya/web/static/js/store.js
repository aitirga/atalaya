// One shared copy of the home, kept current over a WebSocket to the Atalaya server.

import { useEffect, useState } from "../vendor/preact-htm.js";

function readPref(key) {
  try {
    return localStorage.getItem(`atalaya.${key}`);
  } catch {
    return null; // storage can be blocked; the app works without it
  }
}

function writePref(key, value) {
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
  user: null,
  appVersion: null,
  lang: readPref("lang"),
  theme: readPref("theme"), // null follows the system
  toast: null,
};

const listeners = new Set();
let scheduled = false;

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

/** Inside Home Assistant, the language of the logged-in user's profile. */
function hostLang() {
  try {
    return window.parent !== window ? window.parent.document.documentElement.lang || null : null;
  } catch {
    return null; // framed by another origin
  }
}

export function effectiveLang() {
  const wanted = store.lang || hostLang() || store.home.language || navigator.language || "en";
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
      if (message.user !== undefined) store.user = message.user;
      if (message.app_version) store.appVersion = message.app_version;
      document.documentElement.lang = effectiveLang();
      break;
    case "states":
      for (const [entityId, state] of Object.entries(message.changed)) {
        if (state) store.states[entityId] = state;
        else delete store.states[entityId];
      }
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

/** Ask Home Assistant to do something; failures surface as a toast. */
export function call(domain, service, target, data = {}) {
  const normalized = typeof target === "string" || Array.isArray(target) ? { entity_id: target } : target;
  return request("call", { domain, service, target: normalized, data }).catch((error) => {
    toast(error.message);
  });
}
