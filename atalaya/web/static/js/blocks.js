// Blocks of content any view can use (css/blocks.css), beside the controls of ui.js:
//
//   Brief      a few sentences somebody wrote about today: the assistant's briefing of something
//   Agenda     things with an hour, grouped by day: matches, appointments, what the house will do
//   MediaCard  something to watch, with its picture: a stream, a video
//   MediaRow   a row of them that scrolls sideways on a phone and wraps on a wide screen
//   ChannelFace  who a channel is, round: its picture or its initials, ringed while it is live
//   DaysBar    a stretch of days and how far along it is: a tournament, a trip, a bill's period
//   Notes      short things worth knowing, each with where it comes from
//   LiveMark   the mark of something happening right now
//
// They know nothing of what they show: esports are their first tenant (views/esports.js).

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { addStrings, t } from "./i18n.js";
import { effectiveLang, store } from "./store.js";
import { cardAttributes } from "./card-design.js";

export const cardAttrs = (design) => cardAttributes(design, store.cards);

addStrings("es", {
  "blocks.today": "Hoy",
  "blocks.tomorrow": "Mañana",
  "blocks.yesterday": "Ayer",
  "blocks.now": "Ahora",
  "blocks.live": "En directo",
  "blocks.in_min": "en {n} min",
  "blocks.in_hours": "en {n} h",
  "blocks.more": "Leer más",
  "blocks.less": "Menos",
  "blocks.show_all": "Ver {n} más",
  "blocks.days_left": "quedan {n} días",
  "blocks.day_left": "queda 1 día",
  "blocks.last_day": "último día",
  "blocks.in_days": "en {n} días",
  "blocks.starts_tomorrow": "empieza mañana",
});
addStrings("en", {
  "blocks.today": "Today",
  "blocks.tomorrow": "Tomorrow",
  "blocks.yesterday": "Yesterday",
  "blocks.now": "Now",
  "blocks.live": "Live",
  "blocks.in_min": "in {n} min",
  "blocks.in_hours": "in {n} h",
  "blocks.more": "Read more",
  "blocks.less": "Less",
  "blocks.show_all": "{n} more",
  "blocks.days_left": "{n} days left",
  "blocks.day_left": "1 day left",
  "blocks.last_day": "last day",
  "blocks.in_days": "in {n} days",
  "blocks.starts_tomorrow": "starts tomorrow",
});

// ---- days and hours ---------------------------------------------------------------------------

const DAY_MS = 86_400_000;
const startOfDay = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();

/** How many days from today a moment is (0 today, 1 tomorrow, -1 yesterday), in this device's own time. */
export const daysAway = (date, now = Date.now()) => Math.round((startOfDay(new Date(date)) - startOfDay(new Date(now))) / DAY_MS);

/** A day read from "2026-12-14" as that day here, not as midnight in Greenwich. */
export const localDay = (iso) => {
  const [year, month, day] = String(iso).split("-").map(Number);
  return new Date(year, month - 1, day);
};

const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);

/** «Hoy», «Mañana», «Ayer», or «lunes 14 dic». */
export function dayLabel(date, now = Date.now()) {
  const away = daysAway(date, now);
  if (away === 0) return t("blocks.today");
  if (away === 1) return t("blocks.tomorrow");
  if (away === -1) return t("blocks.yesterday");
  return capital(new Date(date).toLocaleDateString(effectiveLang(), { weekday: "long", day: "numeric", month: "short" }));
}

/** «14 dic». */
export const shortDate = (date) => new Date(date).toLocaleDateString(effectiveLang(), { day: "numeric", month: "short" });

/** How long something lasts, from its seconds: «4 h 30 min», «45 min». */
export function durationLabel(seconds) {
  const minutes = Math.round((seconds || 0) / 60);
  if (minutes <= 0) return "";
  const hours = Math.floor(minutes / 60);
  return [hours > 0 && `${hours} h`, minutes % 60 > 0 && `${minutes % 60} min`].filter(Boolean).join(" ");
}

/** «18:00». */
export const hourLabel = (date) => new Date(date).toLocaleTimeString(effectiveLang(), { hour: "2-digit", minute: "2-digit" });

/** «en 35 min», «en 3 h»: only for what is a few hours away; null otherwise. */
export function untilLabel(date, now = Date.now()) {
  const minutes = Math.round((new Date(date).getTime() - now) / 60_000);
  if (minutes <= 0 || minutes > 12 * 60) return null;
  return minutes < 90 ? t("blocks.in_min", { n: minutes }) : t("blocks.in_hours", { n: Math.round(minutes / 60) });
}

