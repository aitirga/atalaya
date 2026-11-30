import { html, render, useCallback, useEffect, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { buildHome } from "./model.js";
import { applyTheme, connect, effectiveLang, setLang, toggleTheme, useStore } from "./store.js";
import { AutomationsView } from "./views/automations.js";
import { ClimateView } from "./views/climate.js";
import { HomeView, RoomPanel } from "./views/home.js";
import { IntegrationsView } from "./views/integrations.js";
import { SystemView } from "./views/system.js";

const TABS = [
  ["", "tab.home", "home"],
  ["climate", "tab.climate", "thermo"],
  ["automations", "tab.automations", "bolt"],
  ["integrations", "tab.integrations", "grid"],
  ["system", "tab.system", "server"],
];

const currentRoute = () => {
  const route = location.hash.replace(/^#\/?/, "");
  return TABS.some(([path]) => path === route) ? route : "";
};

function Status({ store }) {
  const [tone, text] =
    store.link !== "open"
      ? ["warn", t(store.link === "connecting" ? "status.connecting" : "status.reconnecting")]
      : store.connected
        ? ["ok", t("status.live")]
        : ["bad", t("status.ha_down")];
  return html`<span class="status" role="status"><span class=${`dot ${tone}`}></span><span class="txt">${text}</span></span>`;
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
  const lang = effectiveLang();

  return html`
    <header class="topbar">
      <a class="brand" href="#/" style="color:inherit;text-decoration:none">
        <${Icon} name="tower" /><span>Atalaya</span>${store.home.name && html`<small>${store.home.name}</small>`}
      </a>
      <nav class="tabs">
        ${TABS.map(
          ([path, label, icon]) => html`<a class="tab" href=${`#/${path}`} aria-current=${route === path ? "page" : null}>
            <${Icon} name=${icon} /><span>${t(label)}</span>
          </a>`,
        )}
      </nav>
      <span class="spacer"></span>
      <${Status} store=${store} />
      <button type="button" class="iconbtn langbtn" title=${t("lang.toggle")} aria-label=${t("lang.toggle")} onClick=${() => setLang(lang === "es" ? "en" : "es")}>
        ${lang.toUpperCase()}
      </button>
      <button type="button" class="iconbtn" title=${t("theme.toggle")} aria-label=${t("theme.toggle")} onClick=${toggleTheme}>
        <${Icon} name="theme" />
      </button>
    </header>
    <main class="page">
      ${store.mode === "demo" && html`<div class="banner demo"><${Icon} name="home" /><span>${t("status.demo")}</span></div>`}
      ${loaded && store.link === "open" && !store.connected && html`<div class="banner"><${Icon} name="alert" /><span>${t("status.ha_down")}</span></div>`}
      ${!loaded && html`<div class="card empty">${t("loading")}</div>`}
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
