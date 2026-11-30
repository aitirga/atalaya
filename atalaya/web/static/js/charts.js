// Temperature over the last day: a bare sparkline for cards, a readable chart for detail.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { clock, degrees } from "./i18n.js";
import { request, useStore } from "./store.js";

const REFRESH_MS = 5 * 60 * 1000;
const BATCH_MS = 40;
const BATCH_SIZE = 16;
const cache = new Map();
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
            cache.set(key, points);
            job.resolve(points);
          }
        })
        .catch((error) => chunk.forEach(([, job]) => job.reject(error)));
    }
  }
}

function load(id, hours) {
  const key = `${id}|${hours}`;
  const existing = queued.get(key);
  if (existing) return existing.promise;
  const job = { id, hours };
  job.promise = new Promise((resolve, reject) => Object.assign(job, { resolve, reject }));
  queued.set(key, job);
  if (!batchTimer) batchTimer = setTimeout(flush, BATCH_MS);
  return job.promise;
}

/** [[epochSeconds, value], …] for a sensor, refreshed every few minutes; null while loading. */
export function useHistory(id, hours = 24) {
  const { link } = useStore();
  const [points, setPoints] = useState(() => cache.get(`${id}|${hours}`) || null);
  useEffect(() => {
    if (!id || link !== "open") return undefined;
    let alive = true;
    const run = () =>
      load(id, hours).then(
        (data) => alive && setPoints(data),
        () => {},
      );
    run();
    const timer = setInterval(run, REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [id, hours, link]);
  return points;
}

function extent(points) {
  let low = Infinity;
  let high = -Infinity;
  for (const [, value] of points) {
    if (value < low) low = value;
    if (value > high) high = value;
  }
  return [low, high];
}

export function Sparkline({ id, label }) {
  const points = useHistory(id);
  if (!points || points.length < 2) return html`<svg class="spark" aria-hidden="true"></svg>`;
  const [low, high] = extent(points);
  const span = Math.max(high - low, 1);
  const start = points[0][0];
  const duration = points[points.length - 1][0] - start || 1;
  const xy = points.map(([when, value]) => [((when - start) / duration) * 100, 27 - ((value - low) / span) * 24]);
  const line = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(2)} ${y.toFixed(2)}`).join("");
  return html`<div title=${label}>
    <svg class="spark" viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label=${`${label}: ${degrees(low)} – ${degrees(high)}`}>
      <path class="area" d=${`${line}L100 30L0 30Z`} />
      <path class="line" d=${line} />
    </svg>
    <div class="spark-meta"><span>24 h</span><span>${degrees(low)} – ${degrees(high)}</span></div>
  </div>`;
}

const MARGIN = { top: 10, right: 10, bottom: 18, left: 34 };

export function LineChart({ id, title, height = 132 }) {
  const points = useHistory(id);
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState(null);

  useEffect(() => {
    if (!box.current) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  let body = null;
  if (points && points.length >= 2 && width > 80) {
    const [rawLow, rawHigh] = extent(points);
    const low = Math.floor(rawLow - 0.25);
    const high = Math.max(Math.ceil(rawHigh + 0.25), low + 2);
    const start = points[0][0];
    const end = points[points.length - 1][0];
    const plotW = width - MARGIN.left - MARGIN.right;
    const plotH = height - MARGIN.top - MARGIN.bottom;
    const x = (when) => MARGIN.left + ((when - start) / (end - start || 1)) * plotW;
    const y = (value) => MARGIN.top + (1 - (value - low) / (high - low)) * plotH;
    const line = points.map(([when, value], i) => `${i ? "L" : "M"}${x(when).toFixed(1)} ${y(value).toFixed(1)}`).join("");
    const base = MARGIN.top + plotH;
    const ticks = [low, (low + high) / 2, high];
    const active = hover == null ? null : points[hover];

    const track = (event) => {
      const rect = event.currentTarget.getBoundingClientRect();
      const when = start + ((event.clientX - rect.left - MARGIN.left) / plotW) * (end - start);
      let nearest = 0;
      for (let i = 1; i < points.length; i += 1) {
        if (Math.abs(points[i][0] - when) < Math.abs(points[nearest][0] - when)) nearest = i;
      }
      setHover(nearest);
    };

    body = html`<svg
        height=${height}
        role="img"
        aria-label=${`${title}: ${degrees(rawLow)} – ${degrees(rawHigh)}`}
        onPointerMove=${track}
        onPointerDown=${track}
        onPointerLeave=${() => setHover(null)}
      >
        ${ticks.map(
          (tick) => html`<g>
            <line class="grid" x1=${MARGIN.left} x2=${width - MARGIN.right} y1=${y(tick)} y2=${y(tick)} />
            <text class="axis" x=${MARGIN.left - 6} y=${y(tick) + 3.5} text-anchor="end">${degrees(tick, tick % 1 ? 1 : 0)}</text>
          </g>`,
        )}
        <text class="axis" x=${MARGIN.left} y=${height - 4}>${clock(start)}</text>
        <text class="axis" x=${MARGIN.left + plotW / 2} y=${height - 4} text-anchor="middle">${clock((start + end) / 2)}</text>
        <text class="axis" x=${width - MARGIN.right} y=${height - 4} text-anchor="end">${clock(end)}</text>
        <path class="area" d=${`${line}L${x(end).toFixed(1)} ${base}L${x(start).toFixed(1)} ${base}Z`} />
        <path class="line" d=${line} />
        ${active &&
        html`<g>
          <line class="cross" x1=${x(active[0])} x2=${x(active[0])} y1=${MARGIN.top} y2=${base} />
          <circle class="marker" cx=${x(active[0])} cy=${y(active[1])} r="4.5" />
        </g>`}
      </svg>
      ${active &&
      html`<div class="tip" style=${`left:${Math.min(width - 50, Math.max(50, x(active[0])))}px;top:${y(active[1]) - 10}px`}>
        ${degrees(active[1])}<small>${clock(active[0])}</small>
      </div>`}`;
  }

  return html`<div>
    <div class="chart-title"><span>${title}</span></div>
    <div class="chart" ref=${box} style=${`min-height:${height}px`}>${body}</div>
  </div>`;
}
