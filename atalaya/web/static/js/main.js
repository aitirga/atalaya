import { html, render, useCallback, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { buildHome } from "./model.js";
import { startLocation } from "./location.js";
import { applyTheme, connect, effectiveLang, isDark, setLang, toggleTheme, useStore } from "./store.js";
import { AutomationsView } from "./views/automations.js";
import { ClimateView } from "./views/climate.js";
import { HomeView, RoomPanel } from "./views/home.js";
import { IntegrationsView } from "./views/integrations.js";
import { NotificationsPanel } from "./views/notifications.js";
import { SystemView } from "./views/system.js";
import "./strings-assistant.js";
import "./strings-shopping.js";
import { ShoppingView } from "./views/shopping.js";
import { CompraView } from "./views/compra.js";
import "./strings-robot.js";
import "./strings-announce.js";
import { AppliancePanel } from "./views/appliances.js";
import { AssistantButton, AssistantPanel } from "./views/assistant.js";
import { RobotView } from "./views/robot.js";
import "./strings-house.js";
import "./strings-spending.js";
import { SpendingView } from "./views/spending.js";
import { CoverSheet, GO, INTERCOM, QuickMenu, compraActions, quickActions, useTabLongPress } from "./views/quick-actions.js";
import { loadSplit, splitHint } from "./views/split.js";
import { IntercomSheet } from "./views/announce.js";
import "./strings-radar.js";
import { RadarSheet } from "./views/radar.js";

// What you use every day is in the navigation; the rest sits behind the settings button.
const TABS = [
  ["", "tab.home", "home"],
  ["climate", "tab.climate", "thermo"], // the 3D model of the house opens it, when there is a floor plan
  ["compra", "tab.shopping", "cart"],
  ["robot", "tab.robot", "robot"], // only when there is one
  ["gasto", "tab.spending", "bolt"],
];
const SETTINGS = [
  ["system", "tab.system"],
  ["integrations", "tab.integrations"],
  ["automations", "tab.routines"],
];
const ROUTES = [...TABS, ...SETTINGS].map(([path]) => path);

const MOVED = { maqueta: "climate" }; // the model has its own place no more: it heads Clima
// Whole addresses that moved: the shared expenses were a panel of Gasto before they went to Compra.
const MOVED_PANELS = { "gasto/compartidos": "#/compra/gastos" };
const followMoved = () => {
  const target = MOVED_PANELS[location.hash.replace(/^#\/?/, "")];
  if (target) location.replace(target);
};
followMoved();

// A tab may have panels after it (#/gasto/compartidos, panels.js): the route is the first part.
const currentRoute = () => {
  const asked = location.hash.replace(/^#\/?/, "").split("/")[0];
  const route = MOVED[asked] ?? asked;
  return ROUTES.includes(route) ? route : "";
};

function Status({ store }) {
  const [tone, text] =
    store.link !== "open"
      ? ["warn", t(store.link === "connecting" ? "status.connecting" : "status.reconnecting")]
      : store.connected
        ? ["ok", ""]
        : ["bad", t("status.ha_down")];
  return html`<span class="status" role="status" title=${text || t("status.live")}>
    <span class=${`dot ${tone}`}></span>${text && html`<span class="txt">${text}</span>`}
  </span>`;
}

function SettingsHead({ route }) {
  const lang = effectiveLang();
  return html`<div class="settings-head">
    <nav class="seg">
      ${SETTINGS.map(([path, label]) => html`<a href=${`#/${path}`} aria-current=${route === path ? "page" : null}>${t(label)}</a>`)}
    </nav>
    <span class="grow"></span>
    <button type="button" class="btn small" title=${t("lang.toggle")} onClick=${() => setLang(lang === "es" ? "en" : "es")}>
      <${Icon} name="globe" /><span>${lang === "es" ? "Español" : "English"}</span>
    </button>
    <button type="button" class="btn small" title=${t("theme.toggle")} onClick=${toggleTheme}>
      <${Icon} name=${isDark() ? "moon" : "sun"} /><span>${t(isDark() ? "theme.dark" : "theme.light")}</span>
    </button>
  </div>`;
}

// The navigation is a pill of liquid glass (static/vendor/cristal-liquido): only icons, and the
// current tab opens up to show its name. The indicator slides, stretches and can be dragged.
function useGlassNav(route, tabCount) {
  const nav = useRef(null);
  const tabs = useRef(null);
  useEffect(() => {
    const glass = window.LiquidGlass;
    if (!glass || !nav.current) return undefined;
    const lens = glass.refract(nav.current);
    // The router owns the state: a drag ends on a tab, and going there is a hash change.
    tabs.current = glass.tabs(nav.current, {
      aria: false,
      keyboard: false,
      onChange: (_, link) => {
        const target = link.getAttribute("href");
        if (location.hash !== target) location.hash = target;
      },
    });
    return () => {
      lens.destroy();
      tabs.current?.destroy();
      tabs.current = null;
    };
  }, []);
  useEffect(() => tabs.current?.refresh(), [route, tabCount]);
  return nav;
}

function App() {
  const store = useStore();
  const [route, setRoute] = useState(currentRoute);
  const [roomId, setRoomId] = useState(null);
  const closeRoom = useCallback(() => setRoomId(null), []);
  const [inbox, setInbox] = useState(false);
  const closeInbox = useCallback(() => setInbox(false), []);
  const openInbox = useCallback(() => setInbox(true), []);
  const [applianceId, setApplianceId] = useState(null);
  const closeAppliance = useCallback(() => setApplianceId(null), []);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [intercom, setIntercom] = useState(false); // the intercom opened from the Casa shortcut
  const [coverId, setCoverId] = useState(null); // a blind opened from the Casa shortcut
  const [radarId, setRadarId] = useState(null); // a presence radar opened from its room
  const closeRadar = useCallback(() => setRadarId(null), []);
  const closeAssistant = useCallback(() => setAssistantOpen(false), []);

  useEffect(() => {
    const onHash = () => {
      followMoved();
      setRoute(currentRoute());
      setRoomId(null);
      setInbox(false);
      setAssistantOpen(false); // a link in the chat ("open the list") leads to another page
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    document.title = store.home.name ? `Atalaya · ${store.home.name}` : "Atalaya";
  }, [store.home.name]);

  const loaded = store.mode !== null;
  // No answer from home (no coverage, or the page opened from what this device keeps): the shopping
  // list still works, from the last one this device saw (outbox.js).
  const offline = !loaded && store.shoppingKept && (store.link === "closed" || store.late);
  const home = loaded ? buildHome(store) : null;
  const room = roomId && home ? home.rooms.find((candidate) => (candidate.id || "other") === roomId) : null;
  const inSettings = SETTINGS.some(([path]) => path === route);

  // The page behind an open room stays where it is.
  useEffect(() => {
    document.documentElement.style.overflow = room || inbox || applianceId || assistantOpen || intercom || coverId || radarId ? "hidden" : "";
  }, [!!room, inbox, !!applianceId, assistantOpen, intercom, !!coverId, !!radarId]);
  const unread = store.notifications.length;
  const toBuy = store.shopping.items.filter((item) => !item.done).length;
  // What the robots need from somebody: no water, an error, a clean that did not start (robot_keeper.py).
  const robotNeeds = Object.values(store.robotKeeper).reduce((sum, keeper) => sum + (keeper.notices?.length || 0), 0);
  const tabs = TABS.filter(([path]) => path !== "robot" || store.vacuums.length > 0);
  const navRef = useGlassNav(route, tabs.length);
  // Holding Casa or Compra: which, where the bar and the tab were, whether that finger is still down,
  // and the shortcut it is over.
  const [quick, setQuick] = useState(null);
  const quickOpen = useRef(false);
  quickOpen.current = quick !== null;
  const homeShortcuts = quickActions(home, store.appliances || []);
  const shortcuts =
    quick?.route === "compra"
      ? compraActions({ list: toBuy ? t("shop.panel_hint", { n: toBuy }) : t("shop.panel_none"), split: splitHint(store.split) })
      : homeShortcuts;
  const closeQuick = useCallback(() => setQuick(null), []);
  const closeIntercom = useCallback(() => setIntercom(false), []);
  const pickQuick = useCallback((id) => {
    setQuick(null);
    if (id.startsWith(GO)) {
      location.hash = `#/${id.slice(GO.length)}`;
      return;
    }
    setRoomId(null);
    setInbox(false);
    if (location.hash.replace(/^#\/?/, "") !== "") location.hash = "#/";
    setIntercom(id === INTERCOM);
    setCoverId(id.startsWith("cover.") ? id : null);
    setApplianceId(id === INTERCOM || id.startsWith("cover.") ? null : id);
  }, []);
  const closeCover = useCallback(() => setCoverId(null), []);
  useTabLongPress(navRef, loaded ? [...(homeShortcuts.length ? [""] : []), "compra"] : [], {
    isOpen: () => quickOpen.current,
    onOpen: ({ route, bar, tab, held }) => {
      if (route === "compra") loadSplit().catch(() => {}); // so Gastos can say who owes whom
      setQuick({ route, anchor: { bar, tab }, held, active: null });
    },
    onHover: (id) => setQuick((menu) => menu && { ...menu, active: id }),
    onRelease: () => setQuick((menu) => menu && { ...menu, held: false, active: null }),
    onPick: pickQuick,
    onClose: closeQuick,
  });

  return html`
    <header class="topbar">
      <a class="brand" href="#/"><span class="logo"><${Icon} name="tower" /></span><span>Atalaya</span></a>
      <span class="spacer"></span>
      ${store.mode === "demo" && html`<span class="tag accent" title=${t("status.demo")}>Demo</span>`}
      <${Status} store=${store} />
      <${AssistantButton} onOpen=${() => setAssistantOpen(true)} />
      <button
        type="button"
        class=${`iconbtn bell${unread ? " has" : ""}`}
        aria-label=${unread ? t("notif.open_count", { n: unread }) : t("notif.title")}
        title=${t("notif.title")}
        onClick=${openInbox}
      >
        <${Icon} name="bell" />${unread > 0 && html`<span class="badge">${unread > 9 ? "9+" : unread}</span>`}
      </button>
      <a class="iconbtn" href="#/system" aria-current=${inSettings ? "page" : null} aria-label=${t("tab.settings")} title=${t("tab.settings")}>
        <${Icon} name="settings" />
      </a>
    </header>
    <nav class="nav lg lg-tabbar lg-tabbar--inline" aria-label="Atalaya" ref=${navRef} hidden=${offline}>
      <span class="lg-indicator" aria-hidden="true"></span>
      ${tabs.map(
        ([path, label, icon]) => html`<a class="lg-tab" href=${`#/${path}`} title=${t(label)} aria-current=${route === path ? "page" : null}>
          <${Icon} name=${icon} class="icon lg-tab__icon" />
          <span class="lg-tab__label"><span>${t(label)}</span></span>
          ${path === "compra" && toBuy > 0 && html`<span class="nav-badge">${toBuy > 99 ? "99+" : toBuy}</span>`}
          ${path === "robot" && robotNeeds > 0 && html`<span class="nav-badge warn" aria-label=${t("robot.needs", { n: robotNeeds })}>${robotNeeds > 9 ? "9+" : robotNeeds}</span>`}
        </a>`,
      )}
    </nav>
    <main class="page">
      ${loaded && store.link === "open" && !store.connected && html`<div class="banner"><${Icon} name="alert" /><span>${t("status.ha_down")}</span></div>`}
      ${!loaded && !offline && html`<div class="loading"><span class="logo"><${Icon} name="tower" /></span><span>${t("loading")}</span></div>`}
      ${offline &&
      html`<div class="offline-note" role="status">
          <${Icon} name="wifi" />
          <div><b>${t("offline.title")}</b><small>${t("offline.sub")}</small></div>
          <button type="button" class="btn small" onClick=${() => location.reload()}>${t("offline.retry")}</button>
        </div>
        <${ShoppingView} />`}
      ${loaded && inSettings && html`<${SettingsHead} route=${route} />`}
      ${loaded && route === "" && html`<${HomeView} home=${home} notifications=${store.notifications} onOpenRoom=${setRoomId} onOpenNotifications=${openInbox} onOpenAppliance=${setApplianceId} />`}
      ${loaded && route === "climate" && html`<${ClimateView} home=${home} onOpenRoom=${setRoomId} />`}
      ${loaded && route === "gasto" && html`<${SpendingView} home=${home} />`}
      ${loaded && route === "automations" && html`<${AutomationsView} home=${home} />`}
      ${loaded && route === "compra" && html`<${CompraView} />`}
      ${loaded && route === "robot" && html`<${RobotView} />`}
      ${loaded && route === "integrations" && html`<${IntegrationsView} store=${store} />`}
      ${loaded && route === "system" && html`<${SystemView} home=${home} store=${store} />`}
    </main>
    ${room &&
    html`<${RoomPanel}
      room=${room}
      onClose=${closeRoom}
      onOpenAppliance=${(id) => {
        setRoomId(null);
        setApplianceId(id);
      }}
      onOpenRadar=${(id) => {
        setRoomId(null);
        setRadarId(id);
      }}
    />`}
    ${radarId && html`<${RadarSheet} radarId=${radarId} onClose=${closeRadar} />`}
    ${inbox && html`<${NotificationsPanel} items=${store.notifications} onClose=${closeInbox} />`}
    ${applianceId && html`<${AppliancePanel} applianceId=${applianceId} onClose=${closeAppliance} />`}
    ${assistantOpen && html`<${AssistantPanel} onClose=${closeAssistant} />`}
    ${intercom && html`<${IntercomSheet} onClose=${closeIntercom} />`}
    ${coverId && html`<${CoverSheet} home=${home} coverId=${coverId} onClose=${closeCover} />`}
    ${quick && html`<${QuickMenu} actions=${shortcuts} anchor=${quick.anchor} active=${quick.active} held=${quick.held} onPick=${pickQuick} onClose=${closeQuick} />`}
    ${store.toast && html`<div class="toast" role="alert">${store.toast}</div>`}
  `;
}

// Safari ignores user-scalable=no for pinches and double taps; an app does not zoom.
const typing = (target) => target instanceof Element && target.closest("input, textarea, select, [contenteditable]");
for (const gesture of ["gesturestart", "gesturechange", "gestureend"]) {
  document.addEventListener(gesture, (event) => event.preventDefault(), { passive: false });
}
document.addEventListener("dblclick", (event) => typing(event.target) || event.preventDefault(), { passive: false });

// The page's files kept on the device, so it opens without a connection (sw.js). Browsers only allow
// it on a secure address with a certificate they trust: the public one, not the home network's.
if ("serviceWorker" in navigator) {
  const had = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.register("./sw.js").catch(() => {});
  // A new version took over while this page was loading the old files: load again, once.
  let reloaded = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!had || reloaded) return;
    reloaded = true;
    location.reload();
  });
}

applyTheme();
connect();
startLocation();
render(html`<${App} />`, document.getElementById("app"));
