// Casa: the house's own things, in panels behind a glass switch at the top (panels.js). «Clima» is
// the 3D model, the temperatures, the units and the plan; «TV» the whole TV, as its sheet has it,
// with the PC plugged into it and the esports to watch on it (tv.js, pc.js, esports.js);
// «Tools» a hub of tiles for everything else: Spotify, the podcasts, the robot and the intercom open their page under it
// (#/casa/tools/robot), the oven, the washer and the rest their sheet. A panel shows up only when
// the house has what it is about. Life (home.js) keeps a glance of each, and its glances lead here.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { appliancePrefix, casaShortcuts, recentCasaPage } from "../casa-shortcuts.js";
import { Icon } from "../icons.js";
import { degrees, t } from "../i18n.js";
import { PanelBody, PanelHub, PanelSwitch, SubpanelBack, openSubpanel, usePanel, useSubpanel } from "../panels.js";
import { readPref, store, writePref } from "../store.js";
import "../strings-casa.js";
import { IntercomPage } from "./announce.js";
import { ApplianceEnergy, applianceNow, applianceSummary, appliancesByRoom } from "./appliances.js";
import { ClimateView } from "./climate.js";
import { Nutrition, canSeeNutrition } from "../nutrition/page.js";
import { WorkExpenses, canSeeExpenses } from "./expenses.js";
import { GameShelf, canSeeShelf } from "./shelf.js";
import { Songbook } from "./songs.js";
import { MusicStudio } from "./music.js";
import { playingPodcast, PodcastsPane } from "./podcasts.js";
import { AddPc } from "./pc.js";
import { OwnTools } from "./own-tools.js";
import { casaActions } from "./quick-actions.js";
import { RobotView, robotNow, robotSummary } from "./robot.js";
import { TvControls, tvNow, tvSummary } from "./tv.js";

const TV_PREF = "casa.tv"; // the TV last chosen, when there is more than one

const PANELS = [
  { id: "", title: "casa.climate", icon: "thermo", tone: "heat" },
  { id: "tv", title: "casa.tv", icon: "tv" },
  { id: "tools", title: "casa.devices", icon: "grid" },
];
const HUB = "casa/tools";

// The glow of a busy tile, as "r g b": the robot cleaning, something that heats, anything else running.
const GLOW = { ok: "23 153 106", warn: "226 85 43", heat: "232 89 31", run: "37 99 235" };

export const tvsOf = () => (store.appliances || []).filter((appliance) => appliance.kind === "tv");
/** The appliances that are not a TV (the TV has its own panel). */
const othersOf = () => (store.appliances || []).filter((appliance) => appliance.kind !== "tv");

/** What the robots need from somebody: no water, an error, a clean that did not start (robot_keeper.py). */
export const robotNeeds = () => Object.values(store.robotKeeper || {}).reduce((sum, keeper) => sum + (keeper.notices?.length || 0), 0);

/** The first thing a robot needs from somebody, in a few words («Sin agua limpia»), or null. */
const robotNotice = (robot) => {
  const notice = robot && store.robotKeeper?.[robot.id]?.notices?.[0];
  return notice ? t(`robot.notice.${notice.kind}`) : null;
};

const showName = (show) => show?.name || show?.title || show?.series || null;

/**
 * The series with an episode out that nobody has watched yet: the ones followed (store.tracked) and
 * the ones watched lately that know of a new one (store.watched, `fresh` episodes), once each.
 */
export function freshShows() {
  const seen = new Set();
  return [...(store.tracked || []).filter((show) => show?.fresh), ...(store.watched || []).filter((show) => show?.fresh > 0)].filter((show) => {
    const name = showName(show);
    if (!name || seen.has(name)) return false;
    seen.add(name);
    return true;
  });
}

/** Open a TV in Casa's TV panel: it becomes the one shown there. */
export function openTv(id, { replace = false } = {}) {
  writePref(TV_PREF, id);
  if (replace) location.replace("#/casa/tv");
  else location.hash = "#/casa/tv";
}

/** Which TV the panel shows: the one chosen last, else the one that is on, else the first. */
function useChosenTv(tvs) {
  const [chosen, setChosen] = useState(() => readPref(TV_PREF));
  const tv = tvs.find((item) => item.id === chosen) || tvs.find((item) => tvNow(item).on) || tvs[0] || null;
  const choose = (id) => {
    writePref(TV_PREF, id);
    setChosen(id);
  };
  return [tv, choose];
}

