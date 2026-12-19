// Life's glances: what is going on in the house right now, one strip each, and only while it is worth
// a look. The robot while it cleans or needs somebody, an appliance while it runs, the TV while it is
// on, the lights or the heating left on with nobody at home, the series with a new episode once the
// day's work is done, the matches one asked to be reminded of, and the shopping list while it has something. Each leads to its place in Casa
// (or Compra), where all of it is; nothing here shows when it would only say that all is quiet.

import { html } from "../../vendor/preact-htm.js";
import { useStripMenu } from "./quick-actions.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { call, store } from "../store.js";
import { applianceNow, applianceSummary } from "./appliances.js";
import "../strings-casa.js";
import { freshShows, openTv, tvsOf } from "./casa.js";
import { dropReminder, remindersAhead, reminderSub } from "./reminders.js";
import { RobotStrip, robotNow } from "./robot.js";
import { ShoppingGlance } from "./shopping.js";
import { tvNow, tvSummary } from "./tv.js";
import { askPane } from "./tv-guide.js";
import { appLabel } from "./tv-brands.js";

/** The cover of what plays: the app's own picture, else the series' poster (as tv.js draws it). */
const artOf = (playing) => (playing?.picture ? `api/tv/art/${playing.entity}?v=${encodeURIComponent(playing.picture)}` : playing?.poster || null);

function Strip({ tone, icon, art, title, sub, label, onClick, progress = null, action = null, menu = null }) {
  const [hold, floating, holds] = useStripMenu(menu);
  return html`<div class=${`now-strip ${tone}${holds ? " holds" : ""}`}>
    <button type="button" class="now-strip-main" aria-label=${label} title=${holds ? `${label} · ${t("life.menu.hold")}` : label}
      aria-haspopup=${holds ? "menu" : null} ...${hold} onClick=${onClick}>
      <span class="now-strip-icon">${art ? html`<img src=${art} alt="" loading="lazy" />` : html`<${Icon} name=${icon} />`}</span>
      <span class="now-strip-text"><b>${title}</b><small>${sub}</small></span>
      ${progress != null && html`<span class="now-strip-bar" style=${{ "--p": `${Math.min(100, progress)}%` }}><i></i></span>`}
      ${!action && html`<${Icon} name="chevron" />`}
    </button>
    ${action}
    ${floating}
  </div>`;
}

/** Evenings and weekends are when a new episode is news; the rest of the time the TV tab keeps its dot. */
const tvTime = (date) => date.getHours() >= 17 || date.getHours() < 3 || date.getDay() === 0 || date.getDay() === 6;

