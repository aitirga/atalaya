// Over the temperatures, a thin strip of when the sun shines straight into the house, room by room, on the
// chart's own time axis: the hours a room warms by itself, next to the lines that show it.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { MARGIN } from "../charts.js";
import { sunSpans, spanSeconds } from "../house3d/sunhours.js";
import { Icon } from "../icons.js";
import { clock, t } from "../i18n.js";
import { store } from "../store.js";
import "../strings-house.js";

const ROW = 8;
const GAP = 4;

/** 3 h 40 min, 45 min. */
export function hoursWords(seconds) {
  const minutes = Math.round(seconds / 300) * 5;
  if (minutes < 60) return t("sunstrip.minutes", { m: minutes });
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? t("sunstrip.hours_minutes", { h, m: String(m).padStart(2, "0") }) : t("sunstrip.hours", { h });
}

/** Rooms the sun reaches at the same hours, as one row: «Salón y Comedor», with each one's colour. */
export function mergeRooms(rooms) {
  const rows = new Map();
  for (const room of rooms) {
    const key = JSON.stringify(room.spans);
    const row = rows.get(key);
    if (row) row.rooms.push(room);
    else rows.set(key, { spans: room.spans, rooms: [room] });
  }
  return [...rows.values()];
}

/** The strip: one row per room the sun gets into, over the day's light, with the hours each one had. */
export function SunStrip({ start, end, colors = new Map() }) {
  const plan = store.floorplan?.plan;
  const place = store.home?.sun_at;
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!box.current) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  const planKey = plan ? JSON.stringify([plan.grid, plan.rooms, plan.bearing, plan.sun_ahead, plan.sun_sides]) : "";
  const found = useMemo(() => sunSpans(plan, place, start, end), [planKey, place?.latitude, place?.longitude, start, end]);
  if (!found?.rooms.length) return null;
  const rows = mergeRooms(found.rooms);
  const names = (row) => row.rooms.map((room) => room.name).join(t("sunstrip.and"));
  const color = (room) => colors.get(room.area) || "var(--text-3)";
  // One dot per colour: two rooms of one line (a salón joined with its comedor) show it once.
  const dots = (row) => [...new Set(row.rooms.map(color))];
  const days = Math.max(1, Math.round((end - start) / 86400));
  const plotW = Math.max(0, width - MARGIN.left - MARGIN.right);
  const x = (when) => MARGIN.left + ((when - start) / (end - start)) * plotW;
  const height = rows.length * (ROW + GAP) - GAP;
  const now = Date.now() / 1000;
  const per = (spans) => hoursWords(spanSeconds(spans) / days);
  return html`<div class="sun-strip" ref=${box}>
    <div class="sun-strip-head">
      <${Icon} name="sun" />
      <b>${t("sunstrip.title")}</b>
      <span class="sun-strip-rooms">
        ${rows.map(
          (row) => html`<span key=${names(row)}>${dots(row).map((c) => html`<i style=${`--c:${c}`}></i>`)}${names(row)} <b>${per(row.spans)}</b></span>`,
        )}
        ${days > 1 && html`<small>${t("sunstrip.per_day")}</small>`}
      </span>
    </div>
    ${width > 80 &&
    html`<svg width=${width} height=${height} role="img" aria-label=${t("sunstrip.label")}>
      ${rows.map((row, index) => {
        const top = index * (ROW + GAP);
        return html`<g key=${names(row)}>
          ${dots(row).map((c, k) => html`<circle cx=${MARGIN.left - 9 - k * 8} cy=${top + ROW / 2} r="3" fill=${c} />`)}
          <rect class="sun-strip-night" x=${MARGIN.left} y=${top} width=${plotW} height=${ROW} rx="3" />
          ${found.day.map(([from, to]) => html`<rect class="sun-strip-day" x=${x(from)} y=${top} width=${Math.max(1, x(to) - x(from))} height=${ROW} rx="3" />`)}
          ${row.spans.map(
            ([from, to]) => html`<rect class="sun-strip-in" x=${x(from)} y=${top} width=${Math.max(2, x(to) - x(from))} height=${ROW} rx="3">
              <title>${names(row)} · ${clock(from)}–${clock(to)}</title>
            </rect>`,
          )}
        </g>`;
      })}
      ${start <= now && now < end && html`<line class="sun-strip-now" x1=${x(now)} x2=${x(now)} y1="-2" y2=${height + 2} />`}
    </svg>`}
  </div>`;
}