/** The TV as a page: everything its sheet has, its tabs first (a chip per TV above them when there are several). */
function TvPanel({ tvs }) {
  const [tv, choose] = useChosenTv(tvs);
  if (!tv) return html`<div class="card empty casa-empty"><${Icon} name="tv" /><span>${t("casa.tv.none")}</span></div>`;
  return html`<div class="casa-tv">
    ${tvs.length > 1
      ? html`<div class="chips casa-tv-pick" role="group" aria-label=${t("casa.tv.pick")}>
          ${tvs.map(
            (item) => html`<button type="button" key=${item.id} class="chip" aria-pressed=${String(item.id === tv.id)} onClick=${() => choose(item.id)}>
              <${Icon} name="tv" />${item.name}
            </button>`,
          )}
        </div>`
      : null}
    <div class="card casa-tv-body">
      <${TvControls} key=${tv.id} appliance=${tv} energy=${html`<${ApplianceEnergy} appliance=${tv} />`} />
    </div>
    <${AddPc} />
  </div>`;
}

const count = (n) => (n > 9 ? "9+" : String(n));

/** "21,5° dentro", or "21,5° · 2 en marcha" while something heats or cools. */
function climateHint(home) {
  const running = home.climatesActive.length;
  if (home.indoorAverage == null) return running ? t("casa.hint.running", { n: running }) : "";
  const deg = degrees(home.indoorAverage);
  return running ? `${deg} · ${t("casa.hint.running", { n: running })}` : t("casa.hint.inside", { deg });
}

/** What Tools says in the switch: what is running, else what the robot is up to, else how many there are. */
function devicesHint(robots, others) {
  const running = others.filter((item) => applianceNow(item).running).length;
  if (running) return t("casa.hint.running", { n: running });
  const busy = robots.find((robot) => robotNow(robot).busy);
  if (busy) return robotSummary(busy);
  const n = devicePages().length + others.length;
  return n === 1 ? t("casa.hint.devices.one") : t("casa.hint.devices", { n });
}

/**
 * The panels this house has, each with its live figure and its badge: the switch at the top of Casa
 * draws them. Holding Casa picks the shortcuts from these and the pages in Tools.
 */
export function casaPanels(home) {
  const tvs = tvsOf();
  const others = othersOf();
  const robots = store.vacuums || [];
  const has = { "": true, tv: tvs.length > 0, tools: true };
  const needs = robotNeeds();
  const fresh = tvs.length ? freshShows().length : 0;
  const tvOn = tvs.find((item) => tvNow(item).on);
  const hints = {
    "": climateHint(home),
    tv: tvs.length ? tvSummary(tvOn || tvs[0]) : "",
    tools: devicesHint(robots, others),
  };
  const badges = {
    tv: fresh > 0 ? { tone: "ok", label: t("casa.fresh") } : null,
    tools: needs > 0 ? { text: count(needs), tone: "warn", label: t("robot.needs", { n: needs }) } : null,
  };
  return PANELS.filter((item) => has[item.id]).map((item) => ({ ...item, title: t(item.title), hint: hints[item.id], badge: badges[item.id] }));
}

/** Tools' tiles by what they are for; the appliances go with the house. */
const GROUPS = [
  { id: "music", title: "casa.group.music" },
  { id: "personal", title: "casa.group.personal" },
  { id: "own" }, // the visitor's own links and webs (own-tools.js)
  { id: "home", title: "casa.group.home" },
];

