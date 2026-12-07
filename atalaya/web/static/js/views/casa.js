// Casa: the house's own things, in panels behind a glass switch at the top (panels.js). «Clima» is
// the 3D model, the temperatures, the units and the plan; «TV» the whole TV, as its sheet has it;
// «Robot» the robot's page; «Interfono» the intercom with every room that has a speaker. A panel
// shows up only when the house has what it is about. Life (home.js) keeps a glance of each, and
// its glances lead here.

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { degrees, t } from "../i18n.js";
import { PanelBody, PanelSwitch, usePanel } from "../panels.js";
import { readPref, store, writePref } from "../store.js";
import "../strings-casa.js";
import { IntercomPage } from "./announce.js";
import { ApplianceEnergy } from "./appliances.js";
import { ClimateView } from "./climate.js";
import { RobotView, robotSummary } from "./robot.js";
import { TvControls, tvNow, tvSummary } from "./tv.js";

const TV_PREF = "casa.tv"; // the TV last chosen, when there is more than one

const PANELS = [
  { id: "", title: "casa.climate", icon: "thermo", tone: "heat" },
  { id: "tv", title: "casa.tv", icon: "tv" },
  { id: "robot", title: "casa.robot", icon: "robot", tone: "ok" },
  { id: "interfono", title: "casa.intercom", icon: "speaker" },
];

export const tvsOf = () => (store.appliances || []).filter((appliance) => appliance.kind === "tv");

/** What the robots need from somebody: no water, an error, a clean that did not start (robot_keeper.py). */
export const robotNeeds = () => Object.values(store.robotKeeper || {}).reduce((sum, keeper) => sum + (keeper.notices?.length || 0), 0);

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
export function openTv(id) {
  writePref(TV_PREF, id);
  location.hash = "#/casa/tv";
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

/** The TV as a page: its name (or a chip per TV, when there are several) and everything its sheet has. */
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
      : html`<header class="casa-head"><h2>${tv.name}</h2></header>`}
    <div class="card casa-tv-body">
      <${TvControls} key=${tv.id} appliance=${tv} energy=${html`<${ApplianceEnergy} appliance=${tv} />`} />
    </div>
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

/**
 * The panels this house has, each with its live figure and its badge: the switch at the top of Casa
 * draws them, and holding Casa in the navigation lists them (quick-actions.js).
 */
export function casaPanels(home) {
  const tvs = tvsOf();
  const robots = store.vacuums || [];
  const speakers = store.announce.rooms.length;
  const has = { "": true, tv: tvs.length > 0, robot: robots.length > 0, interfono: speakers > 0 };
  const needs = robotNeeds();
  const fresh = tvs.length ? freshShows().length : 0;
  const tvOn = tvs.find((item) => tvNow(item).on);
  const hints = {
    "": climateHint(home),
    tv: tvs.length ? tvSummary(tvOn || tvs[0]) : "",
    robot: robots.length ? robotSummary(robots[0]) : "",
    interfono: speakers === 1 ? t("casa.hint.speakers.one") : t("casa.hint.speakers", { n: speakers }),
  };
  const badges = {
    tv: fresh > 0 ? { tone: "ok", label: t("casa.fresh") } : null,
    robot: needs > 0 ? { text: count(needs), tone: "warn", label: t("robot.needs", { n: needs }) } : null,
  };
  return PANELS.filter((item) => has[item.id]).map((item) => ({ ...item, title: t(item.title), hint: hints[item.id], badge: badges[item.id] }));
}

export function CasaView({ home, onOpenRoom }) {
  const tvs = tvsOf();
  const panels = casaPanels(home);
  const panel = usePanel(panels);
  const id = panels.some((item) => item.id === panel.id) ? panel.id : "";
  const body =
    id === "tv"
      ? html`<${TvPanel} tvs=${tvs} />`
      : id === "robot"
        ? html`<${RobotView} />`
        : id === "interfono"
          ? html`<${IntercomPage} />`
          : html`<${ClimateView} home=${home} onOpenRoom=${onOpenRoom} />`;
  // A house with nothing but its climate needs no switch.
  if (panels.length === 1) return body;
  return html`
    <${PanelSwitch} route="casa" panels=${panels} current=${id} label=${t("tab.home")} />
    <${PanelBody} id=${id} step=${panel.step}>${body}<//>
  `;
}
