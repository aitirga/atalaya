// A presence sensor of distance bands (SONOFF SNZB-06P24): one occupied or clear for the bands
// switched on, 0-1 m and then every 50 cm up to 4 m. It does not say where someone is, so the page
// draws the bands as a fan from the sensor, the ones it watches (the zone: the dining table, say)
// coloured, lit while it sees someone, and below it what it has detected in the last hour.
// The configure mode switches bands on and off with a tap (see radar.py).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { clock, num, t } from "../i18n.js";
import { request, store, toast } from "../store.js";
import { Bar, Toggle } from "../ui.js";
import { Pills } from "../pills.js";

const REACH = 400; // cm: the far edge of the last band
const HALF_ANGLE = Math.PI / 3; // the fan is drawn 120° wide; the sensor does not say its own
const HOUR = 3600;
const DELAYS = [15, 30, 60, 120, 300];
const ZONE_COLOR = "var(--series-3)";

function useNow(everyMs) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  return now;
}

const metres = (cm) => num(cm / 100, cm % 100 ? 1 : 0);

/** The bands switched on as distances: "0–2,5 m", or "0–1 m · 2–3 m" when there are gaps. */
export function zoneText(bands) {
  const runs = [];
  for (const band of bands) {
    if (!band.enabled) continue;
    const last = runs[runs.length - 1];
    if (last && last.to === band.from) last.to = band.to;
    else runs.push({ from: band.from, to: band.to });
  }
  return runs.map((run) => `${metres(run.from)}–${metres(run.to)} m`).join(" · ");
}

/** The stretches of the last `span` seconds it saw someone, as fractions of it, from its list of changes. */
export function busyStretches(history, now, span = HOUR) {
  const start = now - span;
  const out = [];
  history.forEach(([at, occupied], index) => {
    if (!occupied) return;
    const until = index + 1 < history.length ? history[index + 1][0] : now;
    const from = Math.max(at, start);
    if (until > from) out.push({ from: (from - start) / span, to: (until - start) / span });
  });
  return out;
}

const point = (r, angle) => [r * Math.sin(angle), -r * Math.cos(angle)];

function sector(r1, r2) {
  const [ax, ay] = point(r2, -HALF_ANGLE);
  const [bx, by] = point(r2, HALF_ANGLE);
  const [cx, cy] = point(r1, HALF_ANGLE);
  const [dx, dy] = point(r1, -HALF_ANGLE);
  if (r1 === 0) return `M0 0 L${ax} ${ay} A${r2} ${r2} 0 0 1 ${bx} ${by} Z`;
  return `M${ax} ${ay} A${r2} ${r2} 0 0 1 ${bx} ${by} L${cx} ${cy} A${r1} ${r1} 0 0 0 ${dx} ${dy} Z`;
}

/** The bands as a fan from the sensor. `bands` may be a draft: the sensor watches the saved ones
 * (radar.bands), so those light up when it sees someone, and a band changed but not saved is dashed. */
function Fan({ radar, bands, onToggle, compact = false }) {
  const editing = !!onToggle;
  const pad = compact ? 12 : 40;
  const side = compact ? pad : 80; // room for the distance labels beside the fan's right edge
  const width = REACH * Math.sin(HALF_ANGLE);
  const lit = radar.occupied;
  const saved = new Set(radar.bands.filter((band) => band.enabled).map((band) => band.id));
  return html`<svg
    class=${`bands-fan${editing ? " editing" : ""}${compact ? " compact" : ""}${lit ? " occupied" : ""}`}
    viewBox=${`${-width - side} ${-REACH - pad} ${2 * (width + side)} ${REACH + 2 * pad + (compact ? 0 : 20)}`}
    role="img"
    aria-label=${radar.occupied ? t("bands.someone") : t("bands.nobody")}
    style=${{ "--zone": ZONE_COLOR }}
  >
    ${bands.map(
      (band) => html`<path
        key=${band.id}
        d=${sector(band.from, band.to)}
        class=${`band${band.enabled ? " on" : ""}${saved.has(band.id) ? " saved" : ""}${band.enabled !== saved.has(band.id) ? " pending" : ""}`}
        onClick=${editing ? () => onToggle(band.id) : null}
      ><title>${`${metres(band.from)}–${metres(band.to)} m`}</title></path>`,
    )}
    ${!compact &&
    [100, 200, 300, 400].map((cm) => {
      const [x, y] = point(cm, HALF_ANGLE);
      return html`<text key=${cm} class="band-label" x=${x + 14} y=${y + 6}>${metres(cm)} m</text>`;
    })}
    <g class="sensor">
      <circle r=${compact ? 26 : 20}></circle>
      <circle r=${compact ? 12 : 8} class="core"></circle>
    </g>
  </svg>`;
}