/** All available Tools pages, including those outside Casa’s four shortcuts, each in its group. */
export function devicePages() {
  const robots = store.vacuums || [];
  const speakers = store.announce.rooms.length;
  const needs = robotNeeds();
  return [
    { id: "tools/spotify", group: "music", title: "Spotify", icon: "spotify", hint: t("casa.spotify") },
    { id: "tools/podcasts", group: "music", title: t("casa.podcasts"), icon: "headphones", hint: t("casa.podcasts.hint") },
    { id: "tools/canciones", group: "music", title: t("casa.songs"), icon: "note", hint: t("casa.songs.hint") },
    canSeeNutrition() && { id: "tools/nutrition", group: "personal", title: "Nutrition", icon: "pulse", hint: "Comidas · Deporte · Peso" },
    canSeeExpenses() && { id: "tools/gastos", group: "personal", title: "Hojas de gastos", icon: "receipt", hint: "Trabajo · Excel" },
    canSeeShelf() && { id: "tools/juegos", group: "personal", title: "Juegos físicos", icon: "gamepad", hint: "Archivo · Precios · Venta" },
    robots.length > 0 && {
      id: "tools/robot",
      group: "home",
      title: robots.length === 1 ? robots[0].name : t("casa.robot"),
      icon: "robot",
      hint: robotNotice(robots[0]) || robotSummary(robots[0]),
      badge: needs > 0 ? { text: count(needs), tone: "warn", label: t("robot.needs", { n: needs }) } : null,
    },
    speakers > 0 && {
      id: "tools/interfono",
      group: "home",
      title: t("casa.intercom"),
      icon: "speaker",
      hint: speakers === 1 ? t("casa.hint.speakers.one") : t("casa.hint.speakers", { n: speakers }),
    },
  ].filter(Boolean);
}

const LAST = "casa.lastShortcut";
let climateTimer;

export function rememberAppliance(id) {
  clearTimeout(climateTimer);
  writePref(LAST, appliancePrefix + id);
}

export function useLastCasaPage(loaded) {
  useEffect(() => {
    if (!loaded) return;
    function remember() {
      clearTimeout(climateTimer);
      const id = recentCasaPage(location.hash);
      if (id === null) return;
      // Just passing through Casa on the way to Tools should not displace the last tool.
      if (id === "") climateTimer = setTimeout(() => writePref(LAST, id), 2500);
      else writePref(LAST, id);
    }
    remember();
    addEventListener("hashchange", remember);
    return () => { clearTimeout(climateTimer); removeEventListener("hashchange", remember); };
  }, [loaded]);
}

export function casaQuickPages(home) {
  const podcast = playingPodcast();
  const spotify = Object.entries(store.states).some(([id, state]) => id.startsWith("media_player.") &&
    state.s === "playing" && /spotify/i.test([id, state.a?.app_name, state.a?.source, state.a?.media_content_id].join(" ")));
  const climate = home.climatesActive.some(item => ["heating", "cooling"].includes(item.state.a?.hvac_action));
  const pages = [...casaPanels(home), ...devicePages()].map(page => {
    if (page.id === "tools/robot") return { ...page, title: t("casa.robot") };
    if (page.id === "tools/podcasts" && podcast) return { ...page, priority: 3, hint: podcast.title };
    if (page.id === "tools/spotify" && spotify) return { ...page, priority: 3 };
    if (page.id === "" && climate) return { ...page, priority: 1 };
    return page;
  });
  for (const item of othersOf()) {
    const now = applianceNow(item);
    pages.push({ id: appliancePrefix + item.id, icon: item.kind, title: item.name, hint: applianceSummary(item, now),
      priority: now.state === "error" ? 4 : now.running ? 2 : 0 });
  }
  return casaShortcuts(pages, readPref(LAST));
}

