// «De Aitor», «De Gerard»: each person's own corner of Casa › Tools. It holds their links, the webs they published
// from their computer and the views the assistant made for them, and what the others chose to share. The server
// sends each device its own person's alone (own_tools.py), so a device that is nobody's has no such corner.

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { nameOf } from "../model.js";
import { ownAndShared, safeUrl, shortUrl, viewsOf } from "../own-tools.js";
import { PanelHub } from "../panels.js";
import { Sheet } from "../sheet.js";
import { store, toast } from "../store.js";
import "../strings-own-tools.js";
import { Toggle } from "../ui.js";

const BLANK = { url: "", title: "", emoji: "", note: "", shared: false };

function open(item) {
  const url = safeUrl(item.url);
  if (url) window.open(url, "_blank", "noopener,noreferrer");
  else toast(t("own.bad"));
}

/** A link to add or to change. Who sees everybody may add one for somebody else. */
function LinkForm({ item, onDone }) {
  const me = store.viewer.person;
  const [draft, setDraft] = useState(item || BLANK);
  const [person, setPerson] = useState(me);
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const people = item || !store.viewer.everyone ? [] : Object.keys(store.states).filter((id) => id.startsWith("person."));
  const set = (key, value) => setDraft((old) => ({ ...old, [key]: value }));
  const act = async (work, said) => {
    if (busy) return;
    setBusy(true);
    try {
      await work();
      toast(said);
      onDone();
    } catch (error) {
      toast(error.message);
      setBusy(false);
    }
  };
  const save = (event) => {
    event.preventDefault();
    const other = person !== me;
    act(
      () => post("api/own-tools", { ...draft, ...(other ? { person } : {}) }),
      other ? t("own.saved_for", { name: nameOf(store, person) }) : t("own.saved"),
    );
  };
  const field = (key, more) => html`<label class=${`own-field ${key}`}>
    <span>${t(`own.${key === "title" ? "name" : key}`)}</span>
    <input value=${draft[key]} onInput=${(event) => set(key, event.currentTarget.value)} ...${more} />
  </label>`;
  return html`<form class="own-form" onSubmit=${save}>
    ${field("url", { type: "text", inputmode: "url", autocapitalize: "off", autocorrect: "off", spellcheck: false, required: true, maxlength: 600, placeholder: "https://" })}
    <div class="own-pair">
      ${field("emoji", { maxlength: 8, placeholder: "🔗" })}
      ${field("title", { maxlength: 40, placeholder: t("own.name.hint") })}
    </div>
    ${field("note", { maxlength: 80 })}
    ${people.length > 1 &&
    html`<div class="own-field"><span>${t("own.for")}</span>
      <div class="chips" role="group" aria-label=${t("own.for")}>
        ${people.map((id) => html`<button type="button" key=${id} class="chip" aria-pressed=${String(id === person)} onClick=${() => setPerson(id)}>${id === me ? t("own.me") : nameOf(store, id)}</button>`)}
      </div>
    </div>`}
    <div class="own-share"><span>${t("own.shared")}</span><${Toggle} on=${draft.shared} label=${t("own.shared")} onChange=${(next) => set("shared", next)} /></div>
    <div class="own-actions">
      <button type="submit" class=${`btn primary${busy ? " busy" : ""}`} disabled=${busy || !draft.url.trim()}><${Icon} name="check" />${t("own.save")}</button>
      ${item &&
      html`<button type="button" class=${`btn${sure ? " danger" : ""}`} disabled=${busy}
        onClick=${() => (sure ? act(() => post(`api/own-tools?id=${encodeURIComponent(item.id)}`, undefined, "DELETE"), t("own.removed")) : setSure(true))}>
        <${Icon} name="trash" />${t(sure ? "own.remove_sure" : "own.remove")}
      </button>`}
    </div>
  </form>`;
}

/** What «Añadir» offers: a view made by the assistant, when it is on, or a link. */
function AddSheet({ onClose }) {
  return html`<${Sheet} expanded label=${t("own.new")} title=${t("own.new")} className="own-sheet" onClose=${onClose}>
    ${store.assistant?.enabled &&
    html`<a class="own-make" href="#/vistas" onClick=${onClose}>
        <span class="own-make-icon"><${Icon} name="grid" /></span>
        <span><b>${t("own.make")}</b><small>${t("own.make.sub")}</small></span>
        <${Icon} name="chevron" />
      </a>
      <div class="group-title"><span>${t("own.or")}</span></div>`}
    <${LinkForm} onDone=${onClose} />
  <//>`;
}

function EditSheet({ items, onClose }) {
  const [id, setId] = useState(null);
  const item = items.find((one) => one.id === id);
  return html`<${Sheet} expanded label=${t("own.edit.title")} title=${t(item ? "own.edit.one" : "own.edit.title")} className="own-sheet" onClose=${onClose}>
    ${item
      ? html`<${LinkForm} key=${item.id} item=${item} onDone=${() => setId(null)} />`
      : items.length
        ? html`<div class="own-list">
            ${items.map((one) => html`<button type="button" key=${one.id} class="own-make" onClick=${() => setId(one.id)}>
              <span class="own-make-icon">${one.emoji || html`<${Icon} name="external" />`}</span>
              <span><b>${one.title}</b><small>${shortUrl(one.url)}</small></span>
              <${Icon} name="pen" />
            </button>`)}
          </div>`
        : html`<p class="hint">${t("own.none")}</p>`}
  <//>`;
}

export function OwnTools() {
  const [sheet, setSheet] = useState(null);
  const me = store.viewer.person;
  if (!me || store.guest) return null;
  const { mine, shared } = ownAndShared(store.ownTools, me);
  const tile = (item, place) => ({
    id: item.id,
    title: item.title,
    emoji: item.emoji,
    icon: "external",
    hint: item.note || shortUrl(item.url),
    place,
    onOpen: () => open(item),
  });
  const tiles = [
    ...mine.map((item) => tile(item)),
    ...viewsOf(store.made, me).map((page) => ({
      id: `view-${page.id}`,
      title: page.title,
      emoji: page.emoji,
      icon: "grid",
      hint: page.about,
      place: t("own.view"),
      onOpen: () => (location.hash = `#/vistas/${page.id}`),
    })),
    ...shared.map((item) => tile(item, t("own.from", { name: nameOf(store, item.person) }))),
    { id: "own-add", kind: "own-add", title: t("own.add"), icon: "plus", hint: t("own.add.hint"), onOpen: () => setSheet("add") },
  ];
  const title = t("own.title", { name: nameOf(store, me) });
  return html`<section aria-label=${title}>
    <div class="own-head">
      <h2 class="hub-title">${title}</h2>
      ${mine.length > 0 && html`<button type="button" class="own-edit" onClick=${() => setSheet("edit")}>${t("own.edit")}</button>`}
    </div>
    <${PanelHub} tiles=${tiles} label=${title} />
    ${sheet === "add" && html`<${AddSheet} onClose=${() => setSheet(null)} />`}
    ${sheet === "edit" && html`<${EditSheet} items=${mine} onClose=${() => setSheet(null)} />`}
  </section>`;
}
