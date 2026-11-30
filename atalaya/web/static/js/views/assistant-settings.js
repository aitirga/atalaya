// Settings: whether the assistant is on, and how to plug an MCP client into the house.

import { html, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { SectionHead } from "../ui.js";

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
