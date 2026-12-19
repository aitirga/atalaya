// What is installed, what Home Assistant has found on the network, and what recent releases added.

import { html, useEffect, useMemo, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { effectiveLang, request } from "../store.js";
import { useTadoLink } from "../tado-link.js";
import { Kpi, SectionHead } from "../ui.js";

function connection(iotClass) {
  if (!iotClass) return null;
  if (iotClass.startsWith("local")) return "local";
  if (iotClass.startsWith("cloud")) return "cloud";
  return "calculated";
}

function byDomain(installed) {
  const groups = new Map();
  for (const entry of installed) {
    if (!groups.has(entry.domain)) groups.set(entry.domain, { ...entry, titles: [], devices: 0, entities: 0, entries: [] });
    const group = groups.get(entry.domain);
    if (entry.title && entry.title !== group.name) group.titles.push(entry.title);
    group.devices += entry.devices;
    group.entities += entry.entities;
    group.entries.push(entry);
  }
  return [...groups.values()]
    .map((group) => {
      const live = group.entries.filter((entry) => !entry.disabled);
      const status = live.length === 0 ? "disabled" : live.some((entry) => entry.state !== "loaded") ? "error" : "loaded";
      return { ...group, status };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

const Glyph = ({ name }) => html`<span class="glyph" aria-hidden="true">${name.replace(/[^\p{L}\p{N}]/gu, "").slice(0, 2)}</span>`;

const STATUS_TONE = { loaded: "ok", disabled: "", error: "bad" };

function useCatalog() {
  const [catalog, setCatalog] = useState(null);
  useEffect(() => {
    fetch(new URL("static/data/releases.json", document.baseURI))
      .then((response) => response.json())
      .then(setCatalog)
      .catch(() => setCatalog({ releases: [] }));
  }, []);
  return catalog;
}

function Catalog({ catalog, have, seen }) {
  const [release, setRelease] = useState("all");
  const [query, setQuery] = useState("");
  const lang = effectiveLang();
  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return catalog.releases
      .filter((item) => release === "all" || item.version === release)
      .flatMap((item) => item.integrations.map((integration) => ({ ...integration, version: item.version })))
      .filter((row) => !needle || `${row.name} ${row.domain} ${row[lang]}`.toLowerCase().includes(needle));
  }, [catalog, release, query, lang]);
  const versions = catalog.releases.map((item) => item.version);

  return html`<section>
    <${SectionHead} title=${t("int.new")} count=${rows.length}>
      <div class="filters">
        <span class="seg" role="group" aria-label=${t("int.col.release")}>
          ${["all", ...versions].map(
            (version) => html`<button type="button" aria-pressed=${String(release === version)} onClick=${() => setRelease(version)}>
              ${version === "all" ? t("int.all") : version}
            </button>`,
          )}
        </span>
        <input class="search" type="search" placeholder=${t("int.search")} aria-label=${t("int.search")} value=${query} onInput=${(event) => setQuery(event.target.value)} />
      </div>
    <//>
    <div class="card rows">
      ${rows.length === 0
        ? html`<div class="empty">${t("int.none")}</div>`
        : rows.map(
            (row) => html`<div class="row" key=${`${row.version}.${row.domain}`}>
              <${Glyph} name=${row.name} />
              <span class="row-text">
                <b><a href=${`https://www.home-assistant.io/integrations/${row.domain}`} target="_blank" rel="noopener noreferrer">${row.name}</a></b>
                <small>${row[lang]}</small>
              </span>
              <span class="row-end">
                ${have.has(row.domain)
                  ? html`<span class="tag ok">${t("int.have")}</span>`
                  : seen.has(row.domain) && html`<span class="tag accent">${t("int.seen")}</span>`}
                <span class="tag hide-s">${row.version}</span>
              </span>
            </div>`,
          )}
    </div>
  </section>`;
}

/** The owner's tado° account, which Atalaya reads the heating from (tado.py): linked or not, and the way back. */
function TadoAccount() {
  const { status, pending, busy, link, unlink } = useTadoLink();
  const [sure, setSure] = useState(false);
  useEffect(() => {
    if (!sure) return undefined;
    const timer = setTimeout(() => setSure(false), 4000);
    return () => clearTimeout(timer);
  }, [sure]);
  if (!status) return null;
  const details = status.linked
    ? [status.home, status.rooms.join(", "), status.remaining != null ? t("tado.remaining", { n: num(status.remaining) }) : null]
    : [t("tado.why")];
  return html`<section>
    <${SectionHead} title=${t("tado.accounts")} />
    <div class="card rows">
      <div class="row">
        <${Glyph} name="tado" />
        <span class="row-text">
          <b>tado°</b>
          <small>${pending ? t("tado.confirm", { code: pending.code }) : details.filter(Boolean).join(" · ")}</small>
          ${status.error && html`<small class="bad-text">${status.error}</small>`}
        </span>
        <span class=${`tag ${status.linked ? "ok" : ""}`}>${t(status.linked ? "tado.state.linked" : "tado.state.unlinked")}</span>
        ${pending
          ? html`<a class="btn small" href=${pending.url} target="_blank" rel="noopener">${t("tado.open")}</a>`
          : status.linked
            ? html`<button type="button" class="btn small" disabled=${busy} onClick=${() => (sure ? (setSure(false), unlink()) : setSure(true))}>
                ${t(sure ? "tado.unlink_sure" : "tado.unlink")}
              </button>`
            : html`<button type="button" class="btn small" disabled=${busy} onClick=${link}>${t("tado.link")}</button>`}
      </div>
    </div>
  </section>`;
}

export function IntegrationsView({ store }) {
  const [data, setData] = useState(null);
  const catalog = useCatalog();
  useEffect(() => {
    if (store.link !== "open" || !store.connected) return;
    request("integrations").then(setData, () => {});
  }, [store.link, store.connected]);

  if (!data) return html`<div class="card empty">${t("int.loading")}</div>`;

  const installed = byDomain(data.installed);
  const have = new Set(installed.map((item) => item.domain));
  const seen = new Set(data.discovered.map((item) => item.domain));
  const local = installed.filter((item) => connection(item.iot_class) === "local").length;
  const cloud = installed.filter((item) => connection(item.iot_class) === "cloud").length;
  const share = local + cloud ? Math.round((local / (local + cloud)) * 100) : null;
  const newCount = catalog ? catalog.releases.reduce((sum, item) => sum + item.integrations.length, 0) : null;
  const versions = catalog?.releases.map((item) => item.version) || [];

  return html`
    <div class="kpis">
      <${Kpi} label=${t("int.installed")} value=${installed.length} sub=${t("int.entries", { n: data.installed.length })} />
      ${share != null &&
      html`<div class="kpi">
        <div class="label">${t("int.local")}</div>
        <div class="value">${share} <small>%</small></div>
        <div class="sub">${t("int.local.sub", { local, cloud })}</div>
        <div class="split" aria-hidden="true"><i style=${`flex:${local}`}></i><i class="cloud" style=${`flex:${cloud}`}></i></div>
      </div>`}
      <${Kpi} label=${t("int.discovered")} value=${data.discovered.length} sub=${t("int.discovered.sub")} />
      ${newCount != null &&
      versions.length > 0 &&
      html`<${Kpi} label=${t("int.new")} value=${newCount} sub=${t("int.new.sub", { from: versions[versions.length - 1], to: versions[0] })} />`}
    </div>

    <${TadoAccount} />

    ${data.discovered.length > 0 &&
    html`<section>
      <${SectionHead} title=${t("int.discovered")} count=${data.discovered.length}>
        ${store.home.url &&
        html`<a class="btn small" href=${`${store.home.url}/config/integrations/dashboard`} target="_blank" rel="noopener noreferrer">
          <${Icon} name="external" /><span>${t("int.open_ha")}</span>
        </a>`}
      <//>
      <div class="card rows">
        ${data.discovered.map(
          (item) => html`<div class="row">
            <${Glyph} name=${item.name} />
            <span class="row-text"><b>${item.name}</b>${item.title && html`<small>${item.title}</small>`}</span>
            ${connection(item.iot_class) && html`<span class="tag">${t(`iot.${connection(item.iot_class)}`)}</span>`}
          </div>`,
        )}
      </div>
      <p class="muted" style="margin-top:6px">${t("int.discovered.hint")}</p>
    </section>`}

    <section>
      <${SectionHead} title=${t("int.installed")} count=${installed.length} />
      <div class="card rows">
        ${installed.map(
          (item) => html`<div class="row" key=${item.domain}>
            <${Glyph} name=${item.name} />
            <span class="row-text">
              <b>${item.name}${!item.built_in && html` <span class="tag accent">${t("int.custom")}</span>`}</b>
              <small>
                ${[
                  item.devices ? t(item.devices === 1 ? "int.devices.one" : "int.devices", { n: num(item.devices) }) : null,
                  item.entities ? t(item.entities === 1 ? "int.entities.one" : "int.entities", { n: num(item.entities) }) : null,
                  connection(item.iot_class) ? t(`iot.${connection(item.iot_class)}`) : null,
                  item.titles.join(", ") || null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </span>
            <span class=${`tag ${STATUS_TONE[item.status]}`}>${t(`int.state.${item.status}`)}</span>
          </div>`,
        )}
      </div>
    </section>

    ${catalog && catalog.releases.length > 0 && html`<${Catalog} catalog=${catalog} have=${have} seen=${seen} />`}
  `;
}