/** Washer, dishwasher, oven…: while they run or pause, with their program and what is left. */
function ApplianceGlance({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  return html`<${Strip}
    tone="appliance"
    icon=${appliance.kind}
    title=${appliance.name}
    sub=${applianceSummary(appliance, now)}
    progress=${now.running ? now.progress : null}
    label=${appliance.name}
    onClick=${() => onOpen(appliance.id)}
    menu=${[
      { id: "open", label: t("life.menu.details"), icon: appliance.kind, place: applianceSummary(appliance, now), run: () => onOpen(appliance.id) },
      { id: "casa", label: t("life.menu.casa"), icon: "home", run: () => (location.hash = "#/casa") },
    ]}
  />`;
}

/** Lights or heating left on with nobody at home: one tap turns the lights off; the heating leads to Casa. */
function AwayGlance({ home }) {
  const lights = home.lightsOn;
  const climates = home.climatesActive;
  if (!lights.length && !climates.length) return null;
  const parts = [
    lights.length ? (lights.length === 1 ? t("life.away.light") : t("life.away.lights", { n: lights.length })) : null,
    climates.length ? t("life.away.climate", { n: climates.length }) : null,
  ].filter(Boolean);
  return html`<${Strip}
    tone="away"
    icon="walk"
    title=${t("life.away.title")}
    sub=${parts.join(" · ")}
    label=${t("life.away.open")}
    onClick=${() => (location.hash = "#/casa")}
    menu=${[
      lights.length > 0 && { id: "lights", label: t("life.menu.lights_off"), icon: "bulb", place: parts[0], run: () => call("light", "turn_off", lights.map((light) => light.id)) },
      climates.length > 0 && {
        id: "climate",
        label: t("life.menu.climate_off"),
        icon: "thermo",
        kind: "clima",
        place: climates.map((climate) => climate.name).join(", "),
        run: () => call("climate", "set_hvac_mode", climates.map((climate) => climate.id), { hvac_mode: "off" }),
      },
      lights.length > 0 && climates.length > 0 && {
        id: "all",
        label: t("life.menu.all_off"),
        icon: "power",
        run: () => {
          call("light", "turn_off", lights.map((light) => light.id));
          call("climate", "set_hvac_mode", climates.map((climate) => climate.id), { hvac_mode: "off" });
        },
      },
      { id: "casa", label: t("life.away.open"), icon: "home", run: () => (location.hash = "#/casa") },
    ]}
    action=${lights.length > 0 &&
    html`<button type="button" class="btn small now-strip-act" onClick=${() => call("light", "turn_off", lights.map((light) => light.id))}>
      <${Icon} name="power" />${t("life.away.off")}
    </button>`}
  />`;
}

/** "Netflix · T2 · E5", and whether it is paused. */
const playingLine = (playing) =>
  [
    appLabel(playing.app),
    playing.season != null ? t("tv.season", { n: playing.season }) : null,
    playing.episode != null ? t("tv.episode", { n: playing.episode }) : null,
    playing.state === "paused" ? t("tv.paused") : null,
  ]
    .filter(Boolean)
    .join(" · ");

function TvGlance({ tv }) {
  const now = tvNow(tv);
  const playing = now.onBox && now.playing && (now.playing.series || now.playing.title) ? now.playing : null;
  const box = now.onBox && now.playing ? now.playing.entity : null;
  const paused = now.playing?.state === "paused";
  const media = tv.roles.media;
  const toggle = box && html`<button type="button" class="round now-strip-round" aria-label=${t(paused ? "life.menu.play" : "life.menu.pause")}
    onClick=${() => call("media_player", "media_play_pause", box)}><${Icon} name=${paused ? "play" : "pause"} /></button>`;
  return html`<${Strip}
    action=${toggle}
    menu=${[
      box && { id: "pp", label: t(paused ? "life.menu.play" : "life.menu.pause"), icon: paused ? "play" : "pause", run: () => call("media_player", "media_play_pause", box) },
      { id: "up", label: t("life.menu.louder"), icon: "volume", run: () => call("media_player", "volume_up", media) },
      { id: "down", label: t("life.menu.quieter"), icon: "minus", run: () => call("media_player", "volume_down", media) },
      { id: "remote", label: t("life.menu.remote"), icon: "remote", place: tv.name, run: () => openTv(tv.id) },
      { id: "off", label: t("life.menu.tv_off"), icon: "power", run: () => call("media_player", "turn_off", media) },
    ]}
    tone=${playing?.state === "playing" ? "tv live" : "tv"}
    icon="tv"
    art=${playing && artOf(playing)}
    title=${playing ? playing.series || playing.title : tv.name}
    sub=${playing ? playingLine(playing) : tvSummary(tv)}
    label=${t("life.tv.open")}
    onClick=${() => openTv(tv.id)}
  />`;
}

function FreshGlance({ shows }) {
  const first = shows[0];
  const open = () => {
    const tv = tvsOf().find((item) => !first.tv || item.id === first.tv);
    if (tv) openTv(tv.id);
    else location.hash = "#/casa/tv";
  };
  const name = first.name || first.title || first.series;
  return html`<${Strip}
    tone="fresh"
    icon="sparkles"
    art=${first.poster || first.art || null}
    title=${shows.length === 1 ? t("life.fresh.one", { name }) : t("life.fresh.many", { n: shows.length })}
    sub=${shows.length === 1 ? t("life.fresh.sub") : shows.map((show) => show.name || show.title || show.series).join(", ")}
    label=${t("life.tv.open")}
    onClick=${open}
    menu=${[
      { id: "open", label: t("life.tv.open"), icon: "tv", run: open },
      ...tvsOf()
        .filter((tv) => !tvNow(tv).on)
        .slice(0, 1)
        .map((tv) => ({ id: "on", label: t("life.menu.tv_on"), icon: "power", place: tv.name, run: () => call("media_player", "turn_on", tv.roles.media) })),
    ]}
  />`;
}

/** A match one asked to be reminded of (reminders.js): when it is, and a tap opens «Esports» to watch it. */
function ReminderGlance({ item, now }) {
  const live = item.start * 1000 <= now;
  const watch = () => {
    const tvs = tvsOf();
    const tv = tvs.find((one) => tvNow(one).on) || tvs[0];
    if (!tv) return;
    askPane(tv.id, "esports");
    openTv(tv.id);
  };
  return html`<${Strip}
    tone=${live ? "remind live" : "remind"}
    icon="bell"
    title=${item.title}
    sub=${reminderSub(item, now)}
    label=${t("remind.open")}
    onClick=${watch}
    menu=${[
      tvsOf().length > 0 && { id: "watch", label: t("life.menu.watch"), icon: "tv", run: watch },
      { id: "drop", label: t("remind.drop"), icon: "x", run: () => dropReminder(item.key) },
    ]}
  />`;
}

/** Nobody at home, as far as Atalaya can tell: the count of people (owners see it), else nobody known at home. */
export function nobodyHome(home) {
  if (home.household) return home.household.total === 0;
  const people = [home.me, ...home.others].filter(Boolean);
  return people.length > 0 && people.every((person) => person.state.s === "not_home");
}

export function NowGlances({ home, now, onOpenAppliance }) {
  const robots = (store.vacuums || []).filter((robot) => {
    const state = robotNow(robot);
    return state.busy || state.phase === "error" || (store.robotKeeper[robot.id]?.notices?.length || 0) > 0;
  });
  const busy = (store.appliances || []).filter((item) => {
    if (item.kind === "tv") return false;
    const state = applianceNow(item);
    return state.running || state.paused;
  });
  const tvs = tvsOf().filter((tv) => tvNow(tv).on);
  const fresh = tvsOf().length && !tvs.length && tvTime(now) ? freshShows() : [];
  const away = nobodyHome(home);
  const reminders = remindersAhead(now.getTime()).slice(0, 2);
  // The list keeps a row of its own, wide enough for its emojis; the others share theirs.
  return html`<div class="life-glances">
    ${(robots.length > 0 || busy.length > 0 || tvs.length > 0 || fresh.length > 0 || reminders.length > 0 || away) &&
    html`<div class="life-now">
      ${away && html`<${AwayGlance} home=${home} />`}
      ${robots.map((robot) => html`<${RobotStrip} key=${robot.id} robot=${robot} />`)}
      ${busy.map((item) => html`<${ApplianceGlance} key=${item.id} appliance=${item} onOpen=${onOpenAppliance} />`)}
      ${tvs.map((tv) => html`<${TvGlance} key=${tv.id} tv=${tv} />`)}
      ${fresh.length > 0 && html`<${FreshGlance} shows=${fresh} />`}
      ${reminders.map((item) => html`<${ReminderGlance} key=${item.key} item=${item} now=${now.getTime()} />`)}
    </div>`}
    <${ShoppingGlance} />
  </div>`;
}
