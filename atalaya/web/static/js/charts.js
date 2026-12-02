// Readings over time: smooth lines over the whole window, up to now, with a crosshair to read them.
// Behind them, grey bars can show how hard the heating worked: one bar per slice of time, side by side,
// as dark as the heating was strong.

import { html, useEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { clock, num, weekday } from "./i18n.js";
import { request, useStore } from "./store.js";

const REFRESH_MS = 2 * 60 * 1000;
const BATCH_MS = 30;
const BATCH_SIZE = 16;
const cache = new Map(); // "id|hours" -> { at, points }
const queued = new Map();
let batchTimer = null;

function flush() {
  batchTimer = null;
  const jobs = [...queued.entries()];
  queued.clear();
  const byHours = new Map();
  for (const [key, job] of jobs) {
    if (!byHours.has(job.hours)) byHours.set(job.hours, []);
    byHours.get(job.hours).push([key, job]);
  }
  for (const [hours, group] of byHours) {
    for (let i = 0; i < group.length; i += BATCH_SIZE) {
      const chunk = group.slice(i, i + BATCH_SIZE);
      request("history", { entity_ids: chunk.map(([, job]) => job.id), hours })
        .then((data) => {
          for (const [key, job] of chunk) {
            const points = data[job.id] || [];
            cache.set(key, { at: Date.now(), points });
            job.resolve(points);
          }
        })
        .catch((error) => chunk.forEach(([, job]) => job.reject(error)));
    }
  }
}

function load(id, hours) {
  const key = `${id}|${hours}`;
  const fresh = cache.get(key);
  if (fresh && Date.now() - fresh.at < REFRESH_MS - 5000) return Promise.resolve(fresh.points);
  const existing = queued.get(key);
  if (existing) return existing.promise;
  const job = { id, hours };
  job.promise = new Promise((resolve, reject) => Object.assign(job, { resolve, reject }));
  queued.set(key, job);
  if (!batchTimer) batchTimer = setTimeout(flush, BATCH_MS);
  return job.promise;
}

/** { id: [[epochSeconds, value], …] | null } for several entities, refreshed every couple of minutes. */
export function useHistories(ids, hours = 24) {
  const { link } = useStore();
  const key = ids.join(",");
  const initial = () => Object.fromEntries(ids.map((id) => [id, cache.get(`${id}|${hours}`)?.points || null]));
  const [data, setData] = useState(initial);
  useEffect(() => {
    setData(initial());
    if (!ids.length || link !== "open") return undefined;
    let alive = true;
    const run = () =>
      ids.forEach((id) =>
        load(id, hours).then(
          (points) => alive && setData((current) => ({ ...current, [id]: points })),
          () => {},
        ),
      );
    run();
    const timer = setInterval(run, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [key, hours, link]);
  return data;
}

// ---- the heating ------------------------------------------------------------

const heatingCache = new Map(); // hours -> { at, heaters }

/** Each heater's work over the last hours: [{ entity, name, method, segments: [[from, to, level]] }]. */
export function useHeating(hours = 24, enabled = true) {
  const { link } = useStore();
  const [heaters, setHeaters] = useState(() => heatingCache.get(hours)?.heaters || []);
  useEffect(() => {
    setHeaters(heatingCache.get(hours)?.heaters || []);
    if (!enabled || link !== "open") return undefined;
    let alive = true;
    const run = () => {
      const cached = heatingCache.get(hours);
      if (cached && Date.now() - cached.at < REFRESH_MS - 5000) return setHeaters(cached.heaters);
      fetch(`api/heating?hours=${hours}`)
        .then((response) => (response.ok ? response.json() : null))
        .then((payload) => {
          if (!payload?.ok) return;
          heatingCache.set(hours, { at: Date.now(), heaters: payload.heaters });
          if (alive) setHeaters(payload.heaters);
        })
        .catch(() => {});
    };
    run();
    const timer = setInterval(run, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [hours, enabled, link]);
  return heaters;
}

const BAND_OPACITY = 0.34; // a bar of the heating flat out: dark enough to see, light enough to read the lines over

/** The heating's level in each slice of [start, end]: the average over the slice, 0 when it rested. */
function bandBins(segments, start, end, size) {
  const bins = [];
  for (let from = start; from < end; from += size) {
    const to = Math.min(end, from + size);
    let work = 0;
    for (const [since, until, level] of segments) {
      const overlap = Math.min(until, to) - Math.max(since, from);
      if (overlap > 0) work += overlap * level;
    }
    bins.push([from, to, work / (to - from)]);
  }
  return bins;
}

// ---- geometry ---------------------------------------------------------------

/** A smooth path through the points that never overshoots them (monotone cubic, Fritsch–Carlson). */
function smoothPath(points) {
  const n = points.length;
  const f = (value) => value.toFixed(1);
  if (n === 0) return "";
  if (n === 1) return `M${f(points[0][0])} ${f(points[0][1])}h0.01`;
  if (n === 2) return `M${f(points[0][0])} ${f(points[0][1])}L${f(points[1][0])} ${f(points[1][1])}`;
  const dx = [];
  const slope = [];
  for (let i = 0; i < n - 1; i += 1) {
    dx.push(points[i + 1][0] - points[i][0] || 1e-6);
    slope.push((points[i + 1][1] - points[i][1]) / dx[i]);
  }
  const tangent = [slope[0]];
  for (let i = 1; i < n - 1; i += 1) tangent.push(slope[i - 1] * slope[i] <= 0 ? 0 : (slope[i - 1] + slope[i]) / 2);
  tangent.push(slope[n - 2]);
  for (let i = 0; i < n - 1; i += 1) {
    if (slope[i] === 0) {
      tangent[i] = 0;
      tangent[i + 1] = 0;
      continue;
    }
    const a = tangent[i] / slope[i];
    const b = tangent[i + 1] / slope[i];
    const length = a * a + b * b;
    if (length > 9) {
      const k = 3 / Math.sqrt(length);
      tangent[i] = k * a * slope[i];
      tangent[i + 1] = k * b * slope[i];
    }
  }
  let path = `M${f(points[0][0])} ${f(points[0][1])}`;
  for (let i = 0; i < n - 1; i += 1) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    const third = dx[i] / 3;
    path += `C${f(x0 + third)} ${f(y0 + tangent[i] * third)} ${f(x1 - third)} ${f(y1 - tangent[i + 1] * third)} ${f(x1)} ${f(y1)}`;
  }
  return path;
}

/** Split a series where readings stop for a while, so a gap shows as a gap. */
function runs(points, maxGap) {
  const out = [];
  let current = [];
  for (const point of points) {
    if (current.length && point[0] - current[current.length - 1][0] > maxGap) {
      out.push(current);
      current = [];
    }
    current.push(point);
  }
  if (current.length) out.push(current);
  return out;
}

function niceStep(span, count) {
  const raw = span / Math.max(1, count);
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * power).find((step) => step >= raw) || raw;
}

function timeTicks(start, end, hours) {
  const ticks = [];
  const first = new Date(start * 1000);
  if (hours > 48) {
    first.setHours(24, 0, 0, 0);
    for (let when = first.getTime() / 1000; when < end - 3 * 3600; when += 86400) {
      ticks.push([when + 43200, weekday(new Date((when + 43200) * 1000).toISOString())]);
    }
    return ticks;
  }
  const every = hours > 24 ? 12 : 6;
  first.setMinutes(0, 0, 0);
  first.setHours(Math.ceil((first.getHours() + 1) / every) * every);
  for (let when = first.getTime() / 1000; when < end - 1800; when += every * 3600) ticks.push([when, clock(when)]);
  return ticks;
}

const MARGIN = { top: 12, right: 14, bottom: 26, left: 40 };

/**
 * A chart of one or more series over [now - hours, now].
 * series: [{ key, name, color, points, dashed, live }], where live is the reading right now.
 */
export function TimeChart({ series, bands = [], hours = 24, height = 200, unit = "°", digits = 1, area = false, label = "" }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState(null);

  useEffect(() => {
    if (!box.current) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const end = Math.floor(Date.now() / 60000) * 60;
  const start = end - hours * 3600;
  const drawn = series
    .filter((item) => item.points)
    .map((item) => {
      const points = item.points.filter(([when]) => when >= start - 1800);
      const last = points[points.length - 1];
      if (item.live != null && (!last || end - last[0] > 90)) points.push([end, item.live]);
      return { ...item, points };
    })
    .filter((item) => item.points.length);
  const waiting = series.some((item) => !item.points);

  let body = null;
  if (drawn.length && width > 80) {
    const values = drawn.flatMap((item) => item.points.map(([, value]) => value));
    let low = Math.min(...values);
    let high = Math.max(...values);
    const pad = Math.max((high - low) * 0.1, unit === "%" ? 2 : 0.4);
    const step = niceStep(high - low + 2 * pad, height > 160 ? 4 : 3);
    low = Math.floor((low - pad) / step) * step;
    high = Math.ceil((high + pad) / step) * step;
    const plotW = width - MARGIN.left - MARGIN.right;
    const plotH = height - MARGIN.top - MARGIN.bottom;
    const x = (when) => MARGIN.left + ((when - start) / (end - start)) * plotW;
    const y = (value) => MARGIN.top + (1 - (value - low) / (high - low || 1)) * plotH;
    const base = MARGIN.top + plotH;
    const ticks = [];
    for (let tick = low; tick <= high + step / 2; tick += step) ticks.push(tick);
    const gap = (hours > 48 ? 3 : 0.75) * 3600;

    const lines = drawn.map((item) => {
      const pieces = runs(item.points, gap).map((run) => run.map(([when, value]) => [x(when), y(value)]));
      return { ...item, pieces, paths: pieces.map(smoothPath) };
    });

    const at = hover == null ? null : start + ((hover - MARGIN.left) / plotW) * (end - start);
    const readings =
      at == null
        ? []
        : drawn
            .map((item) => {
              let nearest = null;
              for (const point of item.points) if (!nearest || Math.abs(point[0] - at) < Math.abs(nearest[0] - at)) nearest = point;
              return nearest && Math.abs(nearest[0] - at) <= gap ? { ...item, point: nearest } : null;
            })
            .filter(Boolean)
            .sort((a, b) => b.point[1] - a.point[1]);

    const track = (event) => {
      const rect = event.currentTarget.getBoundingClientRect();
      setHover(Math.min(MARGIN.left + plotW, Math.max(MARGIN.left, event.clientX - rect.left)));
    };
    const slice = hours > 48 ? 3600 : 600;
    const shaded = bands.map((band) => ({ ...band, bins: bandBins(band.segments || [], start, end, slice) }));
    const heat =
      at == null
        ? []
        : shaded
            .map((band) => ({ ...band, level: band.bins.find(([from, to]) => from <= at && at < to)?.[2] || 0 }))
            .filter((band) => band.level > 0.005);
    const gradient = `fill-${label}`.replace(/[^\w-]/g, "");
    const single = area && lines.length === 1 ? lines[0] : null;

    body = html`<svg
        width=${width}
        height=${height}
        role="img"
        aria-label=${`${label}: ${num(Math.min(...values), digits)}${unit} – ${num(Math.max(...values), digits)}${unit}`}
        onPointerMove=${track}
        onPointerDown=${track}
        onPointerLeave=${() => setHover(null)}
      >
        ${shaded.length > 0 &&
        html`<defs>
          ${shaded.map(
            (band, i) => html`<linearGradient id=${`${gradient}-heat-${i}`} gradientUnits="userSpaceOnUse" x1=${MARGIN.left} x2=${MARGIN.left + plotW} y1="0" y2="0">
              ${band.bins.flatMap(([from, to, level]) => {
                const style = `stop-color:var(--text-2);stop-opacity:${(level * BAND_OPACITY).toFixed(3)}`;
                return [
                  html`<stop offset=${((x(from) - MARGIN.left) / plotW).toFixed(5)} style=${style} />`,
                  html`<stop offset=${((x(to) - MARGIN.left) / plotW).toFixed(5)} style=${style} />`,
                ];
              })}
            </linearGradient>`,
          )}
        </defs>`}
        ${single &&
        html`<defs>
          <linearGradient id=${gradient} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" style=${`stop-color:${single.color};stop-opacity:0.26`} />
            <stop offset="1" style=${`stop-color:${single.color};stop-opacity:0`} />
          </linearGradient>
        </defs>`}
        ${shaded.map(
          // One strip per heater whose colour changes slice by slice: the bars touch without a seam.
          (band, i) =>
            band.bins.some(([, , level]) => level > 0.005) &&
            html`<rect class="band" aria-hidden="true" x=${MARGIN.left} y=${MARGIN.top} width=${plotW} height=${plotH} fill=${`url(#${gradient}-heat-${i})`} />`,
        )}
        ${ticks.map(
          (tick) => html`<g>
            <line class="grid" x1=${MARGIN.left} x2=${width - MARGIN.right} y1=${y(tick)} y2=${y(tick)} />
            <text class="axis" x=${MARGIN.left - 8} y=${y(tick) + 4} text-anchor="end">${num(tick, step < 1 ? 1 : 0)}${unit}</text>
          </g>`,
        )}
        ${timeTicks(start, end, hours).map(([when, text]) => html`<text class="axis" x=${x(when)} y=${height - 6} text-anchor="middle">${text}</text>`)}
        ${single &&
        single.pieces.map(
          (piece, i) =>
            piece.length > 1 &&
            html`<path
              class="area"
              fill=${`url(#${gradient})`}
              d=${`${single.paths[i]}L${piece[piece.length - 1][0].toFixed(1)} ${base}L${piece[0][0].toFixed(1)} ${base}Z`}
            />`,
        )}
        ${lines.map((line) => line.paths.map((d) => html`<path class=${`line${line.dashed ? " dashed" : ""}`} d=${d} style=${`stroke:${line.color}`} />`))}
        ${lines.map((line) => {
          const last = line.pieces[line.pieces.length - 1];
          const [px, py] = last[last.length - 1];
          return html`<circle class="now" cx=${px} cy=${py} r="3.5" style=${`fill:${line.color}`} />`;
        })}
        ${hover != null &&
        html`<g>
          <line class="cross" x1=${hover} x2=${hover} y1=${MARGIN.top} y2=${base} />
          ${readings.map((item) => html`<circle class="marker" cx=${x(item.point[0])} cy=${y(item.point[1])} r="4.5" style=${`fill:${item.color}`} />`)}
        </g>`}
      </svg>
      ${hover != null &&
      (readings.length > 0 || heat.length > 0) &&
      html`<div class=${`tip${hover > width / 2 ? " left" : ""}`} style=${`left:${hover}px`}>
        <div class="tip-time">${hours > 48 ? `${weekday(new Date(at * 1000).toISOString())} ` : ""}${clock(at)}</div>
        ${readings.map(
          (item) => html`<div class="tip-row">
            <i style=${`background:${item.color}`}></i><span>${item.name}</span><b>${num(item.point[1], digits)}${unit}</b>
          </div>`,
        )}
        ${heat.map(
          (band) => html`<div class="tip-row heat">
            <i style=${`opacity:${Math.max(0.25, band.level).toFixed(2)}`}></i><span>${band.name}</span><b>${num(band.level * 100)} %</b>
          </div>`,
        )}
      </div>`}`;
  }

  return html`<div class=${`chart${waiting && !body ? " waiting" : ""}`} ref=${box} style=${`height:${height}px`}>${body}</div>`;
}

/** One reading over the last day. */
export function LineChart({ id, title, height = 120, color = "var(--accent)", live, bands = [], hours = 24 }) {
  const ids = useMemo(() => (id ? [id] : []), [id]);
  const data = useHistories(ids, hours);
  return html`<div>
    ${title && html`<div class="chart-title">${title}</div>`}
    <${TimeChart} label=${id} height=${height} hours=${hours} area bands=${bands} series=${[{ key: id, name: title || id, color, points: data[id], live }]} />
  </div>`;
}
