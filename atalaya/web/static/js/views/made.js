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
import { copyText, linkTo } from "../share.js";
import { SourceLibrary, library } from "./view-library.js";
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
  if (said.what === "tournament" && said.tapped === true &&
    page.tools.some(name=>["esports_season","esports_match","esports_matches","esports_tournament","esports_championships","esports_broadcasts"].includes(name)) &&
    typeof said.key === "string" && /^[a-z0-9]{10}$/.test(said.key) &&
    (!said.day || (typeof said.day === "string" && /^\d{4}-\d\d-\d\d$/.test(said.day))) &&
    (!said.match || (typeof said.match === "string" && /^[\w-]{1,60}$/.test(said.match)))) {
    dispatchEvent(new CustomEvent("atalaya:tournament", {detail:{id:said.key,day:said.day,match:said.match}}));
    return true;
  }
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
  const src = `${path(page.id, "/page")}?dark=${dark}&lang=${effectiveLang()}&v=${page.revision || page.at}`;
  useEffect(() => {
    let port = null;
    const hello = (event) => {
      // Only its first word: a page that goes elsewhere or starts again is given nothing.
      if (port || event.source !== frame.current?.contentWindow || event.data?.atalaya !== "hello") return;
      const channel = new MessageChannel();
      port = channel.port1;
      port.onmessage = async ({ data: said }) => {
        if (said.what === "escape" && document.activeElement === frame.current) {
          dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
          return;
        }
        try {
          port.postMessage({ id: said.id, result: await answer(page, said) });
        } catch (error) {
          port.postMessage({ id: said.id, error: error.message || "error" });
        }
      };
      event.source.postMessage({}, "*", [channel.port2]);
    };
    const changed = ({ detail }) => detail.id === page.id && port?.postMessage({ state: detail.state });
    const refresh = ({ detail }) => detail.id === page.id && port?.postMessage({ refresh: true });
    addEventListener("message", hello);
    addEventListener("atalaya:made", changed);
    addEventListener("atalaya:refresh-view", refresh);
    // Its address is set now, with somebody listening: its first word is not lost.
    if (frame.current) frame.current.src = new URL(src, document.baseURI).href;
    return () => {
      removeEventListener("message", hello);
      removeEventListener("atalaya:made", changed);
      removeEventListener("atalaya:refresh-view", refresh);
      port?.close();
    };
  }, [src]);
  return html`<iframe key=${src} ref=${frame} class="made-frame" sandbox="allow-scripts" referrerpolicy="no-referrer" title=${page.title}></iframe>`;
}

