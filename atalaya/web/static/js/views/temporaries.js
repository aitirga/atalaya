import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { readPref, writePref } from "../store.js";
import { activeTools, toolPath } from "../temporaries.js";
import { TopoView, TopoShortcuts } from "./topo.js";

// Register each temporary page once. Keep IDs unique across outings.
const tools = [
  {
    id: "donostia", title: "Topo de Donostia", icon: "train", View: TopoView, Shortcuts: TopoShortcuts,
    hint: "Mapa en vivo · 60–80 min",
    end: "2026-12-29T00:00:00+01:00",
  },
];

const key = tool => "temporary.hidden." + tool.id;
const href = tool => "#/" + toolPath(tool.id);

export function useTemporaries(route) {
  const [now, refresh] = useState(Date.now);
  useEffect(() => {
    const update = () => refresh(Date.now());
    const timer = setInterval(update, 60000);
    const events = ["pageshow", "storage", "focus"];
    events.forEach(name => addEventListener(name, update));
    document.addEventListener("visibilitychange", update);
    return () => {
      clearInterval(timer);
      events.forEach(name => removeEventListener(name, update));
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  const available = activeTools(tools, now);
  const visible = available.filter(tool => !readPref(key(tool)));
  const current = available.find(tool => toolPath(tool.id) === route);
  const managing = route === toolPath();
  const toggle = tool => {
    writePref(key(tool), visible.includes(tool) ? "1" : null);
    refresh(Date.now());
  };
  return { available, visible, current, managing, toggle };
}

export function TemporaryLinks({ items, live }) {
  return items.map(tool => html`<div key=${tool.id} class="temp-entry"><a class="temp-link" href=${href(tool)}>
    <span class="temp-symbol"><${Icon} name=${tool.icon} /></span>
    <span><b>${tool.title}</b><small>${tool.hint}</small></span>
    <${Icon} name="chevron" />
  </a>
  ${live && tool.Shortcuts && html`<${tool.Shortcuts} href=${href(tool)} />`}</div>`);
}

export function TemporaryButton({ state }) {
  const { visible, current, managing } = state;
  if (!visible.length) return null;
  const single = visible.length === 1 ? visible[0] : null;
  const title = single ? single.title : "Temporales";
  return html`<a class="temp-blob" href=${single ? href(single) : "#/temporal"}
    aria-current=${current || managing ? "page" : null} title=${title} aria-label=${title}>
    <${Icon} name=${single ? single.icon : "grid"} />
    ${!single && html`<small>${visible.length}</small>`}
  </a>`;
}

export function TemporaryPage({ state }) {
  const { current, available, visible, toggle } = state;
  if (current) return html`<${current.View} key=${current.id} />
    <a class="btn" href="#/temporal">Gestionar temporales</a>`;
  return html`<section class="card temp-list">
    <h1>Temporales</h1>
    ${!available.length && html`<p>No hay páginas temporales activas.</p>`}
    ${available.map(tool => html`<div key=${tool.id}>
      <${TemporaryLinks} items=${[tool]} />
      <div class="temp-options">
        <small>Hasta el ${new Date(Date.parse(tool.end)-1).toLocaleDateString("es-ES", { timeZone: "Europe/Madrid", day: "numeric", month: "long" })}</small>
        <button class="btn small" onClick=${() => toggle(tool)}>${visible.includes(tool) ? "Ocultar accesos" : "Mostrar accesos"}</button>
      </div>
    </div>`)}
    <a href="#/">Volver a Live</a>
  </section>`;
}
