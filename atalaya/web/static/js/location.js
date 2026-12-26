// This phone's own location, shared with Atalaya while its owner is out (presence.py).
//
// Away from home the Wi-Fi cannot see the phone, and the Home Assistant app's last
// fix may be hours old. The page open in the phone's browser can say where it is
// right now. It does so only for a device Atalaya recognises as somebody's and only
// on a secure page (browsers lend the location to HTTPS only). It never asks by
// itself: the first time, the person taps their own pill while out. Once they have
// said yes it is remembered on this device, and from then on the page shares where
// it is each time it is looked at and every few minutes while it stays open, at home
// too (a phone the Wi-Fi misses is still found at home), until the browser refuses.

import { readPref, refresh, request, store, writePref } from "./store.js";

const EVERY_MS = 3 * 60 * 1000; // a new fix at most this often
const TICK_MS = 15 * 1000;
const OPTIONS = { enableHighAccuracy: true, maximumAge: 60 * 1000, timeout: 20 * 1000 };

/** none (no geolocation) | insecure (http) | prompt | granted | denied */
export const geo = { state: "none" };

let lastSent = 0;
let busy = false;

/** Whether this device stands for somebody who is not on the home Wi-Fi right now. */
export function outside() {
  const me = store.viewer.person;
  if (!me || store.link !== "open") return false;
  const reading = store.presence.people[me];
  return !!reading && !reading.via.startsWith("wifi");
}

/** Whether this device said yes once: the browser keeps the permission, or this page remembers it. */
// Permission granted for the street map alone must not opt the phone into household presence.
let mapOnly = readPref("geo") === "map";
export function prepareMapLocation() {
  if (optedIn() || readPref("geo") === "on") return;
  mapOnly = true;
  writePref("geo", "map");
}
export const optedIn = () => !mapOnly && (geo.state === "granted" || (geo.state === "prompt" && readPref("geo") === "on"));

/** Ask the browser where the phone is and tell Atalaya (the first time, the browser asks the person). */
export function shareLocation() {
  if (busy || geo.state === "none" || geo.state === "insecure") return;
  busy = true;
  navigator.geolocation.getCurrentPosition(
    (position) => {
      busy = false;
      lastSent = Date.now();
      mapOnly = false;
      writePref("geo", "on");
      if (geo.state !== "granted") {
        geo.state = "granted";
        refresh();
      }
      const { latitude, longitude, accuracy } = position.coords;
      const age = Math.min(3600, Math.max(0, (Date.now() - position.timestamp) / 1000));
      request("location", { latitude, longitude, accuracy: Number.isFinite(accuracy) ? accuracy : null, age }).catch(() => {});
    },
    (error) => {
      busy = false;
      lastSent = Date.now(); // no position now (no signal, a timeout): try again on the next round
      if (error.code === error.PERMISSION_DENIED) {
        writePref("geo", null);
        geo.state = "denied";
        refresh();
      }
    },
    OPTIONS,
  );
}

function tick() {
  if (document.visibilityState !== "visible" || !optedIn() || !store.viewer.person || store.link !== "open") return;
  if (Date.now() - lastSent >= EVERY_MS) shareLocation();
}

export async function startLocation() {
  if (!("geolocation" in navigator)) return;
  if (!window.isSecureContext) {
    geo.state = "insecure";
    return;
  }
  geo.state = "prompt";
  try {
    const status = await navigator.permissions.query({ name: "geolocation" });
    geo.state = status.state;
    status.onchange = () => {
      geo.state = status.state;
      refresh();
      tick();
    };
  } catch {
    /* no Permissions API: "prompt", and the remembered opt-in decides */
  }
  refresh();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && Date.now() - lastSent > 30 * 1000) lastSent = 0; // looked at again: now
    tick();
  });
  setInterval(tick, TICK_MS);
  setTimeout(tick, 2000); // once the first snapshot has said who this is
}
