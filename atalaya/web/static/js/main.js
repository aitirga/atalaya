import { TemporaryButton, TemporaryLinks, TemporaryPage, useTemporaries } from "./views/temporaries.js";
import { watchUpdates } from "./updates.js";
import { html, render, useCallback, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { appliancePrefix } from "./casa-shortcuts.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { buildHome } from "./model.js";
import { startLocation } from "./location.js";
import { applyTheme, call, connect, toast, useStore, writePref } from "./store.js";
import { AutomationsView } from "./views/automations.js";
import { HomeView, RoomPanel, scenesNow } from "./views/home.js";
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
import { getJson } from "./assistant.js";
import { Portal } from "./sheet.js";
import { PinnedViews } from "./views/made.js";
import { LinkedTournament } from "./views/esports.js";
import "./strings-house.js";
import "./strings-spending.js";
import "./strings-energy.js";
import { SpendingView } from "./views/spending.js";
import { GO, QuickMenu, casaActions, compraActions, useTabLongPress } from "./views/quick-actions.js";
import { loadSplit, splitHint } from "./views/split.js";
import "./strings-radar.js";
import { RadarSheet } from "./views/radar.js";
import "./strings-checkup.js";
import "./strings-autopilot.js";
import "./strings-zigbee.js";
import { ZigbeeBanner } from "./views/zigbee.js";
import { CheckupButton, CheckupSheet, useCheckup, useCheckupWatch } from "./views/checkup.js";
import { Player } from "./views/player.js";
import { PlayerBar } from "./views/podcasts.js";
import "./strings-casa.js";
import { CasaView, casaQuickPages, freshShows, openTv, rememberAppliance, useLastCasaPage, robotNeeds as robotNeedsNow, tvsOf } from "./views/casa.js";
import { askShared, sharedFromHash } from "./views/creators.js";
import { tvNow } from "./views/tv.js";
import { askPane } from "./views/tv-guide.js";
import { useGlassNav } from "./glass-nav.js";
import { QuickMeal } from "./nutrition/camera.js";
import { canSeeNutrition, nutritionPerson } from "./nutrition/page.js";
import { primeKeyboard } from "./nutrition/common.js";
import { GuestApp } from "./views/guest.js";
import { useOfflineRehearsal } from "./views/song-edition.js";
import { Rehearsal } from "./views/song-rehearsal.js";

// What you use every day is in the navigation; the rest sits behind the settings button. Life is
// the summary of what goes on; Casa holds the house's own things in panels (Clima, TV, Robot, Interfono).
const TABS = [
  ["", "tab.life", "life"],
  ["casa", "tab.home", "home"], // the 3D model of the house heads its Clima panel, when there is a floor plan
  ["compra", "tab.shopping", "cart"],
  ["gasto", "tab.spending", "bolt"],
];
const SETTINGS = [
  ["system", "tab.system"],
  ["integrations", "tab.integrations"],
  ["automations", "tab.routines"],
];
const ROUTES = [...TABS, ...SETTINGS].map(([path]) => path);

// Tabs that became a panel of another: the model headed Clima, and Clima and Robot are now in Casa.
const MOVED = { maqueta: "#/casa", climate: "#/casa", robot: "#/casa/tools/robot" };
// Whole addresses that moved: the shared expenses were a panel of Gasto before they went to Compra,
// and the robot and the intercom were panels of Casa before they went under its Tools.
const MOVED_PANELS = {
  "compra/trabajo": "#/casa/tools/gastos",
  "gasto/compartidos": "#/compra/gastos",
  "casa/aparatos": "#/casa/tools",
  "casa/aparatos/robot": "#/casa/tools/robot",
  "casa/aparatos/interfono": "#/casa/tools/interfono",
  "casa/robot": "#/casa/tools/robot",
  "casa/interfono": "#/casa/tools/interfono",
};
// An ordinary link opens a new document even if the Home Screen still has an old shell.
if (location.pathname.endsWith("/gastos")) history.replaceState(null, "", "./#/casa/tools/gastos");

if (location.pathname.endsWith("/foto-comida")) history.replaceState(null, "", "./#/foto-comida");

const followMoved = () => {
  const asked = location.hash.replace(/^#\/?/, "");
  const target = MOVED_PANELS[asked] ?? MOVED[asked.split("/")[0]];
  if (target) location.replace(target);
};
followMoved();

// A tab may have panels after it (#/gasto/compartidos, panels.js): the route is the first part.
const currentRoute = () => {
  if (location.hash.startsWith("#/temporal/")) return location.hash.slice(2);
  const route = location.hash.replace(/^#\/?/, "").split("/")[0];
  return route === "temporal" || ROUTES.includes(route) ? route : "";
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
  return html`<div class="settings-head">
    <nav class="seg">
      ${SETTINGS.map(([path, label]) => html`<a href=${`#/${path}`} aria-current=${route === path ? "page" : null}>${t(label)}</a>`)}
    </nav>
  </div>`;
}

function App() {
  const store = useStore();
  const [route, setRoute] = useState(currentRoute);
  const temps = useTemporaries(route);
  const temporary = temps.managing || route.startsWith("temporal/");
  const [roomId, setRoomId] = useState(null);
  const closeRoom = useCallback(() => setRoomId(null), []);
  const [inbox, setInbox] = useState(false);
  const closeInbox = useCallback(() => setInbox(false), []);
  const openInbox = useCallback(() => setInbox(true), []);
  const [applianceId, setApplianceId] = useState(null);
  const closeAppliance = useCallback(() => setApplianceId(null), []);
  // A TV opens on Casa's TV panel, where it has the whole page; the rest on their sheet.
  const openAppliance = useCallback((id) => {
    if (store.appliances.some((item) => item.id === id && item.kind === "tv")) openTv(id);
    else {
      rememberAppliance(id);
      setApplianceId(id);
    }
  }, []);
  const [assistantOpen, setAssistantOpen] = useState(false); // or what it opens with: { mode, text }
  const [tournament, setTournament] = useState(null);
  const [radarId, setRadarId] = useState(null); // a presence radar opened from its room
  const closeRadar = useCallback(() => setRadarId(null), []);
  const closeAssistant = useCallback(() => {
    if (location.hash.startsWith("#/vistas")) history.replaceState(null,"","#/");
    setAssistantOpen(false);
  }, []);
  const closeTournament = useCallback(() => {
    if (location.hash.startsWith("#/torneo/")) history.replaceState(null,"","#/");
    setTournament(null);
  }, []);
  useEffect(() => {
    const asked = ({ detail }) => setAssistantOpen(detail || true); // «Hacer una vista» (views/made.js)
    addEventListener("atalaya:assistant", asked);
    return () => removeEventListener("atalaya:assistant", asked);
  }, []);
  const checkup = useCheckup();

  useEffect(() => {
    const onHash = () => {
      followMoved();
      setRoute(currentRoute());
      setRoomId(null);
      setInbox(false);
      setTournament(null);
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
  useLastCasaPage(loaded);

  // Links from MCP can open a view or a specific match. Inside a view, keep the frame and its filters alive.
  useEffect(() => {
    if (!loaded) return;
    let request = 0;
    const show = async ({detail}) => {
      if (!detail || !/^[a-z0-9]{10}$/.test(detail.id)) return;
      const current = ++request;
      try {
        const {guide} = await getJson(`api/esports/tournament?id=${encodeURIComponent(detail.id)}`);
        if (request === current && guide?.tournament) {
          setTournament({item:guide.tournament, day:detail.day, match:detail.match});
        }
      } catch (error) {
        if (request === current) toast(error.message);
      }
    };
    const fromLink = () => {
      request++;
      const view = /^#\/vistas(?:\/([a-z0-9]{10}))?\/?$/.exec(location.hash);
      if (view) {
        const page = view[1] && store.made.find(p=>p.id === view[1]);
        if (view[1] && !page) toast(t("made.not_found"));
        setAssistantOpen({mode:"views", viewId:page?.id});
      }
      const event = /^#\/torneo\/([a-z0-9]{10})(?:\/(\d{4}-\d\d-\d\d)(?:\/([\w-]{1,60}))?)?\/?$/.exec(location.hash);
      if (event) show({detail:{id:event[1],day:event[2],match:event[3]}});
    };
    fromLink();
    addEventListener("hashchange",fromLink);
    addEventListener("atalaya:tournament",show);
    return () => {
      request++;
      removeEventListener("hashchange",fromLink);
      removeEventListener("atalaya:tournament",show);
    };
  }, [loaded]);

  // A channel sent from another device (#/canal/youtube/UC…, share.js): the TV's «Esports» tab, on its
  // channels, offers it. The link is replaced, so going back does not offer it again.
  useEffect(() => {
    if (!loaded) return;
    const onShared = () => {
      const shared = sharedFromHash();
      if (!shared) return;
      const tvs = tvsOf();
      const tv = tvs.find((one) => tvNow(one).on) || tvs[0];
      if (!tv || !store.creators) return location.replace("#/");
      writePref("esports.view", "channels");
      askShared(shared);
      askPane(tv.id, "esports");
      openTv(tv.id, { replace: true });
    };
    onShared();
    addEventListener("hashchange", onShared);
    return () => removeEventListener("hashchange", onShared);
  }, [loaded]);
  // No answer from home (no coverage, or the page opened from what this device keeps): the shopping
  // list still works, from the last one this device saw (outbox.js).
  const waiting = !loaded && (store.link === "closed" || store.late || !navigator.onLine);
  const rehearsal = useOfflineRehearsal(waiting);
  const offline = !rehearsal && waiting && store.shoppingKept;
  const home = loaded ? buildHome(store) : null;
  const room = roomId && home ? home.rooms.find((candidate) => (candidate.id || "other") === roomId) : null;
  const inSettings = SETTINGS.some(([path]) => path === route);
  useCheckupWatch(loaded); // so the top bar can say when something needs a look

  // The page behind an open room stays where it is.
  useEffect(() => {
    document.documentElement.style.overflow = room || inbox || applianceId || assistantOpen || tournament || radarId || checkup.open ? "hidden" : "";
  }, [!!room, inbox, !!applianceId, assistantOpen, tournament, !!radarId, checkup.open]);
  const unread = store.notifications.length;
  const toBuy = store.shopping.items.filter((item) => !item.done).length;
  // Casa's tab says what its panels would: the robot needs somebody, or a series has a new episode.
  const robotNeeds = loaded ? robotNeedsNow() : 0;
  const fresh = loaded && robotNeeds === 0 && store.appliances.some((item) => item.kind === "tv") && freshShows().length > 0;
  const navRef = useGlassNav(route, TABS.length);
  // Holding Casa or Compra: which, where the bar and the tab were, whether that finger is still down,
  // and the shortcut it is over. Each lists its tab's panels.
  const [quick, setQuick] = useState(null);
  const quickOpen = useRef(false);
  quickOpen.current = quick !== null;
  const shortcuts = !quick
    ? []
    : quick.route === "compra"
      ? compraActions({ list: toBuy ? t("shop.panel_hint", { n: toBuy }) : t("shop.panel_none"), split: splitHint(store.split) })
      : quick.actions;
  const closeQuick = useCallback(() => setQuick(null), []);
  const runs = useRef(new Map()); // the Live tab's actions that do something instead of going somewhere
  const pickQuick = useCallback((id) => {
    setQuick(null);
    if (runs.current.has(id)) runs.current.get(id)();
    else if (id.startsWith(GO)) location.hash = `#/${id.slice(GO.length)}`;
    else if (id.startsWith(appliancePrefix)) openAppliance(id.slice(appliancePrefix.length));
  }, [openAppliance]);
  // Holding Live: what one does from it in a gesture — a meal, the intercom, a scene of this moment, lights off.
  const liveActions = () => {
    const lit = home.lightsOn;
    const intercom = casaQuickPages(home).some((page) => page.id === "tools/interfono") || home.rooms.some((room) => room.speakers?.length);
    const list = [
      canSeeNutrition() && {
        id: "do:meal",
        label: t("life.quick.meal"),
        icon: "plus",
        kind: "pulse",
        place: "Buscar, escanear o describir",
        run: () => {
          primeKeyboard(); // inside the tap, so the keyboard opens with the search field
          location.hash = "#/casa/tools/nutrition/anadir";
        },
      },
      canSeeNutrition() && { id: `${GO}foto-comida`, label: t("life.quick.photo"), icon: "camera", kind: "pulse" },
      ...scenesNow(home.runnables, new Date())
        .slice(0, 2)
        .map((item) => ({
          id: `do:scene:${item.id}`,
          label: item.name,
          icon: item.id.startsWith("scene.") ? "sparkles" : "play",
          run: () => call(item.id.split(".")[0], "turn_on", item.id),
        })),
      lit.length > 0 && {
        id: "do:lights",
        label: t("life.quick.lights"),
        icon: "power",
        place: lit.length === 1 ? t("life.away.light") : t("life.away.lights", { n: lit.length }),
        run: () => call("light", "turn_off", lit.map((light) => light.id)),
      },
      intercom && { id: `${GO}casa/tools/interfono`, label: t("life.quick.intercom"), icon: "speaker" },
      { id: "do:assistant", label: t("life.quick.assistant"), icon: "sparkles", kind: "assistant", run: () => setAssistantOpen(true) },
    ].filter(Boolean);
    runs.current = new Map(list.filter((action) => action.run).map((action) => [action.id, action.run]));
    return list;
  };
  useTabLongPress(navRef, loaded ? ["", "casa", "compra"] : [], {
    isOpen: () => quickOpen.current,
    onOpen: ({ route, bar, tab, held }) => {
      if (route === "compra") loadSplit().catch(() => {}); // so Gastos can say who owes whom
      // Keep the fourth action still under the finger if an appliance finishes mid-gesture.
      const actions = route === "casa" ? casaActions(casaQuickPages(home)) : route === "" ? liveActions() : [];
      setQuick({ route, actions, anchor: { bar, tab }, held, active: null });
    },
    onHover: (id) => setQuick((menu) => menu && { ...menu, active: id }),
    onRelease: () => setQuick((menu) => menu && { ...menu, held: false, active: null }),
    onPick: pickQuick,
    onClose: closeQuick,
  });

  return html`
    <header class="topbar">
      <a class="brand" href="#/"><img class="logo" src="./static/icon.svg" alt="" width="36" height="36" /><span>Atalaya</span></a>
      <span class="spacer"></span>
      ${store.mode === "demo" && html`<span class="tag accent" title=${t("status.demo")}>Demo</span>`}
      <${Status} store=${store} />
      <${CheckupButton} />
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
    <div class="app-dock">
    <nav class="nav lg lg-tabbar lg-tabbar--inline" aria-label="Atalaya" ref=${navRef} hidden=${offline && !temporary}>
      <span class="lg-indicator" aria-hidden="true"></span>
      ${TABS.map(
        ([path, label, icon]) => html`<a class="lg-tab" href=${`#/${path}`} title=${t(label)} aria-current=${route === path ? "page" : null}>
          <${Icon} name=${icon} class="icon lg-tab__icon" />
          <span class="lg-tab__label"><span>${t(label)}</span></span>
          ${path === "compra" && toBuy > 0 && html`<span class="nav-badge">${toBuy > 99 ? "99+" : toBuy}</span>`}
          ${path === "casa" && robotNeeds > 0 && html`<span class="nav-badge warn" aria-label=${t("robot.needs", { n: robotNeeds })}>${robotNeeds > 9 ? "9+" : robotNeeds}</span>`}
          ${path === "casa" && fresh && html`<span class="nav-badge dot" aria-label=${t("casa.fresh")}></span>`}
        </a>`,
      )}
    </nav>
    <${TemporaryButton} state=${temps} />
    </div>
    <main class="page">
      ${loaded && store.link === "open" && !store.connected && html`<div class="banner"><${Icon} name="alert" /><span>${t("status.ha_down")}</span></div>`}
      ${loaded && store.connected && html`<${ZigbeeBanner} store=${store} />`}
      ${temporary && html`<${TemporaryPage} state=${temps} />`}
      ${!loaded && !temporary && !offline && !rehearsal && html`<div class="loading"><img class="logo" src="./static/icon.svg" alt="" width="36" height="36" /><span>${t("loading")}</span></div>`}
      ${rehearsal && html`<${Rehearsal} key=${rehearsal.id} id=${rehearsal.id} song=${rehearsal}
        notation=${rehearsal.notation} openSheet=${loaded && rehearsal.openSheet} home="#/casa/tools/canciones" />`}
      ${offline && !temporary &&
      html`<div class="offline-note" role="status">
          <${Icon} name="wifi" />
          <div><b>${t("offline.title")}</b><small>${t("offline.sub")}</small></div>
          <button type="button" class="btn small" onClick=${() => location.reload()}>${t("offline.retry")}</button>
        </div>
        <${ShoppingView} />`}
      ${loaded && inSettings && html`<${SettingsHead} route=${route} />`}
      ${loaded && route === "" && html`<${PinnedViews} />`}
      ${loaded && route === "" && html`<${HomeView} temporaryLinks=${html`<${TemporaryLinks} live items=${temps.visible} />`} home=${home} notifications=${store.notifications} onOpenRoom=${setRoomId} onOpenNotifications=${openInbox} onOpenAppliance=${openAppliance} />`}
      ${loaded && route === "casa" && !rehearsal && html`<${CasaView} home=${home} onOpenRoom=${setRoomId} onOpenAppliance=${openAppliance} />`}
      ${loaded && route === "gasto" && html`<${SpendingView} home=${home} />`}
      ${loaded && route === "automations" && html`<${AutomationsView} home=${home} />`}
      ${loaded && route === "compra" && html`<${CompraView} />`}
      ${loaded && route === "integrations" && html`<${IntegrationsView} store=${store} />`}
      ${loaded && route === "system" && temps.available.length > 0 && html`<a class="btn" href="#/temporal">Gestionar temporales</a>`}
      ${loaded && route === "system" && html`<${SystemView} home=${home} store=${store} />`}
    </main>
    ${room &&
    html`<${RoomPanel}
      room=${room}
      onClose=${closeRoom}
      onOpenAppliance=${(id) => {
        setRoomId(null);
        openAppliance(id);
      }}
      onOpenRadar=${(id) => {
        setRoomId(null);
        setRadarId(id);
      }}
    />`}
    ${radarId && html`<${RadarSheet} radarId=${radarId} onClose=${closeRadar} />`}
    ${inbox && html`<${NotificationsPanel} items=${store.notifications} onClose=${closeInbox} />`}
    ${applianceId && html`<${AppliancePanel} applianceId=${applianceId} onClose=${closeAppliance} />`}
    ${assistantOpen && html`<${AssistantPanel} start=${assistantOpen === true ? null : assistantOpen} onClose=${closeAssistant} />`}
    ${tournament && html`<${Portal}><${LinkedTournament} key=${tournament.item.id} selected=${tournament} onClose=${closeTournament} /></${Portal}>`}
    <${CheckupSheet} />
    ${quick && html`<${QuickMenu} actions=${shortcuts} anchor=${quick.anchor} active=${quick.active} held=${quick.held} onPick=${pickQuick} onClose=${closeQuick} />`}
    <${Player} />
    <${PlayerBar} />
    ${store.toast && html`<div class="toast" role="alert">${store.toast}${store.toastAction && html`<button type="button" onClick=${() => {
      const { run } = store.toastAction;
      toast(null);
      run();
    }}>${store.toastAction.label}</button>`}</div>`}
  `;
}

// Safari ignores user-scalable=no for pinches and double taps; an app does not zoom.
const typing = (target) => target instanceof Element && target.closest("input, textarea, select, [contenteditable]");
for (const gesture of ["gesturestart", "gesturechange", "gestureend"]) {
  document.addEventListener(gesture, (event) => event.preventDefault(), { passive: false });
}
document.addEventListener("dblclick", (event) => typing(event.target) || event.preventDefault(), { passive: false });

watchUpdates(() => typing(document.activeElement)
  || document.querySelector('[role="dialog"], .expenses, .song-editor, .sv-stage:not(.idle), .sl-main.singing, .sa-performance, .sr-open[aria-pressed="true"], .sl-roll[aria-pressed="true"], .nu-camera, .nu-scanner, [aria-busy="true"]')
  || [...document.querySelectorAll('input:not([type]), input[type="text"], input[type="search"], textarea')].some(input => input.value !== input.defaultValue)
  || [...document.querySelectorAll("video, audio")].some(media => !media.paused && !media.ended));

applyTheme();
connect();
startLocation();
// A party guest (guests.py) gets their own three tabs; the house, the whole app.
function Root() {
  const store = useStore();
  const isCamera = () => location.hash === "#/foto-comida";
  const [camera, showCamera] = useState(isCamera);
  useEffect(() => {
    const update = () => {
      showCamera(isCamera());
      if (isCamera()) window.scrollTo(0, 0);
    };
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  if (store.guest) return html`<${GuestApp} />`;
  if (camera) {
    if (store.mode === null) return html`<div class="loading" role="status">Abriendo la cámara de Nutrition… <a href="#/">Live</a></div>`;
    if (!canSeeNutrition()) return html`<div class="card empty">Abre la cámara en un dispositivo vinculado a tu perfil. <a href="#/">Live</a></div>`;
    return html`<${QuickMeal} key=${nutritionPerson()} person=${nutritionPerson()} />`;
  }
  return html`<${App} />`;
}

render(html`<${Root} />`, document.getElementById("app"));
