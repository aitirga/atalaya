// Settings: whether the assistant is on, and how to plug an MCP client into the house.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { costEstimate } from "../ai-cost.js";
import { effectiveLang, setCards } from "../store.js";
import { SectionHead, Toggle } from "../ui.js";
import { AgentSettings } from "./agents.js";

function AlexaStatus() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!open) return;
    let active = true;
    let timer;
    async function refresh() {
      try {
        const status = await getJson("api/alexa/status");
        if (active) {
          setData(status);
          setError(false);
        }
      } catch {
        if (active) setError(true);
      }
      if (active) timer = setTimeout(refresh, 4000);
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [open]);
  return html`<div class="alexa-status">
    <button type="button" class="btn small" aria-expanded=${open} onClick=${() => setOpen(!open)}>
      <${Icon} name="mic" />${t(open ? "alexa.close" : "alexa.open")}
    </button>
    ${open && (error
      ? html`<p class="muted" role="alert">${t("alexa.unavailable")}</p>`
      : !data
        ? html`<p class="muted">${t("loading")}</p>`
        : html`<div class="alexa-report">
            <p class="ai-line"><span class=${`dot ${data.paired ? "ok" : ""}`}></span>
              ${t(!data.configured ? "alexa.off" : data.paired ? "alexa.paired" : "alexa.waiting")}
            </p>
            <p class="muted">${data.remote ? t("alexa.echos", { n: data.echos }) : t("alexa.remoteOff")}</p>
            ${data.dictionary && html`<p class="muted">${t("alexa.dictionary", { n: data.dictionary })}</p>`}
            ${data.daily && html`<p class="muted">${t("alexa.daily", data.daily)} ${data.daily.retry
              ? t("alexa.dailyRetry") : t("alexa.dailyHint")}</p>`}
            ${data.series && html`<p class="muted">${t("alexa.series")}</p>`}
            ${data.video_paused && html`<p class="ai-line"><span class="dot ok"></span>${t("alexa.video_paused")}</p>`}
            ${data.configured && html`<p>${t("alexa.try")}</p>`}
            <h3>${t("alexa.recent")}</h3>
            <div class="alexa-events" aria-live="polite">
              ${data.recent.length === 0 && html`<p class="muted">${t("alexa.empty")}</p>`}
              ${data.recent.map((event) => html`<div class="alexa-event">
                <time>${new Date(event.at * 1000).toLocaleTimeString()}</time>
                <span>${t("alexa." + event.source)} · ${t("alexa." + event.status)}
                  ${event.route && html` · ${t("alexa." + event.route)}`}
                  ${event.ms != null && html` · ${event.ms} ms`}
                  ${event.delivery && html` · ${t("alexa." + event.delivery)}`}
                  ${event.intent && html`<small class="alexa-intent">${t("alexa.intent")} · ${event.intent}</small>`}
                </span>
              </div>`)}
            </div>
            <p class="muted">${t("alexa.hint")}</p>
            <a class="btn small" href="api/alexa/model" download="atalaya-es-ES.json">${t("alexa.model")}</a>
          </div>`)}
  </div>`;
}

function WeeklyCost() {
  const [estimate, setEstimate] = useState(null);
  useEffect(() => {
    let active = true;
    getJson("api/assistant/usage?days=7")
      .then(({ rows }) => { if (active) setEstimate(costEstimate(rows)); })
      .catch(() => { /* The assistant settings still work without usage data. */ });
    return () => { active = false; };
  }, []);
  if (!estimate?.calls) return null;
  const usd = new Intl.NumberFormat(effectiveLang(), { style: "currency", currency: "USD" });
  return html`<details class="ai-cost">
    <summary>${t("sys.ai.week")} · ${usd.format(estimate.total)}</summary>
    <p>${t("sys.ai.parts", { tokens: usd.format(estimate.tokens), web: usd.format(estimate.web) })}</p>
    <small class="muted">${t("sys.ai.estimate", { n: estimate.excluded })}</small>
  </details>`;
}

export function AssistantSettings({ store }) {
  const [command, setCommand] = useState(null);
  const [copied, setCopied] = useState(false);
  const info = store.assistant || {};
  const show = async () => {
    try {
      const details = await getJson("api/ai/mcp");
      const endpoint = new URL(details.path, document.baseURI).href;
      setCommand(`claude mcp add --transport http atalaya ${endpoint} --header "Authorization: Bearer ${details.token}"`);
    } catch (error) {
      setCommand(error.message);
    }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* the clipboard needs HTTPS on most browsers: the text is there to select */
    }
  };
  return html`<section>
    <${SectionHead} title=${t("sys.assistant")} />
    <div class="card ai-settings">
      <p class="ai-line">
        <span class=${`dot ${info.enabled ? "ok" : ""}`}></span>
        ${info.enabled ? t("sys.assistant.on", { model: info.model, voice: info.voice_model }) : t("sys.assistant.off")}
      </p>
      ${info.quick_model && html`<small class="muted">${t("sys.ai.quick")} · ${info.quick_model}</small>`}
      <div class="ai-line">
        <span class="grow">${t("sys.ai.cards")}<small class="muted">${t("sys.ai.cards.help")}</small></span>
        <${Toggle} on=${store.cards} onChange=${setCards} label=${t("sys.ai.cards")} />
      </div>
      ${store.viewer.everyone && html`<${AgentSettings} />`}
      ${info.enabled && html`<${WeeklyCost} />`}
      <${AlexaStatus} />
      <h3>${t("sys.mcp")}</h3>
      <p class="muted">${t("sys.mcp.about")}</p>
      ${command
        ? html`<pre class="draft-yaml mcp-command">${command}</pre>
            <button type="button" class="btn small" onClick=${copy}><${Icon} name=${copied ? "check" : "external"} />${t(copied ? "sys.mcp.copied" : "sys.mcp.copy")}</button>`
        : store.viewer.everyone
          ? html`<button type="button" class="btn small" onClick=${show}><${Icon} name="bolt" />${t("sys.mcp.show")}</button>`
          : html`<p class="muted">${t("sys.mcp.owner")}</p>`}
    </div>
  </section>`;
}
