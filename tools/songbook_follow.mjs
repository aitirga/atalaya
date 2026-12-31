// How well the sheet follows an invented pianist (songbook_player.mjs), by parts: the share of the time that the part
// shown is the one played. node tools/songbook_follow.mjs [songs.json] [every]
import { readFileSync } from "node:fs";
import { unfolded } from "../atalaya/web/static/songbook/model.js";
import { Follower, HOP, scoreOf } from "../atalaya/web/static/js/songs-ear.js";
import { Keys } from "../atalaya/web/static/js/songs-keys.js";
import { play } from "./songbook_player.mjs";
const { Place } = await import("../atalaya/web/static/js/songs-place.js").catch((e) => { if (process.env.DEBUG) console.error(e); return {}; });

const [path = "", every = "4"] = process.argv.slice(2);
const songs = JSON.parse(readFileSync(path, "utf8")).songs;
const HOWS = (process.env.HOWS || "through,party,rehearse").split(",");
const KNOBS = JSON.parse(process.env.KNOBS || "{}");
const mean = (list) => list.reduce((sum, one) => sum + one, 0) / list.length;
const low = (list) => list.slice().sort((a, b) => a - b)[Math.floor(list.length * 0.1)];

function follow(make, song, show) {
  const score = scoreOf(song), { sections } = unfolded(song);
  const alike = sections.map((section) => JSON.stringify(section.lines.map((line) => line.chords.map((one) => one.name))));
  const one = make(score, song);
  const keys = new Keys();
  let k = 0, seg = 0, all = 0, right = 0, like = 0, near = 0, changes = 0, shown = null, since = 0, late = [], was = null, exact = 0;
  const lineIndex = (s, l) => score.lines.findIndex((line) => line.section === s && line.line === l);
  for (let t = HOP; t < show.total; t += HOP) {
    while (k < show.keys.length && show.keys[k][0] <= t) { const [at, ...data] = show.keys[k++]; const hit = keys.play(data, at); if (hit) one.strike?.(hit); }
    const at = one.hear(keys.look(t), t);
    while (seg < show.truth.length - 1 && show.truth[seg + 1].t <= t) seg++;
    const real = show.truth[seg];
    if (t < show.truth[0].t || real.quiet) continue;
    const section = at.section;
    if (section !== shown) { changes++; shown = section; }
    all++;
    if (was !== real.s) { was = real.s; since = t; }
    if (section === real.s) { right++; if (since) { late.push(t - since); since = 0; } }
    like += alike[section] === alike[real.s];
    if (real.l != null) exact += section === real.s && at.line === real.l;
    if (real.l != null) near += Math.abs(lineIndex(section, at.line) - lineIndex(real.s, real.l)) <= 1;
  }
  return { right: right / all, like: like / all, near: near / all, exact: exact / all, changes: changes / (show.total / 60), late: late.length ? mean(late) : 9 };
}

const old = (score, song) => {
  const follower = new Follower(score);
  return { hear: (look) => { const at = follower.hear(look); const line = score.lines.find((one) => at.units < one.to) || score.lines.at(-1);
    const first = score.lines.find((one) => one.from >= score.starts[at.part] - 1e-6); return { section: first.section, line: line.section === first.section ? line.line : 0 }; } };
};
const fresh = Place && ((score, song) => new Place(song, { knobs: KNOBS, keyed: true }));
for (const how of HOWS) for (const [name, make] of [["antes", process.env.NEW ? null : old], ["ahora", process.env.OLD ? null : fresh]]) {
  if (!make) continue;
  const out = [];
  const start = performance.now();
  songs.forEach((song, i) => {
    if (i % Number(every) !== Number(process.env.OFFSET || 0) || !scoreOf(song)) return;
    for (const seed of (process.env.SEEDS || "1,2").split(",").map(Number)) out.push({ title: song.title, ...follow(make, song, play(song, { how, seed: 100 * i + seed, wrong: Number(process.env.WRONG || 0.03), rich: Number(process.env.RICH || 0) })) });
  });
  const pct = (key) => `${(100 * mean(out.map((one) => one[key]))).toFixed(0)} % (p10 ${(100 * low(out.map((one) => one[key]))).toFixed(0)})`;
  console.log(how.padEnd(9), name, `n=${out.length}`, "bloque", pct("right"), "| igual", pct("like"), "| línea ±1", pct("near"), "| línea", pct("exact"), "| cambios/min", mean(out.map((one) => one.changes)).toFixed(1), "| tarda", mean(out.map((one) => one.late)).toFixed(1), "s |", ((performance.now() - start) / 1000).toFixed(0), "s");
  if (process.env.WORST) out.sort((a, b) => a.like - b.like).slice(0, +process.env.WORST).forEach((one) => console.log("   ", one.title.slice(0, 30).padEnd(31), (100 * one.right).toFixed(0), (100 * one.like).toFixed(0), (100 * one.near).toFixed(0)));
}
