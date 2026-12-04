// Atalaya's service worker: the page's own files kept on the device, so it opens without a
// connection (the shopping list works there, see outbox.js) and opens fast with one.
//
// The server writes BUILD and FILES when it serves this file (app.py). BUILD changes with any of
// the page's files, which makes the browser install this worker again and fetch them all; the old
// copies go when the new worker takes over, and the open pages load again (main.js).
// Nothing of the house is kept here: the API and the WebSocket always go to the server.

const BUILD = "__BUILD__";
const FILES = __FILES__;
const CACHE = `atalaya-${BUILD}`;
const PAGE = "./";
const PAGE_WAIT_MS = 4000; // with bad coverage, the kept page is better than a long blank one

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(FILES.map((file) => new Request(file, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name.startsWith("atalaya-") && name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

/** The page itself: from the server when it answers in time (it may say the device is not let in), else the kept one. */
async function page(request) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(request, { signal: AbortSignal.timeout(PAGE_WAIT_MS) });
    if (response.status < 500) return response;
  } catch {
    // no network, or too slow
  }
  return (await cache.match(PAGE)) || Response.error();
}

/** A file of the page: the kept one, which belongs to this build; the server's when it is not kept. */
async function asset(request) {
  const cache = await caches.open(CACHE);
  return (await cache.match(request)) || fetch(request);
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const path = url.pathname.slice(new URL(self.registration.scope).pathname.length);
  if (request.mode === "navigate" && path === "") event.respondWith(page(request));
  else if (path.startsWith("static/")) event.respondWith(asset(request));
});