/** One page open. `onChange` leads to the assistant, to ask for something different in it. */
export function MadeSheet({ page, onClose, onChange, onOpen }) {
  const [sure, setSure] = useState(false);
  const [options, setOptions] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [binding, setBinding] = useState(false);
  const [title, setTitle] = useState(page.title);
  const [busy, setBusy] = useState(false);
  const act = async (work, done) => {
    if(busy) return;
    setBusy(true);
    try {
      const result = await work();
      if (done) done(result);
    } catch (error) {
      toast(error.message);
    } finally {setBusy(false)}
  };
  const manage = (action, more={}, done) => act(()=>post(path(page.id,"/manage"), {action, revision:page.revision, ...more}), done);
  const retry = () => act(async () => {
    const { game, year } = page.collection;
    const current = await library("esports_season", { game, year });
    if(current.tables===current.total) return { season:current };
    const scope = !current.directory ? "pandascore" : current.total===current.directory+current.tables ? "directory" : "full";
    return library("esports_import", { game, year, scope, videos:true, refresh:true });
  }, ({season})=>{
    dispatchEvent(new CustomEvent("atalaya:refresh-view", {detail:{id:page.id}}));
    toast(t(season.pending?"made.pending":season.failed?"made.fail":"made.done"));
  });
  const taps = (page.taps || []).map((name) => t(`made.tap.${name}`));
  const pin = t(page.pinned?"made.unpin":"made.pin");
  return html`<${Sheet}
    expanded
    label=${page.title}
    className="made"
    onClose=${onClose}
    title=${`${page.emoji} ${page.title}`}
    subtitle=${page.collection || page.about===page.title?"":page.about}
  >
    <${MadeFrame} page=${page} />
    <div class="made-foot">
      ${page.collection && html`<button type="button" class="btn small" disabled=${busy} onClick=${retry}><${Icon} name="refresh" />${t("made.refresh")}</button>`}
      ${onChange && html`<button type="button" class="btn small ai-btn" onClick=${() => onChange(page)}><${Icon} name="sparkles" />${t("made.change")}</button>`}
      <button type="button" class="btn small icon-only" aria-label=${pin} title=${pin} disabled=${busy} aria-pressed=${String(!!page.pinned)} onClick=${()=>manage(page.pinned?"unpin":"pin")}><${Icon} name="pin" /><span>${pin}</span></button>
      <button type="button" class="btn small icon-only" aria-label=${t("made.options")} title=${t("made.options")} aria-expanded=${String(options)} onClick=${()=>{setOptions(!options);setSure(false);}}><${Icon} name="settings"/><span>${t("made.options")}</span></button>
      ${options && html`<div class="made-actions">
      <button type="button" class="btn small" onClick=${()=>copyText(linkTo("vistas/"+page.id))}>${t("made.link")}</button>
      <button type="button" class="btn small" onClick=${()=>{setTitle(page.title);setRenaming(!renaming)}}>${t("made.rename")}</button>
      <button type="button" class="btn small" onClick=${()=>manage("duplicate",{},({page})=>{toast(t("made.copied"));onOpen?.(page.id)})}><${Icon} name="copy" />${t("made.copy")}</button>
      ${page.tools.includes("source_read") && html`<button type="button" class="btn small" onClick=${()=>setBinding(!binding)}>${t("made.bind")}</button>`}
      ${page.undo && html`<button type="button" class="btn small" onClick=${() => manage("undo")}><${Icon} name="refresh" />${t("made.undo")}</button>`}
      <button type="button" class=${`btn small${sure ? " danger" : ""}`} onClick=${() => (sure ? act(() => post(path(page.id), undefined, "DELETE"), onClose) : setSure(true))}>
        <${Icon} name="trash" />${t(sure ? "made.delete_sure" : "made.delete")}
      </button>
      ${renaming && html`<form class="made-form" onSubmit=${event=>{event.preventDefault();manage("rename",{title},()=>setRenaming(false))}}>
        <input aria-label=${t("made.title_field")} value=${title} maxlength="60" required onInput=${e=>setTitle(e.target.value)} />
        <button type="submit" class="btn small" disabled=${busy||!title.trim()}>${t("made.save")}</button>
      </form>`}
      ${binding && html`<${SourceLibrary} page=${page} onSaved=${()=>setBinding(false)} />`}
      </div>`}
      ${taps.length > 0 && html`<small class="hint">${t("made.can", { what: taps.join(", ") })}</small>`}
    </div>
  </${Sheet}>`;
}

/** The card of a page in the chat, and its tile in the list. */
export function MadeCard({ page, onOpen }) {
  return html`<button type="button" class="made-card" onClick=${() => onOpen(page.id)}>
    <span class="made-emoji" aria-hidden="true">${page.emoji}</span>
    <span class="made-text"><b>${page.title}</b><small>${page.about || (page.person ? nameOf(store, page.person) : "")}</small></span>
    <${Icon} name=${page.pinned?"pin":"chevron"} />
  </button>`;
}

export function PinnedViews() {
  const pages = (store.made || []).filter(page => page.pinned);
  if (!pages.length) return null;
  return html`<nav class="made-pins" aria-label=${t("made.pinned")}>
    ${pages.map(page=>html`<a href=${page.link} key=${page.id}><span aria-hidden="true">${page.emoji}</span>${page.title}</a>`)}
  </nav>`;
}

/** Ask the assistant for a page from anywhere: it opens in its workshop with these words written. */
export const askForView = (text) => dispatchEvent(new CustomEvent("atalaya:assistant", { detail: { mode: "views", text } }));
