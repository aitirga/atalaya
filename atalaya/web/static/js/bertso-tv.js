// The TV's page of a whole bertso session (static/bertso.html): ?s=<session> and #t=<seconds>. The session's
// clips (/api/bertso/session) play back to back in one <video>, straight from bertsoa.eus's video host. A new
// moment comes as a new #t (pc.py's seek_to): the page goes there without loading again, whichever clip it is.

import { locate } from "./bertso.js";

const video = document.getElementById("video");
const note = document.getElementById("note");
const slug = new URLSearchParams(location.search).get("s") || "";
let clips = [];
let index = -1;

const momentOf = () => Number(/(?:^|&)t=(\d+)/.exec(location.hash.slice(1))?.[1] || 0);

/** Clip `to` from `offset` seconds; the same clip only moves. */
function play(to, offset) {
  if (to !== index) {
    index = to;
    video.src = clips[to].src;
    video.addEventListener("loadedmetadata", () => {
      video.currentTime = offset;
      video.play().catch(() => {});
    }, { once: true });
    return;
  }
  video.currentTime = offset;
  video.play().catch(() => {});
}

const go = () => {
  const where = locate(clips, momentOf());
  play(where.index, where.offset);
};

video.addEventListener("ended", () => {
  if (index + 1 < clips.length) play(index + 1, 0);
});
addEventListener("hashchange", go);

fetch(new URL(`../api/bertso/session?s=${encodeURIComponent(slug)}`, location.href), { cache: "no-store" })
  .then((answer) => (answer.ok ? answer.json() : Promise.reject(new Error(String(answer.status)))))
  .then((session) => {
    clips = session.clips || [];
    document.title = `${session.title} · Atalaya`;
    if (clips.length) go();
  })
  .catch(() => {
    note.textContent = "Ezin izan da saioa kargatu · No se pudo cargar el saio";
    note.hidden = false;
  });
