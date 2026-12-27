// The pages the assistant makes («Vistas»): the list of them and the frame that shows one.
//
// A page is HTML a model wrote, so it runs shut in (made.py): a sandboxed frame with an origin of its own and no
// network. It is handed one end of a private channel when it starts, and asks through it; this module asks the
// server, which checks each thing again. What changes something needs a tap inside the frame, which only the
// frame's first script (Atalaya's own) can vouch for.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { nameOf } from "../model.js";
import { Sheet } from "../sheet.js";
import { effectiveLang, isDark, store, toast } from "../store.js";

const POSTER = /^api\/tv\/poster\/\d+$/;
const path = (id, what = "") => `api/made/${encodeURIComponent(id)}${what}`;

async function posterOf(address) {
  if (!POSTER.test(address || "")) throw new Error("not a poster");
  const response = await fetch(new URL(address, document.baseURI));
  if (!response.ok) throw new Error("no poster");
  const blob = await response.blob();
  return new Promise((good, bad) => {
    const reader = new FileReader();
    reader.onload = () => good(reader.result);
    reader.onerror = () => bad(new Error("no poster"));
    reader.readAsDataURL(blob);
  });
}

/** What a page asked for, done: its result, or an error with words to show. */
async function answer(page, said) {
  if (said.what === "run") {
    const done = await post(path(page.id, "/run"), { tool: said.tool, args: said.args, tapped: said.tapped === true });
    return done.result;
  }
  if (said.what === "save") return (await post(path(page.id, "/state"), { patch: said.patch }, "PUT")).state;
  if (said.what === "poster") return posterOf(said.path);
  throw new Error("unknown");
}

export function MadeFrame({ page }) {
  const frame = useRef(null);
  const dark = isDark() ? 1 : 0;
  const src = `${path(page.id, "/page")}?dark=${dark}&lang=${effectiveLang()}&v=${page.at}`;
  useEffect(() => {
    let port = null;
    const hello = (event) => {
      // Only its first word: a page that goes elsewhere or starts again is given nothing.
      if (port || event.source !== frame.current?.contentWindow || event.data?.atalaya !== "hello") return;
      const channel = new MessageChannel();
      port = channel.port1;
      port.onmessage = async ({ data: said }) => {
        try {
          port.postMessage({ id: said.id, result: await answer(page, said) });
        } catch (error) {
          port.postMessage({ id: said.id, error: error.message || "error" });
        }
      };
      event.source.postMessage({}, "*", [channel.port2]);
    };
    const changed = ({ detail }) => detail.id === page.id && port?.postMessage({ state: detail.state });
    addEventListener("message", hello);
    addEventListener("atalaya:made", changed);
    // Its address is set now, with somebody listening: its first word is not lost.
    if (frame.current) frame.current.src = new URL(src, document.baseURI).href;
    return () => {
      removeEventListener("message", hello);
      removeEventListener("atalaya:made", changed);
      port?.close();
    };
  }, [src]);
  return html`<iframe key=${src} ref=${frame} class="made-frame" sandbox="allow-scripts" referrerpolicy="no-referrer" title=${page.title}></iframe>`;
}

/** One page open. `onChange` leads to the assistant, to ask for something different in it. */
export function MadeSheet({ page, onClose, onChange }) {
  const [sure, setSure] = useState(false);
  const act = async (work, done) => {
    try {
      await work();
      if (done) done();
    } catch (error) {
      toast(error.message);
    }
  };
  const taps = (page.taps || []).map((name) => t(`made.tap.${name}`));
  return html`<${Sheet}
    expanded
    label=${page.title}
    className="made"
    onClose=${onClose}
    title=${`${page.emoji} ${page.title}`}
    subtitle=${page.about}
  >
    <${MadeFrame} page=${page} />
    <div class="made-foot">
      ${onChange && html`<button type="button" class="btn small ai-btn" onClick=${() => onChange(page)}><${Icon} name="sparkles" />${t("made.change")}</button>`}
      ${page.undo && html`<button type="button" class="btn small" onClick=${() => act(() => post(path(page.id, "/undo")))}><${Icon} name="refresh" />${t("made.undo")}</button>`}
      <button type="button" class=${`btn small${sure ? " danger" : ""}`} onClick=${() => (sure ? act(() => post(path(page.id), undefined, "DELETE"), onClose) : setSure(true))}>
        <${Icon} name="trash" />${t(sure ? "made.delete_sure" : "made.delete")}
      </button>
      ${taps.length > 0 && html`<small class="hint">${t("made.can", { what: taps.join(", ") })}</small>`}
    </div>
  </${Sheet}>`;
}

/** The card of a page in the chat, and its tile in the list. */
export function MadeCard({ page, onOpen }) {
  return html`<button type="button" class="made-card" onClick=${() => onOpen(page.id)}>
    <span class="made-emoji" aria-hidden="true">${page.emoji}</span>
    <span class="made-text"><b>${page.title}</b><small>${page.about || (page.person ? nameOf(store, page.person) : "")}</small></span>
    <${Icon} name="chevron" />
  </button>`;
}

/** Ask the assistant for a page from anywhere: it opens in its workshop with these words written. */
export const askForView = (text) => dispatchEvent(new CustomEvent("atalaya:assistant", { detail: { mode: "views", text } }));
