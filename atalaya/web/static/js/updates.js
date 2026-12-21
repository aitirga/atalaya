// The home network may be HTTP. On HTTPS the worker stages the complete
// offline release before taking over, on HTTP the server identifies the page.
export function watchUpdates(editing) {
  const workers = navigator.serviceWorker;
  const build = document.querySelector('meta[name="app-build"]')?.content;
  let controller = workers?.controller, registration, timer;
  let checking = false, pending = false, reloading = false;

  function apply() {
    clearTimeout(timer);
    if (!pending || reloading || document.hidden || !navigator.onLine) return;
    if (editing()) {
      // A controller change fires only once, even when a form is still open.
      timer = setTimeout(apply, 1000);
      return;
    }
    reloading = true;
    location.reload();
  }
  function changed() {
    const next = workers?.controller;
    if (controller && next && next !== controller) pending = true;
    controller = next;
    apply();
  }
  async function check() {
    changed();
    if (checking || reloading || document.hidden || !navigator.onLine) return;
    checking = true;
    try {
      if (workers) {
        try {
          registration ??= await workers.register("./sw.js", { updateViaCache: "none" });
          if (!registration.installing) await registration.update();
          return;
        } catch {
          // Some browsers expose the API but disallow registration.
          if (workers.controller) return;
        }
      }
      if (build) {
        const response = await fetch("./", { method: "HEAD", cache: "no-store", signal: AbortSignal.timeout(5000) });
        const latest = response.headers.get("X-App-Build");
        if (response.ok && latest && latest !== build) {
          pending = true;
          apply();
        }
      }
    } catch {
      // Keep using the last working page. A failed check is retried on reconnect.
    } finally {
      checking = false;
    }
  }
  workers?.addEventListener("controllerchange", changed);
  document.addEventListener("visibilitychange", check);
  addEventListener("pageshow", event => { if (event.persisted) check(); });
  addEventListener("online", check);
  check();
}