/** Tools' hub: tiles in groups, those with a page of their own first and then one per appliance (its sheet). */
function DevicesHub({ home, onOpenAppliance }) {
  const robots = store.vacuums || [];
  const placeOf = new Map(appliancesByRoom(home.rooms).flatMap((group) => group.items.map((item) => [item.id, group.name])));
  const pages = devicePages().map((page) => {
    const sub = page.id.split("/")[1];
    const robot = sub === "robot" ? robotNow(robots[0]) : null;
    return {
      ...page,
      id: sub,
      kind: sub,
      glow: robot ? (page.badge || robot.phase === "error" ? GLOW.warn : robot.busy ? GLOW.ok : null) : null,
      progress: robot?.busy ? robot.progress : null,
      onOpen: () => openSubpanel(HUB, sub),
    };
  });
  const appliances = othersOf().map((appliance) => {
    const now = applianceNow(appliance);
    return {
      id: appliance.id,
      group: "home",
      title: appliance.name,
      icon: appliance.kind,
      kind: appliance.kind,
      hint: applianceSummary(appliance, now),
      place: placeOf.get(appliance.id),
      glow: now.running ? (["oven", "hob"].includes(appliance.kind) ? GLOW.heat : GLOW.run) : null,
      progress: now.running ? now.progress : null,
      off: now.off && appliance.kind !== "thermomix", // the Thermomix is its list here, never "off"
      onOpen: () => onOpenAppliance(appliance.id),
    };
  });
  // A page of the server's own (reports.py), private to him: it leaves the app, and its link comes back.
  const reports = store.viewer.person === "person.geraitor" && store.mode !== "demo"
    ? [{ id: "informes", group: "personal", title: "Assets", icon: "receipt", kind: "informes", hint: "Informes y archivos por proyecto",
        onOpen: () => location.assign("/assets/") }] : [];
  const tiles = [...pages, ...reports, ...appliances];
  if (!tiles.length) return html`<div class="card empty casa-empty"><${Icon} name="grid" /><span>${t("casa.devices.none")}</span></div>`;
  return html`<div class="hub-groups">
    ${GROUPS.map((group) => ({ ...group, tiles: tiles.filter((tile) => tile.group === group.id) }))
      .filter((group) => group.tiles.length > 0 || group.id === "own")
      .map((group) => group.id === "own" ? html`<${OwnTools} key="own" />` : html`<section key=${group.id} aria-label=${t(group.title)}>
        <h2 class="hub-title">${t(group.title)}</h2>
        <${PanelHub} tiles=${group.tiles} label=${t(group.title)} />
      </section>`)}
  </div>`;
}

/** Tools: its hub, or the page of one of its tiles with a way back to the hub. */
function DevicesPanel({ home, onOpenAppliance }) {
  const sub = useSubpanel();
  const page =
    sub === "spotify" ? html`<${MusicStudio} />` :
    sub === "nutrition" ? (canSeeNutrition() ? html`<${Nutrition} />`
      : html`<div class="card empty">Abre Nutrition desde un dispositivo vinculado a tu perfil.</div>`) :
    sub === "gastos" ? (canSeeExpenses() ? html`<${WorkExpenses} />`
      : html`<div class="card empty">Las hojas de gastos son privadas. Abre este enlace en el dispositivo vinculado al perfil de propietario de Atalaya.</div>`) :
    sub === "juegos" ? (canSeeShelf() ? html`<${GameShelf} />`
      : html`<div class="card empty">La estantería de juegos es privada. Ábrela en un dispositivo del propietario de Atalaya.</div>`) :
    sub === "podcasts" ? html`<${PodcastsPane} />` :
    sub === "canciones" ? html`<${Songbook} />` :
    sub === "robot" && (store.vacuums || []).length
      ? html`<${RobotView} />`
      : sub === "interfono" && store.announce.rooms.length
        ? html`<${IntercomPage} />`
        : null;
  if (!page) return html`<${DevicesHub} home=${home} onOpenAppliance=${onOpenAppliance} />`;
  return html`<div class="sub-page" key=${sub}>
    <${SubpanelBack} base=${HUB} label=${t("casa.devices")} />
    ${page}
  </div>`;
}

export function CasaView({ home, onOpenRoom, onOpenAppliance }) {
  const tvs = tvsOf();
  const panels = casaPanels(home);
  const panel = usePanel(panels);
  // The PC had a panel of its own once: it is part of its TV now, and old links land there.
  useEffect(() => {
    if (/^#\/casa\/pc\b/.test(location.hash)) location.replace("#/casa/tv");
  }, []);
  const id = panels.some((item) => item.id === panel.id) ? panel.id : "";
  const body =
    id === "tv"
      ? html`<${TvPanel} tvs=${tvs} />`
      : id === "tools"
        ? html`<${DevicesPanel} home=${home} onOpenAppliance=${onOpenAppliance} />`
        : html`<${ClimateView} home=${home} onOpenRoom=${onOpenRoom} />`;
  // A house with nothing but its climate needs no switch.
  if (panels.length === 1) return body;
  // Holding Tools still offers every page.
  const holds = { tools: casaActions(devicePages()) };
  return html`
    <${PanelSwitch} route="casa" panels=${panels} current=${id} label=${t("tab.home")} holds=${holds} />
    <${PanelBody} id=${id} step=${panel.step}>${body}<//>
  `;
}
