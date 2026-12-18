// A party guest's Atalaya (guests.py): three tabs and nothing else. «Casa» is the house's own 3D map
// (house.js, the same one Casa › Clima shows, so whatever it comes to show shows here too), the rooms'
// temperatures in Clima's chart, and the rooms below, whose lights a tap switches; «TV» the TV's
// remote; «Spotify» the shared list, to search and add songs. The server sends a guest only what the
// map and the chart read and the TVs, and answers only what these three need.

import { html, useCallback, useEffect, useState } from "../../vendor/preact-htm.js";
import { useGlassNav } from "../glass-nav.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { buildHome } from "../model.js";
import { Spotify } from "../spotify.js";
import { effectiveLang, readPref, store, useStore, writePref } from "../store.js";
import "../strings-guest.js";
import { TemperatureCharts } from "./climate.js";
import { RoomPanel, RoomTile, skyOf } from "./home.js";
import { HouseView } from "./house.js";
import { TvControls, tvNow } from "./tv.js";

const TABS = [
  ["", "guest.tab.house", "home"],
  ["tv", "guest.tab.tv", "tv"],
  ["musica", "guest.tab.music", "spotify"],
];
const ROUTES = TABS.map(([path]) => path);
const TV_PREF = "guest.tv";

const routeOf = () => {
  const route = location.hash.replace(/^#\/?/, "").split("/")[0];
  return ROUTES.includes(route) ? route : "";
};
const roomKey = (room) => room.id || "other";
const until = (seconds) => new Date(seconds * 1000).toLocaleTimeString(effectiveLang(), { hour: "2-digit", minute: "2-digit" });

function Status() {
  const tone = store.link !== "open" ? "warn" : store.connected ? "ok" : "bad";
  const text = store.link !== "open" ? t(store.link === "connecting" ? "status.connecting" : "status.reconnecting") : "";
  return html`<span class="status" role="status" title=${text || t("status.live")}>
    <span class=${`dot ${tone}`}></span>${text && html`<span class="txt">${text}</span>`}
  </span>`;
}

/** A device of the house that followed the QR (or the demo's own browser): the way back to its own app. */
async function leave() {
  await fetch("api/event/leave", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", credentials: "same-origin" }).catch(() => {});
  location.reload();
}

/** «Casa»: a welcome under the sky of the moment, the 3D map, the temperatures, and the rooms that have lights. */
function GuestHouse({ home, onOpenRoom }) {
  const rooms = home.rooms.filter((room) => room.lights.length > 0);
  const lit = home.lightsOn.length;
  return html`
    <header class=${`hero guest-hero sky-${skyOf(home, new Date())}`}>
      <div class="hero-hello">
        <div class="hero-date">${store.guest.name} · ${t("guest.until", { time: until(store.guest.end) })}</div>
        <h1>${t("guest.welcome")}</h1>
        <p class="guest-lead">${t("guest.lead")}</p>
      </div>
    </header>
    ${store.floorplan?.plan && html`<${HouseView} home=${home} onOpenRoom=${onOpenRoom} />`}
    <${TemperatureCharts} home=${home} />
    ${rooms.length > 0
      ? html`<section class="life-rooms">
          <div class="section-head">
            <h2>${t("guest.rooms")}</h2>
            <span class="count">${lit === 0 ? t("tile.lights.off") : lit === 1 ? t("tile.lights.one") : t("tile.lights.many", { n: lit })}</span>
            <span class="grow"></span>
          </div>
          <div class="rooms">
            ${rooms.map((room) => html`<${RoomTile} key=${roomKey(room)} compact room=${room} onOpen=${() => onOpenRoom(roomKey(room))} onOpenAppliance=${() => {}} />`)}
          </div>
        </section>`
      : html`<div class="card empty"><${Icon} name="bulb" /><span>${t("guest.no_lights")}</span></div>`}
  `;
}

/** «TV»: the remote of the TV (a chip per TV above it when there are several). */
function GuestTv() {
  const tvs = (store.appliances || []).filter((item) => item.kind === "tv");
  const [chosen, setChosen] = useState(() => readPref(TV_PREF));
  const tv = tvs.find((item) => item.id === chosen) || tvs.find((item) => tvNow(item).on) || tvs[0];
  if (!tv) return html`<div class="card empty casa-empty"><${Icon} name="tv" /><span>${t("guest.no_tv")}</span></div>`;
  const choose = (id) => {
    writePref(TV_PREF, id);
    setChosen(id);
  };
  return html`<div class="casa-tv">
    ${tvs.length > 1 &&
    html`<div class="chips casa-tv-pick" role="group" aria-label=${t("casa.tv.pick")}>
      ${tvs.map(
        (item) => html`<button type="button" key=${item.id} class="chip" aria-pressed=${String(item.id === tv.id)} onClick=${() => choose(item.id)}>
          <${Icon} name="tv" />${item.name}
        </button>`,
      )}
    </div>`}
    <div class="card casa-tv-body"><${TvControls} key=${tv.id} appliance=${tv} /></div>
  </div>`;
}

export function GuestApp() {
  useStore();
  const [route, setRoute] = useState(routeOf);
  const [roomId, setRoomId] = useState(null);
  const closeRoom = useCallback(() => setRoomId(null), []);
  useEffect(() => {
    const onHash = () => {
      setRoute(routeOf());
      setRoomId(null);
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    document.title = `Atalaya · ${store.guest.name}`;
  }, [store.guest.name]);
  const home = buildHome(store);
  const room = roomId ? home.rooms.find((candidate) => roomKey(candidate) === roomId) : null;
  useEffect(() => {
    document.documentElement.style.overflow = room ? "hidden" : "";
  }, [!!room]);
  const navRef = useGlassNav(route, TABS.length);

  return html`
    <header class="topbar">
      <a class="brand" href="#/"><img class="logo" src="./static/icon.svg" alt="" width="36" height="36" /><span>Atalaya</span></a>
      <span class="spacer"></span>
      ${store.mode === "demo" && html`<span class="tag accent" title=${t("status.demo")}>Demo</span>`}
      ${(store.mode === "demo" || store.guest.leave) &&
      html`<button type="button" class="btn small" onClick=${leave}>${t("guest.leave")}</button>`}
      <${Status} />
    </header>
    <nav class="nav lg lg-tabbar lg-tabbar--inline" aria-label="Atalaya" ref=${navRef}>
      <span class="lg-indicator" aria-hidden="true"></span>
      ${TABS.map(
        ([path, label, icon]) => html`<a class="lg-tab" href=${`#/${path}`} title=${t(label)} aria-current=${route === path ? "page" : null}>
          <${Icon} name=${icon} class="icon lg-tab__icon" />
          <span class="lg-tab__label"><span>${t(label)}</span></span>
        </a>`,
      )}
    </nav>
    <main class="page guest-page">
      ${store.link === "open" && !store.connected && html`<div class="banner"><${Icon} name="alert" /><span>${t("status.ha_down")}</span></div>`}
      ${route === "" && html`<${GuestHouse} home=${home} onOpenRoom=${setRoomId} />`}
      ${route === "tv" && html`<${GuestTv} />`}
      ${route === "musica" && html`<${Spotify} lang=${effectiveLang()} guest />`}
    </main>
    ${room &&
    html`<${RoomPanel}
      room=${room}
      onClose=${closeRoom}
      onOpenAppliance=${() => {
        setRoomId(null);
        location.hash = "#/tv";
      }}
      onOpenRadar=${() => {}}
    />`}
    ${store.toast && html`<div class="toast" role="alert">${store.toast}</div>`}
  `;
}
