// What is new, as soon as it is: a question left open on the server, which answers when there is something
// (songs/live.py) or after a while, to be asked again. For the page of the QR, the big screen and whoever leads.

import { useEffect, useRef, useState } from "../vendor/preact-htm.js";

const PATIENCE_MS = 45_000; // longer than the server ever keeps a question
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function call(path, body, signal) {
  const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), cache: "no-store", signal });
  if (response.status === 410) return { closed: true };
  if (!response.ok) throw Object.assign(new Error((await response.text().catch(() => "")).slice(0, 160)), { status: response.status });
  return response.json();
}

/** Tell `onNews` of every answer while the page is in sight. `body()` is what is asked each time, with what was `seen`. */
export function listen(path, body, onNews) {
  let alive = true;
  let asking = null;
  const run = async () => {
    while (alive && !document.hidden) {
      const mine = new AbortController();
      asking = mine;
      const late = setTimeout(() => mine.abort(), PATIENCE_MS);
      try {
        const answer = await call(path, body(), mine.signal);
        if (alive && asking === mine) onNews(answer);
        if (answer.closed) await pause(20_000);
      } catch (error) {
        if (!alive || asking !== mine) return;
        await pause(error.status === 429 || error.status === 503 ? 8000 : 2500);
      } finally {
        clearTimeout(late);
      }
      if (asking !== mine) return; // another round began meanwhile
    }
  };
  const again = () => {
    asking?.abort();
    asking = null;
    if (!document.hidden) run();
  };
  document.addEventListener("visibilitychange", again);
  addEventListener("online", again);
  run();
  return () => {
    alive = false;
    asking?.abort();
    document.removeEventListener("visibilitychange", again);
    removeEventListener("online", again);
  };
}

/**
 * The book and what is sung now. `book` and `news` are the server's two addresses; `who()` what they are asked with.
 * Songs already here stay when the signal goes: a weak one must not stop the singing.
 */
export function useBook({ book: path, news, who }) {
  const [state, setState] = useState({ book: null, live: null, problem: "" });
  const seen = useRef({ seen: "", mark: "" });
  const [round, setRound] = useState(0); // the link in the address changed
  const again = useRef(() => {});
  useEffect(() => {
    let alive = true;
    let later = 0;
    const take = ({ live, seen: at, mark, ok, build, ...book }) => {
      seen.current = { seen: at, mark };
      heed({ build });
      setState({ book, live, problem: "" });
    };
    again.current = take;
    const load = async () => {
      try {
        const answer = await call(path, who());
        if (!alive) return;
        if (answer.closed) return setState({ book: null, live: null, problem: "closed" });
        take(answer);
      } catch {
        if (alive) setState((now) => (now.book ? now : { ...now, problem: "offline" }));
      }
    };
    const onNews = (answer) => {
      if (answer.closed) return load();
      seen.current.seen = answer.seen;
      heed(answer);
      setState((now) => (now.book ? { ...now, live: answer.live } : now));
      if (answer.mark === seen.current.mark || later) return;
      // A song was put right, or the link's book came back: not every phone at the same instant.
      later = setTimeout(() => { later = 0; load(); }, 400 + Math.random() * 2000);
    };
    let stop = () => {};
    load().then(() => { if (alive) stop = listen(news, () => ({ ...who(), seen: seen.current.seen }), onNews); });
    const moved = () => setRound((n) => n + 1);
    addEventListener("hashchange", moved);
    return () => {
      alive = false;
      clearTimeout(later);
      stop();
      removeEventListener("hashchange", moved);
    };
  }, [round]);
  return [state, (live) => setState((now) => ({ ...now, live })), (answer) => again.current(answer)];
}

const BUILD = document.querySelector('meta[name="songbook-build"]')?.content;
let newer = null; // the version the server has, if it is not this one

/** This page may be open for a whole evening: the server says its version in every answer. */
const heed = ({ build }) => { newer = BUILD && build && build !== BUILD ? build : null; };

/** Open the new version when nothing is lost with it: `calm` says so, and it is looked at each time one of the
 * `moments` changes and when the page comes back in sight. What this reader has chosen is kept on the phone. */
export function useFresh(calm, moments) {
  const now = useRef(calm);
  now.current = calm;
  useEffect(() => {
    const look = () => {
      if (!newer || document.hidden || !now.current) return;
      try {
        if (sessionStorage.getItem("cancionero.build") === newer) return; // tried already: never in a circle
        sessionStorage.setItem("cancionero.build", newer);
      } catch {
        return;
      }
      location.reload();
    };
    look();
    document.addEventListener("visibilitychange", look);
    return () => document.removeEventListener("visibilitychange", look);
  }, moments);
}

/** The screen stays on, where the browser allows it. */
export function useAwake(on = true) {
  useEffect(() => {
    if (!on || !navigator.wakeLock) return;
    let lock = null;
    let alive = true;
    const ask = () => document.hidden || navigator.wakeLock.request("screen").then((got) => (alive ? (lock = got) : got.release()), () => {});
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => {
      alive = false;
      document.removeEventListener("visibilitychange", ask);
      lock?.release().catch(() => {});
    };
  }, [on]);
}
