// How things are used, in a few steps: folded beside each thing, and all together in Settings.

import { html } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store } from "../store.js";
import { SectionHead } from "../ui.js";
import "../strings-howto.js";

/** Each topic and how many steps it has (how.<topic>.1…, strings-howto.js). */
export const TOPICS = { accounts: 6, chat: 4, views: 7, find: 4, esports: 7, mac: 5 };

/** One topic, folded unless `open`. */
export function Howto({ topic, open = false }) {
  const steps = Array.from({ length: TOPICS[topic] }, (_, i) => t(`how.${topic}.${i + 1}`));
  return html`<details class="howto" open=${open}>
    <summary><${Icon} name="info" /><span>${t(`how.${topic}`)}</span><${Icon} name="down" /></summary>
    <ol>${steps.map((step) => html`<li key=${step}>${step}</li>`)}</ol>
  </details>`;
}

/** Whether a topic is for whoever looks: the accounts are the owner's, and the Mac is shown only to its own. */
const theirs = (topic) => (topic === "accounts" ? store.viewer?.everyone : topic === "mac" ? store.pc?.mac?.macs?.length > 0 : true);

export function HowtoSection() {
  return html`<section>
    <${SectionHead} title=${t("how.title")} />
    <div class="card howto-all">${Object.keys(TOPICS).filter(theirs).map((topic) => html`<${Howto} key=${topic} topic=${topic} />`)}</div>
  </section>`;
}