function since(radar, now) {
  const last = radar.history[radar.history.length - 1];
  if (!last || last[1] !== radar.occupied) return "";
  const minutes = Math.floor((now - last[0]) / 60);
  if (minutes < 1) return t("bands.since_now");
  if (minutes < 60) return t("bands.since_min", { n: minutes });
  return t("bands.since_at", { time: clock(last[0]) });
}

/** "hace 12 s", "hace 3 min": to the second, for while someone tests the zone. */
function sinceExact(radar, now) {
  const last = radar.history[radar.history.length - 1];
  if (!last || last[1] !== radar.occupied) return "";
  const seconds = Math.max(0, Math.round(now - last[0]));
  return seconds < 60 ? t("bands.since_s", { n: seconds }) : t("bands.since_min", { n: Math.floor(seconds / 60) });
}

/** The last few minutes as a strip: in colour when it saw someone. */
function Strip({ radar, span, now }) {
  const stretches = busyStretches(radar.history, now, span);
  const first = radar.history[0];
  const unknown = !first ? 100 : Math.max(0, ((first[0] - now + span) / span) * 100);
  return html`<div class="bands-strip" role="img" aria-label=${t("bands.minutes", { n: span / 60 })}>
    ${unknown > 0 && html`<span class="unknown" style=${{ width: `${Math.min(100, unknown)}%` }}></span>`}
    ${stretches.map((s) => html`<span class="busy" style=${{ left: `${s.from * 100}%`, width: `${Math.max(0.6, (s.to - s.from) * 100)}%` }}></span>`)}
  </div>`;
}

/** While choosing the bands: whether the sensor sees someone right now, impossible to miss. */
function LiveBanner({ radar }) {
  const now = useNow(1000);
  return html`<div class=${`bands-live${radar.occupied ? " on" : ""}`} role="status" aria-live="polite">
    <span class="bands-live-dot"></span>
    <span class="grow">
      <strong>${radar.occupied ? t("bands.live_on") : t("bands.live_off")}</strong>
      <span>${sinceExact(radar, now)}</span>
    </span>
  </div>
  <${Strip} radar=${radar} span=${300} now=${now} />
  <div class="bands-strip-legend"><span>${t("bands.minutes_ago", { n: 5 })}</span><span>${t("bands.now")}</span></div>`;
}

export function bandsSummary(radar) {
  return radar.occupied ? t("bands.someone") : t("bands.nobody");
}

/** The sensor in a room's panel: its fan, lit when it sees someone in its zone. */
export function BandsCard({ radar, onOpen }) {
  const now = useNow(30000);
  const zone = zoneText(radar.bands);
  return html`<button type="button" class="radar-card" onClick=${() => onOpen(radar.id)}>
    <${Fan} radar=${radar} bands=${radar.bands} compact />
    <span class="radar-card-text">
      <strong>${bandsSummary(radar)}</strong>
      <span>${[since(radar, now), zone && t("bands.zone_is", { zone })].filter(Boolean).join(" · ")}</span>
    </span>
    <${Icon} name="chevron" />
  </button>`;
}