/** Now, kept current: a view with hours in it draws again every `every` ms. */
export function useNow(every = 30_000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

/** 48210 as «48 mil» / «48K». */
export const compactNumber = (n) => new Intl.NumberFormat(effectiveLang(), { notation: "compact", maximumFractionDigits: 1 }).format(n);

// ---- the mark of something live -----------------------------------------------------------------

/** A red dot that beats, and a few words: «En directo», «En directo · 48 mil». */
export function LiveMark({ label, quiet = false }) {
  return html`<span class=${`live-mark${quiet ? " quiet" : ""}`}><i aria-hidden="true"></i>${label ?? t("blocks.live")}</span>`;
}

// ---- a briefing ---------------------------------------------------------------------------------

/**
 * A few sentences about today: an icon and a line over them (`eyebrow`: «Hoy · sábado 12»), a title,
 * the text (folded when it is long), and under it whatever goes with it (`children`) and a quiet line
 * (`meta`: who wrote it and when). `actions` sit at the top right. `tone`: "ai" for what the assistant
 * wrote (violet is the assistant's alone), "accent", "ok" or "warn". `busy` shows it being written.
 */
export function Brief({ design, icon = "sparkles", tone = "ai", eyebrow, title, text, meta, actions, busy = false, clamp = 4, children }) {
  const [open, setOpen] = useState(false);
  const long = (text || "").length > clamp * 62;
  return html`<section ...${cardAttrs(design)} class=${`brief ${tone}${busy ? " busy" : ""}`} aria-busy=${String(busy)}>
    <header class="brief-head">
      <span class="brief-icon"><${Icon} name=${icon} /></span>
      <small class="brief-eyebrow">${eyebrow}</small>
      <span class="grow"></span>
      ${actions}
    </header>
    ${title && html`<h3 class="brief-title">${title}</h3>`}
    ${text && html`<p class=${`brief-text${long && !open ? " clamped" : ""}`} style=${{ "--lines": clamp }}>${text}</p>`}
    ${long && html`<button type="button" class="brief-more" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>${t(open ? "blocks.less" : "blocks.more")}</button>`}
    ${children}
    ${meta && html`<footer class="brief-meta">${meta}</footer>`}
  </section>`;
}

/** The same shape while there is nothing to say yet: three lines that shimmer. */
export function BriefGhost({ tone = "ai", eyebrow }) {
  return html`<section class=${`brief ${tone} ghost`} aria-busy="true">
    <header class="brief-head"><span class="brief-icon"><${Icon} name="sparkles" /></span><small class="brief-eyebrow">${eyebrow}</small></header>
    <i></i><i></i><i></i>
  </section>`;
}

// ---- hold to choose ----------------------------------------------------------------------------------

const LONG_PRESS_MS = 480;
const MOVED_PX = 9;

/**
 * Props that call `onLong` when the element is held (or right-clicked), and swallow the
 * click that follows: a tap does one thing and a hold shows the card.
 */
export function useLongPress(onLong) {
  const held = useRef({ timer: null, fired: false, x: 0, y: 0 });
  const cancel = () => {
    clearTimeout(held.current.timer);
    held.current.timer = null;
  };
  useEffect(() => cancel, []);
  if (!onLong) return {};
  return {
    onPointerDown: (event) => {
      held.current.fired = false; // a new press, a right click too: the last hold is over
      if (event.button) return;
      cancel();
      held.current = { ...held.current, fired: false, x: event.clientX, y: event.clientY };
      held.current.timer = setTimeout(() => {
        held.current.fired = true;
        navigator.vibrate?.(12);
        onLong();
      }, LONG_PRESS_MS);
    },
    onPointerMove: (event) => {
      if (Math.hypot(event.clientX - held.current.x, event.clientY - held.current.y) > MOVED_PX) cancel();
    },
    onPointerUp: cancel,
    onPointerLeave: cancel,
    onPointerCancel: cancel,
    onContextMenu: (event) => {
      event.preventDefault();
      cancel();
      if (!held.current.fired) onLong();
      held.current.fired = true;
    },
    onClickCapture: (event) => {
      if (!held.current.fired) return;
      held.current.fired = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}

// ---- an agenda ----------------------------------------------------------------------------------

/**
 * One thing with an hour. item: { key, start, end, title, subtitle, tags: [{ text, tone }], starred,
 * big, action: { icon, label, onClick, disabled, busy }, bell, onHold }. `start` and `end` are moments
 * (ms, or a Date); between them it is «now» and wears the live mark. `title` may be anything to draw.
 * `bell` marks one with a reminder; `onHold` is what a hold (or a right click) on the row does.
 */
function AgendaRow({ item, now }) {
  const start = new Date(item.start).getTime();
  const end = item.end != null ? new Date(item.end).getTime() : start;
  const live = start <= now && now < end;
  const past = !live && end <= now;
  const soon = !live && !past ? untilLabel(start, now) : null;
  const action = item.action;
  const hold = useLongPress(item.onHold || null);
  const Row = action ? "button" : "div";
  return html`<li ...${hold}>
    <${Row} class=${`agenda-row${live ? " live" : ""}${past ? " past" : ""}${item.starred ? " starred" : ""}${item.big ? " big" : ""}${item.onHold ? " holdable" : ""}`}
      type=${action && "button"} title=${action?.label} disabled=${action?.disabled} aria-busy=${action?.busy} onClick=${action?.onClick}>
      <span class="agenda-time">
        <b>${live ? t("blocks.now") : hourLabel(start)}</b>
        ${soon && html`<small>${soon}</small>`}
      </span>
      <span class="agenda-body">
        <span class="agenda-title">
          ${item.starred && html`<${Icon} name="star" />`}
          <b>${item.title}</b>
          ${item.bell && html`<span class="agenda-bell" title=${item.bell}><${Icon} name="bell" /></span>`}
        </span>
        ${item.subtitle && html`<small>${item.subtitle}</small>`}
        ${item.tags?.length > 0 && html`<span class="agenda-tags">${item.tags.map((tag) => html`<span class=${`tag ${tag.tone || ""}`}>${tag.text}</span>`)}</span>`}
      </span>
      ${action && html`<span class=${`round agenda-action${live ? " live" : ""}${action.busy ? " busy" : ""}`}>
        <${Icon} name=${action.icon || "play"} />
      </span>`}
    <//>
  </li>`;
}

/**
 * Things with an hour, under the day each falls on («Hoy», «Mañana», «lunes 14 dic»). `limit` folds what
 * is beyond that many rows behind «Ver N más». What ended is left out unless `keepPast`.
 */
export function Agenda({ items, now = Date.now(), limit = 6, keepPast = false, empty = null }) {
  const [all, setAll] = useState(false);
  const ahead = items
    .filter((item) => keepPast || new Date(item.end ?? item.start).getTime() > now)
    .sort((a, b) => new Date(a.start) - new Date(b.start));
  if (!ahead.length) return empty;
  const shown = all ? ahead : ahead.slice(0, limit);
  const days = [];
  for (const item of shown) {
    const away = daysAway(item.start, now);
    if (days.at(-1)?.away !== away) days.push({ away, label: dayLabel(item.start, now), items: [] });
    days.at(-1).items.push(item);
  }
  return html`<div class="agenda">
    ${days.map(
      (day) => html`<section class="agenda-day" key=${day.away}>
        <h4 class=${day.away === 0 ? "today" : ""}>${day.label}</h4>
        <ul>${day.items.map((item) => html`<${AgendaRow} key=${item.key} item=${item} now=${now} />`)}</ul>
      </section>`,
    )}
    ${ahead.length > shown.length && html`<button type="button" class="chip small quiet agenda-more" onClick=${() => setAll(true)}>${t("blocks.show_all", { n: ahead.length - shown.length })}</button>`}
  </div>`;
}

// ---- something to watch -------------------------------------------------------------------------

/**
 * A picture sixteen by nine with what it is under it. `badge` sits on its top left (a LiveMark, a
 * word), `corner` on its bottom right ({ text, tone }: where it comes from), `face` on its bottom left
 * (who it is from: a ChannelFace's { picture, name, seed }); `icon` stands in for a picture that is
 * missing or fails. `busy` dims it while it is being opened. For what can be watched in parts: `progress`
 * (0–1) draws how far along it is along the picture's foot, `seen` dims it under a «✓ `seen`» mark,
 * `mark` sits on its top right (a score, a thumb) and `meta` is a quiet third line (its date, its kind).
 */
export function MediaCard({ picture, icon = "play", badge, corner, face, title, subtitle, busy = false, disabled = false, featured = false, wrap = false, onClick, label, progress = null, seen = null, mark = null, meta = null }) {
  const [broken, setBroken] = useState(false);
  return html`<button type="button" class=${`media-card${busy ? " busy" : ""}${featured ? " featured" : ""}${wrap ? " wrap" : ""}${seen ? " seen" : ""}`} disabled=${disabled || busy} aria-label=${label} onClick=${onClick}>
    <span class="media-picture" style=${face?.seed ? { "--face": seedColour(face.seed) } : null}>
      ${picture && !broken ? html`<img src=${picture} alt="" loading="lazy" draggable=${false} onError=${() => setBroken(true)} />` : html`<${Icon} name=${icon} />`}
      ${badge && html`<span class="media-badge">${badge}</span>`}
      ${seen && html`<span class="media-seen"><${Icon} name="check" />${seen}</span>`}
      ${!seen && mark && html`<span class="media-mark">${mark}</span>`}
      ${corner && html`<span class=${`media-corner ${corner.tone || ""}`}>${corner.text}</span>`}
      ${face && html`<span class="media-face"><${ChannelFace} ...${face} size="s" /></span>`}
      ${progress != null && html`<span class="media-progress" aria-hidden="true"><i style=${{ width: `${Math.round(Math.min(1, Math.max(0.02, progress)) * 100)}%` }}></i></span>`}
      <span class="media-play" aria-hidden="true"><${Icon} name="play" /></span>
    </span>
    <span class="media-text">
      <b>${title}</b>
      ${subtitle && html`<small>${subtitle}</small>`}
      ${meta && html`<small class="media-meta">${meta}</small>`}
    </span>
  </button>`;
}

// A channel's picture: theirs (YouTube's or Twitch's, through the server), or their initials in a colour
// of their own. The same colour tints a card that has no picture of its own.
const FACE_COLOURS = ["#6d5bd0", "#d0573f", "#1f8f6a", "#c2477f", "#2f7fc4", "#b5832a", "#4c9a9e", "#8a5cc4"];
export function seedColour(seed = "") {
  let sum = 7;
  for (const char of seed) sum = (sum * 33 + char.charCodeAt(0)) >>> 0;
  return FACE_COLOURS[sum % FACE_COLOURS.length];
}

/**
 * Who a channel is, round: its `picture`, else the initials of `name` on the colour of `seed`. `live`
 * rings it in red and makes the ring beat; `size` "s" (24 px), "m" (44), "l" (64) or "xl" (88).
 */
export function ChannelFace({ picture, name = "", seed = name, live = false, size = "m" }) {
  const [broken, setBroken] = useState(false);
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((word) => word[0]).join("").toUpperCase() || "·";
  return html`<span class=${`channel-face ${size}${live ? " live" : ""}`} style=${{ "--face": seedColour(seed) }} aria-hidden="true">
    ${picture && !broken ? html`<img src=${picture} alt="" loading="lazy" draggable=${false} onError=${() => setBroken(true)} />` : html`<b>${initials}</b>`}
  </span>`;
}

/** Cards side by side: a row to swipe on a phone, a grid on a wide screen. */
export function MediaRow({ children, label }) {
  return html`<div class="media-row" role="group" aria-label=${label}>${children}</div>`;
}

// ---- a stretch of days --------------------------------------------------------------------------

/**
 * From one day to another and how far along today is: a bar with the two dates under it and, at its
 * right, what is left («quedan 3 días», «empieza mañana»). `status` is "live", "soon" or "over";
 * `progress` from 0 to 1; `days` what is left (live) or missing (soon).
 */
export function DaysBar({ start, end, status = "live", progress = 0, days = 0, tone = "accent" }) {
  const left =
    status === "live"
      ? days <= 0
        ? t("blocks.last_day")
        : days === 1
          ? t("blocks.day_left")
          : t("blocks.days_left", { n: days })
      : status === "soon"
        ? days === 1
          ? t("blocks.starts_tomorrow")
          : t("blocks.in_days", { n: days })
        : null;
  const from = shortDate(localDay(start));
  const to = shortDate(localDay(end));
  return html`<div class=${`days-bar ${status} ${tone}`}>
    <span class="days-track"><i style=${{ width: `${Math.round(Math.min(1, Math.max(0, progress)) * 100)}%` }}></i></span>
    <span class="days-ends"><span>${from === to ? from : `${from} – ${to}`}</span>${left && html`<b>${left}</b>`}</span>
  </div>`;
}

// ---- things worth knowing -----------------------------------------------------------------------

const hostOf = (url) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
};

/** Short notes, one under another: a title, a sentence or two and, when it has one, the page it comes from. */
export function Notes({ items }) {
  if (!items?.length) return null;
  return html`<ul class="notes">
    ${items.map(
      (item) => html`<li key=${item.title}>
        <b>${item.title}</b>
        ${item.text && html`<p>${item.text}</p>`}
        ${item.url && hostOf(item.url) && html`<a href=${item.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${hostOf(item.url)}</a>`}
      </li>`,
    )}
  </ul>`;
}
