import { html, render, useCallback, useEffect, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { buildHome } from "./model.js";
import { applyTheme, connect, effectiveLang, isDark, setLang, toggleTheme, useStore } from "./store.js";
import { AutomationsView } from "./views/automations.js";
import { ClimateView } from "./views/climate.js";
import { HomeView, RoomPanel } from "./views/home.js";
import { IntegrationsView } from "./views/integrations.js";
import { SystemView } from "./views/system.js";

// What you use every day is in the navigation; the rest sits behind the settings button.
const TABS = [
  ["", "tab.home", "home"],
  ["climate", "tab.climate", "thermo"],
  ["automations", "tab.routines", "bolt"],
];
const SETTINGS = [
  ["system", "tab.system"],
  ["integrations", "tab.integrations"],
];
const ROUTES = [...TABS, ...SETTINGS].map(([path]) => path);

const currentRoute = () => {
  const route = location.hash.replace(/^#\/?/, "");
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

function App() {
  const store = useStore();
  const [route, setRoute] = useState(currentRoute);
  const [roomId, setRoomId] = useState(null);
  const closeRoom = useCallback(() => setRoomId(null), []);

  useEffect(() => {
    const onHash = () => {
      setRoute(currentRoute());
      setRoomId(null);
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    document.title = store.home.name ? `Atalaya · ${store.home.name}` : "Atalaya";
  }, [store.home.name]);

  const loaded = store.mode !== null;
  const home = loaded ? buildHome(store) : null;
  const room = roomId && home ? home.rooms.find((candidate) => (candidate.id || "other") === roomId) : null;
  const inSettings = SETTINGS.some(([path]) => path === route);

  // The page behind an open room stays where it is.
  useEffect(() => {
    document.documentElement.style.overflow = room ? "hidden" : "";
  }, [!!room]);

  return html`
    <header class="topbar">
      <a class="brand" href="#/"><span class="logo"><${Icon} name="tower" /></span><span>Atalaya</span></a>
      <span class="spacer"></span>
      ${store.mode === "demo" && html`<span class="tag accent" title=${t("status.demo")}>Demo</span>`}
      <${Status} store=${store} />
      <a class="iconbtn" href="#/system" aria-current=${inSettings ? "page" : null} aria-label=${t("tab.settings")} title=${t("tab.settings")}>
        <${Icon} name="settings" />
      </a>
    </header>
    <nav class="nav" aria-label="Atalaya">
      ${TABS.map(
        ([path, label, icon]) => html`<a href=${`#/${path}`} aria-current=${route === path ? "page" : null}>
          <${Icon} name=${icon} /><span>${t(label)}</span>
        </a>`,
      )}
    </nav>
    <main class="page">
      ${loaded && store.link === "open" && !store.connected && html`<div class="banner"><${Icon} name="alert" /><span>${t("status.ha_down")}</span></div>`}
      ${!loaded && html`<div class="loading"><span class="logo"><${Icon} name="tower" /></span><span>${t("loading")}</span></div>`}
      ${loaded && inSettings && html`<${SettingsHead} route=${route} />`}
      ${loaded && route === "" && html`<${HomeView} home=${home} onOpenRoom=${setRoomId} />`}
      ${loaded && route === "climate" && html`<${ClimateView} home=${home} />`}
      ${loaded && route === "automations" && html`<${AutomationsView} home=${home} />`}
      ${loaded && route === "integrations" && html`<${IntegrationsView} store=${store} />`}
      ${loaded && route === "system" && html`<${SystemView} home=${home} store=${store} />`}
    </main>
    ${room && html`<${RoomPanel} room=${room} onClose=${closeRoom} />`}
    ${store.toast && html`<div class="toast" role="alert">${store.toast}</div>`}
  `;
}

applyTheme();
connect();
render(html`<${App} />`, document.getElementById("app"));
