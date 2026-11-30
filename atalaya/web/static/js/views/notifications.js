// Home Assistant's notifications: cards on the home view, and a sheet with all of them.

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { dismiss, store } from "../store.js";

/** Bold, code and links: what Home Assistant's notification markdown mostly uses. Never raw HTML. */
function inline(text, key) {
  const out = [];
  const pattern = /\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  let match;
  while ((match = pattern.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const [, bold, code, label, href] = match;
    if (bold) out.push(html`<b key=${`${key}-${match.index}`}>${bold}</b>`);
    else if (code) out.push(html`<code key=${`${key}-${match.index}`}>${code}</code>`);
    else out.push(link(label, href, `${key}-${match.index}`));
    last = pattern.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function link(label, href, key) {
  // A path inside Home Assistant only makes sense when we know where Home Assistant is.
  const base = store.home.url;
  const url = /^https?:\/\//i.test(href) ? href : href.startsWith("/") && base ? `${base}${href}` : null;
  return url
    ? html`<a key=${key} href=${url} target="_blank" rel="noopener noreferrer">${label}</a>`
    : html`<b key=${key}>${label}</b>`;
}

export function Message({ text }) {
  const paragraphs = text.trim().split(/\n\s*\n/);
  return paragraphs.map(
    (paragraph, i) => html`<p key=${i}>
      ${paragraph.split("\n").map((line, j) => html`${j > 0 && html`<br />`}${inline(line.replace(/^\s*[-*]\s+/, "• "), `${i}-${j}`)}`)}
    </p>`,
  );
}

export function NotificationCard({ item, open = false }) {
  const [expanded, setExpanded] = useState(open);
  const title = item.title || item.message.split("\n")[0].slice(0, 80);
  return html`<article class=${`notif${expanded ? " expanded" : ""}`}>
    <span class="notif-icon"><${Icon} name="bell" /></span>
    <button type="button" class="notif-body" aria-expanded=${String(expanded)} onClick=${() => setExpanded(!expanded)}>
      <span class="notif-top"><b>${title}</b><time>${ago(item.created) || ""}</time></span>
      <span class="notif-text"><${Message} text=${item.message} /></span>
    </button>
    <button type="button" class="round small" aria-label=${t("notif.dismiss")} title=${t("notif.dismiss")} onClick=${() => dismiss(item.id)}>
      <${Icon} name="x" />
    </button>
  </article>`;
}

const ON_HOME = 2;

/** The newest notifications on the home view, with a way to the rest. */
export function NotificationStack({ items, onOpen }) {
  if (!items.length) return null;
  return html`<section class="notifs" aria-label=${t("notif.title")}>
    ${items.slice(0, ON_HOME).map((item) => html`<${NotificationCard} key=${item.id} item=${item} />`)}
    ${items.length > ON_HOME && html`<button type="button" class="btn small more" onClick=${onOpen}>${t("notif.more", { n: items.length })}</button>`}
  </section>`;
}

export function NotificationsPanel({ items, onClose }) {
  const clearAll = () => items.forEach((item) => dismiss(item.id));
  return html`<${Sheet}
    label=${t("notif.title")}
    title=${t("notif.title")}
    subtitle=${items.length ? t("notif.count", { n: items.length }) : t("notif.none")}
    onClose=${onClose}
    actions=${items.length > 1 && html`<button type="button" class="btn small" onClick=${clearAll}>${t("notif.dismiss_all")}</button>`}
  >
    ${items.length === 0
      ? html`<div class="empty"><${Icon} name="check" /><p>${t("notif.none")}</p></div>`
      : items.map((item) => html`<${NotificationCard} key=${item.id} item=${item} open />`)}
  <//>`;
}
