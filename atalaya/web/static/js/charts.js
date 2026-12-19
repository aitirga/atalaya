// Readings over a window of time (a day, a week), smooth lines up to now, with a crosshair to read them.
// Behind them, grey bars can show the heating: side by side without a gap, in tado's three strengths
// (low, medium, high), each darker than the one before.

import { html, useEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { clock, num, t, weekday } from "./i18n.js";
import { request, useStore } from "./store.js";

const REFRESH_MS = 60 * 1000; // the readings are kept in five-minute slots, and today's heating a minute behind
const BATCH_MS = 30;
const BATCH_SIZE = 16;
const cache = new Map(); // "id|start|end" -> { at, points }
const queued = new Map();
let batchTimer = null;

function flush() {
  batchTimer = null;
  const jobs = [...queued.entries()];
  queued.clear();
  const byWindow = new Map();
  for (const [key, job] of jobs) {
    const span = `${job.start}|${job.end}`;
    if (!byWindow.has(span)) byWindow.set(span, []);
    byWindow.get(span).push([key, job]);
  }
  for (const group of byWindow.values()) {
    const { start, end } = group[0][1];
    for (let i = 0; i < group.length; i += BATCH_SIZE) {
      const chunk = group.slice(i, i + BATCH_SIZE);
      request("history", { entity_ids: chunk.map(([, job]) => job.id), start, end })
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

/** Whether a window reaches the present: only then do its readings change. */
const live = (end) => end * 1000 > Date.now() - 5 * 60 * 1000;

function load(id, start, end) {
  const key = `${id}|${start}|${end}`;
  const fresh = cache.get(key);
  if (fresh && (!live(end) || Date.now() - fresh.at < REFRESH_MS - 5000)) return Promise.resolve(fresh.points);
  const existing = queued.get(key);
  if (existing) return existing.promise;
  const job = { id, start, end };
  job.promise = new Promise((resolve, reject) => Object.assign(job, { resolve, reject }));
  queued.set(key, job);
  if (!batchTimer) batchTimer = setTimeout(flush, BATCH_MS);
  return job.promise;
}

/** { id: [[epochSeconds, value], …] | null } for several entities over [start, end], kept fresh while it reaches now. */
export function useHistories(ids, start, end) {
  const { link } = useStore();
  const key = ids.join(",");
  const initial = () => Object.fromEntries(ids.map((id) => [id, cache.get(`${id}|${start}|${end}`)?.points || null]));
  const [data, setData] = useState(initial);
  useEffect(() => {
    setData(initial());
    if (!ids.length || link !== "open") return undefined;
    let alive = true;
    const run = () =>
      ids.forEach((id) =>
        load(id, start, end).then(
          (points) => alive && setData((current) => ({ ...current, [id]: points })),
          () => {},
        ),
      );
    run();
    const timer = live(end) ? setInterval(run, REFRESH_MS) : null;
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [key, start, end, link]);
  return data;
}

// ---- the heating ------------------------------------------------------------

const heatingCache = new Map(); // "start|end" -> { at, heaters, tado }
const NO_HEATING = { heaters: [], tado: null };

export function forgetHeating() {
  heatingCache.clear();
}

/**
 * Each heater's work over [start, end]: { heaters: [{ entity, name, method, segments: [[from, to, level]] }], tado },
 * level being 0.33, 0.67 or 1 (low, medium, high), and tado whether the owner's tado account is linked.
 */
export function useHeating(start, end, enabled = true, version = 0) {
  const { link } = useStore();
  const key = `${start}|${end}`;
  const [answer, setAnswer] = useState(() => heatingCache.get(key) || NO_HEATING);
  useEffect(() => {
    setAnswer(heatingCache.get(key) || NO_HEATING);
    if (!enabled || link !== "open") return undefined;
    let alive = true;
    const run = () => {
      const cached = heatingCache.get(key);
      if (cached && (!live(end) || Date.now() - cached.at < REFRESH_MS - 5000)) return setAnswer(cached);
      fetch(`api/heating?start=${start}&end=${end}`)
        .then((response) => (response.ok ? response.json() : null))
        .then((payload) => {
          if (!payload?.ok) return;
          const fresh = { at: Date.now(), heaters: payload.heaters, tado: payload.tado };
          heatingCache.set(key, fresh);
          if (alive) setAnswer(fresh);
        })
        .catch(() => {});
    };
    run();
    const timer = live(end) ? setInterval(run, REFRESH_MS) : null;
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [key, enabled, link, version]);
  return answer;
}

// tado's app shows its three strengths in three greys: these are as dark as its, over the chart's lines.
const STRENGTHS = [
  [0.84, "heat.high", 0.36],
  [0.5, "heat.medium", 0.22],
  [0, "heat.low", 0.11],
];

const strength = (level) => STRENGTHS.find(([least]) => level > least) || STRENGTHS[STRENGTHS.length - 1];

/** "Alta", "Media" or "Baja" for a level (0.33, 0.67, 1). */
export const strengthName = (level) => strength(level)[1];
const strengthOpacity = (level) => (level > 0 ? strength(level)[2] : 0);

/** The level at a moment, 0 when it rested. */
export function levelAt(segments, when) {
  for (const [from, to, level] of segments || []) if (from <= when && when < to) return level;
  return 0;
}

/** Hours the heating worked over the segments. */
export const heatingHours = (segments) => (segments || []).reduce((sum, [from, to]) => sum + (to - from) / 3600, 0);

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

function timeTicks(start, end, width) {
  const ticks = [];
  const first = new Date(start * 1000);
  if (end - start > 48 * 3600) {
    for (const day = new Date(first); day.getTime() / 1000 < end - 3 * 3600; day.setDate(day.getDate() + 1)) {
      const noon = new Date(day);
      noon.setHours(12, 0, 0, 0);
      ticks.push([noon.getTime() / 1000, weekday(noon.toISOString())]);
    }
    return ticks;
  }
  const every = width > 560 ? 3 : 6;
  first.setMinutes(0, 0, 0);
  first.setHours(Math.ceil((first.getHours() + 1) / every) * every);
  for (let when = first.getTime() / 1000; when < end - 1800; when += every * 3600) ticks.push([when, clock(when)]);
  return ticks;
}

export const MARGIN = { top: 12, right: 14, bottom: 26, left: 40 };

/**
 * A chart of one or more series over [start, end] (unix seconds): a whole day, say, drawn up to now.
 * series: [{ key, name, color, points, dashed, live }], where live is the reading right now.
 */
export function TimeChart({ series, bands = [], target = null, start, end, height = 200, unit = "°", digits = 1, area = false, label = "" }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState(null);

  useEffect(() => {
    if (!box.current) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const now = Math.floor(Date.now() / 60000) * 60;
  const today = start <= now && now < end; // the window reaches the present: lines stop at now
  const long = end - start > 48 * 3600;
  const drawn = series
    .filter((item) => item.points)
    .map((item) => {
      const points = item.points.filter(([when]) => when >= start - 1800 && when <= end + 1800);
      const last = points[points.length - 1];
      if (today && item.live != null && (!last || now - last[0] > 90)) points.push([now, item.live]);
      return { ...item, points };
    })
    .filter((item) => item.points.length);
  const waiting = series.some((item) => !item.points);

  let body = null;
  if (drawn.length && width > 80) {
    const values = drawn.flatMap((item) => item.points.map(([, value]) => value));
    // The comfort target joins the scale only when the lines come near it, so it never squashes them.
    const aim = target && values.some((value) => Math.abs(value - target.value) < 4) ? target : null;
    if (aim) values.push(aim.value - (aim.margin || 0), aim.value + (aim.margin || 0));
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
    const gap = (long ? 3 : 0.75) * 3600;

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
    // Each heater is one strip whose grey changes where its strength does: hard stops, so no seams.
    const offset = (when) => Math.min(1, Math.max(0, (x(when) - MARGIN.left) / plotW)).toFixed(5);
    const shaded = bands
      .map((band) => ({
        ...band,
        stops: (band.segments || [])
          .filter(([from, to, level]) => to > start && from < end && level > 0)
          .flatMap(([from, to, level]) => {
            const opacity = strengthOpacity(level).toFixed(2);
            return [
              [offset(from), 0],
              [offset(from), opacity],
              [offset(to), opacity],
              [offset(to), 0],
            ];
          }),
      }))
      .map((band, index) => ({ ...band, index }));
    const heat = at == null ? [] : shaded.map((band) => ({ ...band, level: levelAt(band.segments, at) })).filter((band) => band.level > 0);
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
        ${shaded.some((band) => band.stops.length) &&
        html`<defs>
          ${shaded.map(
            (band) => html`<linearGradient id=${`${gradient}-heat-${band.index}`} gradientUnits="userSpaceOnUse" x1=${MARGIN.left} x2=${MARGIN.left + plotW} y1="0" y2="0">
              <stop offset="0" style="stop-color:var(--text-2);stop-opacity:0" />
              ${band.stops.map(([at, opacity]) => html`<stop offset=${at} style=${`stop-color:var(--text-2);stop-opacity:${opacity}`} />`)}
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
          (band) =>
            band.stops.length > 0 &&
            html`<rect class="band" aria-hidden="true" x=${MARGIN.left} y=${MARGIN.top} width=${plotW} height=${plotH} fill=${`url(#${gradient}-heat-${band.index})`} />`,
        )}
        ${ticks.map(
          (tick) => html`<g>
            <line class="grid" x1=${MARGIN.left} x2=${width - MARGIN.right} y1=${y(tick)} y2=${y(tick)} />
            <text class="axis" x=${MARGIN.left - 8} y=${y(tick) + 4} text-anchor="end">${num(tick, step < 1 ? 1 : 0)}${unit}</text>
          </g>`,
        )}
        ${aim &&
        html`<g class="target" aria-hidden="true">
          <rect x=${MARGIN.left} width=${plotW} y=${y(aim.value + (aim.margin || 0))} height=${Math.max(1, y(aim.value - (aim.margin || 0)) - y(aim.value + (aim.margin || 0)))} />
          <line x1=${MARGIN.left} x2=${MARGIN.left + plotW} y1=${y(aim.value)} y2=${y(aim.value)} />
        </g>`}
        ${today && html`<line class="now-line" x1=${x(now)} x2=${x(now)} y1=${MARGIN.top} y2=${base} />`}
        ${timeTicks(start, end, width).map(([when, text]) => html`<text class="axis" x=${x(when)} y=${height - 6} text-anchor="middle">${text}</text>`)}
        <defs>
          <clipPath id=${`${gradient}-plot`}>
            <rect x=${MARGIN.left - 5} y="0" width=${plotW + 10} height=${height} />
          </clipPath>
        </defs>
        <g clip-path=${`url(#${gradient}-plot)`}>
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
        ${lines.map((line) =>
          line.paths.map(
            (d) =>
              html`<path
                class=${`line${line.dashed ? " dashed" : ""}${line.dash ? " part" : ""}`}
                d=${d}
                style=${`stroke:${line.color}${line.dash ? `;stroke-dasharray:${line.dash}` : ""}`}
              />`,
          ),
        )}
        ${lines.map((line) => {
          const last = line.pieces[line.pieces.length - 1];
          const [px, py] = last[last.length - 1];
          return html`<circle class="now" cx=${px} cy=${py} r=${line.dash ? 2.5 : 3.5} style=${`fill:${line.color}`} />`;
        })}
        </g>
        ${aim &&
        html`<text class="target-label" aria-hidden="true" x=${MARGIN.left + 6} y=${y(aim.value + (aim.margin || 0)) - 5}>${aim.label}</text>`}
        ${hover != null &&
        html`<g>
          <line class="cross" x1=${hover} x2=${hover} y1=${MARGIN.top} y2=${base} />
          ${readings.map((item) => html`<circle class="marker" cx=${x(item.point[0])} cy=${y(item.point[1])} r="4.5" style=${`fill:${item.color}`} />`)}
        </g>`}
      </svg>
      ${hover != null &&
      (readings.length > 0 || heat.length > 0) &&
      html`<div class=${`tip${hover > width / 2 ? " left" : ""}`} style=${`left:${hover}px`}>
        <div class="tip-time">${long ? `${weekday(new Date(at * 1000).toISOString())} ` : ""}${clock(at)}</div>
        ${readings.map(
          (item) => html`<div class="tip-row">
            <i style=${`background:${item.color}`}></i><span>${item.name}</span><b>${num(item.point[1], digits)}${unit}</b>
          </div>`,
        )}
        ${heat.map(
          (band) => html`<div class="tip-row heat">
            <i style=${`opacity:${(strengthOpacity(band.level) / 0.36).toFixed(2)}`}></i><span>${band.name}</span><b>${t(strengthName(band.level))}</b>
          </div>`,
        )}
      </div>`}`;
  }

  return html`<div class=${`chart${waiting && !body ? " waiting" : ""}`} ref=${box} style=${`height:${height}px`}>${body}</div>`;
}

/** The last day, ending now: what a chart shows when nobody picks a day. */
export function lastDay() {
  const end = Math.ceil(Date.now() / 600000) * 600;
  return [end - 86400, end];
}

/** One reading over [start, end] (the last day unless given). */
export function LineChart({ id, title, height = 120, color = "var(--accent)", live, bands = [], start, end }) {
  const ids = useMemo(() => (id ? [id] : []), [id]);
  const [from, to] = start == null ? lastDay() : [start, end];
  const data = useHistories(ids, from, to);
  return html`<div>
    ${title && html`<div class="chart-title">${title}</div>`}
    <${TimeChart} label=${id} height=${height} start=${from} end=${to} area bands=${bands} series=${[{ key: id, name: title || id, color, points: data[id], live }]} />
  </div>`;
}