function History({ radar }) {
  const now = useNow(15000);
  const stretches = busyStretches(radar.history, now);
  const changes = radar.history.slice(-6).reverse();
  const known = radar.history.length > 0 && radar.history[0][0] <= now - HOUR;
  return html`<div class="bands-history">
    <div class="bands-strip" role="img" aria-label=${t("bands.hour")}>
      ${!known && radar.history.length > 0 && html`<span class="unknown" style=${{ width: `${Math.max(0, ((radar.history[0][0] - now + HOUR) / HOUR) * 100)}%` }}></span>`}
      ${stretches.map((s) => html`<span class="busy" style=${{ left: `${s.from * 100}%`, width: `${Math.max(0.6, (s.to - s.from) * 100)}%` }}></span>`)}
    </div>
    <div class="bands-strip-legend"><span>${t("bands.hour_ago")}</span><span>${t("bands.now")}</span></div>
    ${changes.length > 0
      ? html`<div class="rows card-ish bands-changes">
          ${changes.map(
            ([at, occupied]) => html`<div class=${`radar-zone${occupied ? " occupied" : ""}`}>
              <span class="swatch" style=${{ background: occupied ? ZONE_COLOR : "var(--surface-3)" }}></span>
              <span class="grow"><strong>${occupied ? t("bands.came") : t("bands.left")}</strong></span>
              <span class="radar-state">${clock(at)}</span>
            </div>`,
          )}
        </div>`
      : html`<p class="radar-empty">${t("bands.no_history")}</p>`}
  </div>`;
}

/** The countdown to a moment: "25 s", "6 min". */
function inTime(at, now) {
  const seconds = Math.max(0, Math.round(at - now));
  return seconds < 60 ? `${seconds} s` : `${Math.ceil(seconds / 60)} min`;
}

/** How long since a moment: "12 s", "4 min" (whole minutes gone by). */
function elapsed(since, now) {
  const seconds = Math.max(0, Math.round(now - since));
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min`;
}

/** What a room's light (any but the «Mesa») does and is about to do, in a line. */
function roomLine(lamp, occupied, now) {
  if (!lamp.enabled) return t("lamp.room_disabled");
  if (lamp.holiday) return t("lamp.holiday");
  if (lamp.held && lamp.seated_since) return t("lamp.room_held");
  if (lamp.off_at) {
    const ago = lamp.unseen_since ? elapsed(lamp.unseen_since, now) : "";
    return t("lamp.off_in", { ago, t: inTime(lamp.off_at, now) });
  }
  if (lamp.manual) return t("lamp.room_manual");
  if (lamp.mode === "on") {
    const since = lamp.seated_since ? elapsed(lamp.seated_since, now) : "";
    // The sensor's own wait counts: nothing shorter than it.
    const unseen = Math.max(lamp.unseen || 0, lamp.delay || 0);
    return lamp.unseen > 0 ? t("lamp.room_on", { since, t: inTime(unseen, 0) }) : t("lamp.room_passing", { since, t: inTime(unseen, 0) });
  }
  if (occupied && !lamp.dark) return t("lamp.daylight");
  return t("lamp.room_waiting");
}

/** What the lamp does and is about to do, in a line. */
function lampLine(lamp, occupied, now) {
  if (lamp.kind === "room") return roomLine(lamp, occupied, now);
  if (!lamp.enabled) return t("lamp.disabled");
  if (lamp.holiday) return t("lamp.holiday");
  if (lamp.off_at) {
    const ago = lamp.unseen_since ? elapsed(lamp.unseen_since, now) : "";
    return t("lamp.off_in", { ago, t: inTime(lamp.off_at, now) });
  }
  if (lamp.manual) return t("lamp.manual");
  if (lamp.mode === "dining") return t("lamp.dining_now", { t: inTime(lamp.unseen, 0) });
  if (lamp.mode === "on") {
    const seated = lamp.seated_since ? elapsed(lamp.seated_since, now) : "";
    const dining = lamp.dining_at ? inTime(lamp.dining_at, now) : "";
    return lamp.settled
      ? t("lamp.on_settled", { s: lamp.check_every, t: dining })
      : t("lamp.on_short", { since: seated, s: lamp.check_every });
  }
  if (occupied && !lamp.dark) return t("lamp.daylight");
  return t("lamp.waiting");
}

/** The lamp the sensor leads (dining.py): live, with its steps and the switch that hands it to Atalaya. */
function LampCard({ radar }) {
  const now = useNow(1000);
  const lamp = radar.lamp;
  if (!lamp) return null;
  const choice = (lamp.choices || []).find((light) => light.id === lamp.light);
  const state = lamp.light ? store.states[lamp.light] : null;
  const on = state?.s === "on";
  const percent = on ? Math.round((state.a?.brightness ?? 255) / 2.55) : 0;
  const step = !lamp.enabled || lamp.manual ? null : lamp.mode;
  const steps = [
    ["off", t("lamp.step_off")],
    ["on", t("lamp.step_on", { n: lamp.levels.on })],
    ...(lamp.kind === "room" ? [] : [["dining", t("lamp.step_dining", { n: lamp.levels.dining })]]),
  ];
  const setEnabled = (enabled) => request("radar", { action: "lamp", radar: radar.id, enabled }).catch((error) => toast(error.message));
  if (!lamp.light) return html`<p class="radar-empty">${t("lamp.none")}</p>`;
  return html`<div class=${`lamp-card${on ? " on" : ""}${lamp.enabled ? "" : " idle"}`} style=${{ "--lamp": `${percent / 100}` }}>
    <div class="lamp-head">
      <span class="lamp-bulb"><${Icon} name="bulb" /></span>
      <span class="grow">
        <strong>${choice?.name || lamp.light}</strong>
        <span>${on ? t("lamp.at", { n: percent }) : t("lamp.off")}</span>
      </span>
      <${Toggle} on=${lamp.enabled} lit=${lamp.enabled} label=${t("lamp.auto")} onChange=${setEnabled} />
    </div>
    <p class="lamp-line">${lampLine(lamp, radar.occupied, now)}</p>
    <ol class="lamp-steps">
      ${steps.map(([key, text]) => html`<li class=${step === key ? "now" : ""}>${text}</li>`)}
    </ol>
  </div>`;
}

/** What the sensor sees now and in the last hour. */
export function BandsView({ radar }) {
  const now = useNow(15000);
  const zone = zoneText(radar.bands);
  const facts = [
    radar.lux != null && `${radar.lux} lx`,
    radar.delay != null && t("bands.delay_is", { s: radar.delay }),
    radar.sensitivity != null && t("bands.sensitivity_is", { n: radar.sensitivity > 0 ? `+${radar.sensitivity}` : radar.sensitivity }),
    radar.learning === "Learning" && t("bands.learning_now"),
    radar.learning === "Failed" && t("bands.learning_failed"),
  ].filter(Boolean);
  return html`
    <div class=${`radar-frame bands-frame${radar.occupied ? " occupied" : ""}`}>
      <${Fan} radar=${radar} bands=${radar.bands} />
      <p class="bands-now">
        <strong>${bandsSummary(radar)}</strong>
        <span>${since(radar, now)}</span>
      </p>
    </div>
    <p class="radar-facts">${zone ? t("bands.zone_is", { zone }) : t("bands.no_zone")}${facts.length > 0 && ` · ${facts.join(" · ")}`}</p>
    ${radar.entity && html`<p class="radar-facts"><code>${radar.entity}</code></p>`}
    ${radar.lamp && html`<div class="group-title"><span>${t("lamp.title")}</span></div><${LampCard} radar=${radar} />`}
    <div class="group-title"><span>${t("bands.history")}</span></div>
    <${History} radar=${radar} />
  `;
}

/** Choose the bands of the zone, how long it waits before saying nobody, how sensitive it is, and its tab's name. */
export function BandsEditor({ radar, onDone }) {
  const [on, setOn] = useState(() => new Set(radar.bands.filter((band) => band.enabled).map((band) => band.id)));
  const [delay, setDelay] = useState(radar.delay ?? 60);
  const [sensitivity, setSensitivity] = useState(radar.sensitivity ?? 0);
  const [label, setLabel] = useState(radar.label || "");
  const [saving, setSaving] = useState(false);
  const bands = radar.bands.map((band) => ({ ...band, enabled: on.has(band.id) }));

  const toggle = (id) => {
    const next = new Set(on);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setOn(next);
  };

  const bandsChanged = radar.bands.some((band) => band.enabled !== on.has(band.id));
  const changed = bandsChanged || delay !== radar.delay || sensitivity !== radar.sensitivity || label.trim() !== (radar.label || "");

  const save = async () => {
    if (on.size === 0) {
      toast(t("bands.need_one"));
      return;
    }
    setSaving(true);
    try {
      if (bandsChanged) {
        await request("radar", { action: "bands", radar: radar.id, bands: [...on].sort((a, b) => a - b) });
      }
      const settings = {};
      if (delay !== radar.delay) settings.delay = delay;
      if (sensitivity !== radar.sensitivity) settings.sensitivity = sensitivity;
      if (Object.keys(settings).length) await request("radar", { action: "settings", radar: radar.id, ...settings });
      if (label.trim() !== (radar.label || "")) await request("radar", { action: "label", radar: radar.id, label });
      // The editor stays open: stand in the zone and watch whether it sees you.
      toast(t("bands.saved"));
    } catch (error) {
      toast(error.message);
    } finally {
      setSaving(false);
    }
  };

  const learn = () =>
    request("radar", { action: "learn", radar: radar.id })
      .then(() => toast(t("radar.learning")))
      .catch((error) => toast(error.message));

  return html`
    <div class="radar-tools">
      <div class="radar-name">
        <input type="text" maxlength="24" placeholder=${t("radar.label_placeholder")} aria-label=${t("radar.label")} value=${label} onInput=${(event) => setLabel(event.currentTarget.value)} />
      </div>
      <${LiveBanner} radar=${radar} />
      <p class="radar-hint">${t("bands.hint")}</p>
    </div>
    <div class=${`radar-frame bands-frame${radar.occupied ? " occupied" : ""}`}><${Fan} radar=${radar} bands=${bands} onToggle=${toggle} /></div>
    ${bandsChanged && html`<p class="bands-pending">${t("bands.pending", { zone: zoneText(radar.bands) || "–" })}</p>`}
    <div class="radar-layers bands-chips" role="group" aria-label=${t("bands.title")}>
      ${bands.map(
        (band) => html`<button type="button" class="chip" aria-pressed=${String(band.enabled)} style=${{ "--chip": ZONE_COLOR }} onClick=${() => toggle(band.id)}>
          <span class="swatch"></span>${metres(band.from)}–${metres(band.to)} m
        </button>`,
      )}
    </div>
    <p class="radar-facts">${on.size ? t("bands.zone_is", { zone: zoneText(bands) }) : t("bands.need_one")}</p>
    <div class="group-title"><span>${t("bands.delay")}</span></div>
    <div class="seg bands-delays" role="radiogroup" aria-label=${t("bands.delay")}>
      ${DELAYS.map(
        (seconds) => html`<button type="button" role="radio" aria-checked=${String(delay === seconds)} aria-pressed=${String(delay === seconds)} onClick=${() => setDelay(seconds)}>
          ${seconds < 60 ? `${seconds} s` : `${seconds / 60} min`}
        </button>`,
      )}
    </div>
    <p class="radar-hint">${t("bands.delay_hint")}</p>
    ${radar.lamp &&
    html`<div class="group-title"><span>${t("lamp.which")}</span></div>
      <${Pills} wrap label=${t("lamp.which")} value=${radar.lamp.light || ""}
        onChange=${(light) => request("radar", { action: "lamp", radar: radar.id, light }).catch((error) => toast(error.message))}
        options=${[{ value: "", label: t("lamp.no_light") }, ...(radar.lamp.choices || []).map((light) => ({ value: light.id, label: light.name, icon: "bulb" }))]} />
      <p class="radar-hint">${t(radar.lamp.kind === "room" ? "lamp.which_hint_room" : "lamp.which_hint")}</p>`}
    <div class="group-title"><span>${t("bands.sensitivity")}</span></div>
    <${Bar} value=${sensitivity} min=${-6} max=${6} step=${1} unit="" name=${t("bands.sensitivity")} label=${t("bands.sensitivity")} onCommit=${setSensitivity} />
    <p class="radar-hint">${t("bands.sensitivity_hint")}</p>
    <div class="radar-actions">
      <button type="button" class="btn" onClick=${onDone} disabled=${saving}>${t(changed ? "radar.cancel" : "bands.done")}</button>
      <button type="button" class="btn" onClick=${learn} disabled=${saving} title=${t("radar.learn_hint")}><${Icon} name="refresh" />${t("radar.learn")}</button>
      <span class="grow"></span>
      <button type="button" class="btn primary" onClick=${save} disabled=${saving || !changed}><${Icon} name="check" />${t(saving ? "radar.saving" : "radar.save")}</button>
    </div>
  `;
}
