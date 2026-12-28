// The assistant: a chat to drive the house, a workshop that writes automations, and a voice.
// Nothing is saved: the conversation lives in this tab until it is reloaded or cleared.

import { cardAttrs } from "../blocks.js";
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { canListen, chat, saveDraft, secureUrl, startVoice } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { nameOf } from "../model.js";
import { Portal, Sheet } from "../sheet.js";
import { effectiveLang, store, toast } from "../store.js";
import { Howto } from "./howto.js";
import { MadeCard, MadeSheet } from "./made.js";
import { SavedViews, SourceLibrary } from "./view-library.js";
import { ShoppingChatCard } from "./shopping.js";

// Read-only tools are not worth a card: the person cares about what changed.
const QUIET_TOOLS = new Set(["shopping_list", "home_overview", "search_entities", "get_states", "get_history", "list_appliances", "appliance_energy", "list_routines", "get_routine", "notify_targets", "view_list", "view_get", "tv_find", "tv_watched", "tv_show_info", "esports_search", "esports_championships", "esports_briefing", "esports_replays", "creators_feed"]);
const SUGGESTIONS = {
  chat: ["suggest.chat.1", "suggest.chat.2", "suggest.chat.3", "made.sc2"],
  build: ["suggest.build.1", "suggest.build.2", "suggest.build.3"],
  views: ["made.sc2", "suggest.views.1", "suggest.views.2", "suggest.views.3"],
};

// One conversation per mode, kept while the tab is open (closing the sheet does not lose it).
const memory = { chat: [], build: [], views: [] };
const MODES = { chat: "chat", build: "bolt", views: "grid" }; // and the icon of each
let nextKey = 1;

/** What the model is sent: the words, and the drafts as YAML so it can revise them. */
function history(items) {
  return items
    .map((item) => {
      if (item.kind === "user") return { role: "user", content: item.text };
      if (item.kind === "assistant" && item.text) return { role: "assistant", content: item.text };
      if (item.kind === "view") return { role: "assistant", content: `Vista guardada: ${item.view.title} (id ${item.view.id})` };
      if (item.kind === "matches") return { role: "assistant", content: item.matches.map(m=>`${m.name} (id ${m.championship}, match ${m.id})`).join(", ") };
      if (item.kind === "views") return { role: "assistant", content: item.views.map(v=>`${v.title} (id ${v.id})`).join(", ") };
      if (item.kind === "sources") return { role: "assistant", content: item.sources.map(s=>`Fuente ${s.title} (id ${s.id})`).join(", ") };
      if (item.kind === "draft") return { role: "assistant", content: `Borrador (${item.draft.kind}):\n\`\`\`yaml\n${item.draft.yaml}\n\`\`\`` };
      return null;
    })
    .filter(Boolean);
}

const VERBS = {
  turn_on: "action.on",
  turn_off: "action.off",
  toggle: "action.toggle",
  set_temperature: "action.temperature",
  set_hvac_mode: "action.mode",
  set_cover_position: "action.position",
  open_cover: "action.open",
  close_cover: "action.close",
  select_option: "action.select",
  press: "action.press",
  set_value: "action.value",
  trigger: "action.trigger",
  select_source: "action.source",
  volume_set: "action.volume",
  add_item: "action.add",
};

/** "Encender · Lectura, Sofá" from a tool call. */
function actionLabel(event) {
  const args = event.arguments || {};
  if (event.name === "control_appliance") {
    const appliance = store.appliances.find((item) => item.id === args.appliance);
    return `${t(`appliance.action.${args.action}`)} · ${appliance?.name || args.appliance}`;
  }
  const service = args.service || "";
  if(!service) return [String(event.name || "").replaceAll("_", " "), args.title || args.channel || args.game].filter(Boolean).join(" · ");
  const verb = VERBS[service] ? t(VERBS[service]) : `${args.domain}.${service}`;
  const names = [
    ...(args.entity_id || []).map((id) => nameOf(store, id)),
    ...(args.area_id || []).map((id) => store.areas.find((area) => area.id === id)?.name || id),
  ];
  return names.length ? `${verb} · ${names.join(", ")}` : verb;
}

function Message({ item, onSave, onView, onSource }) {
  if (item.kind === "user") return html`<div class="msg me">${item.text}</div>`;
  if (item.kind === "assistant") return html`<div ...${cardAttrs(item.design)} class=${`msg ai${item.live ? " live" : ""}`}>${item.text}</div>`;
  if (item.kind === "action")
    return html`<div class=${`act${item.ok ? "" : " bad"}`} title=${item.error || ""}>
      <${Icon} name=${item.ok ? "check" : "alert"} /><span>${item.ok ? item.label : `${item.label}: ${item.error}`}</span>
    </div>`;
  if (item.kind === "error") return html`<div class="act bad"><${Icon} name="alert" /><span>${item.text}</span></div>`;
  if (item.kind === "draft") return html`<${Draft} item=${item} onSave=${onSave} />`;
  if (item.kind === "view") return html`<${MadeCard} page=${(store.made || []).find((page) => page.id === item.view.id) || item.view} onOpen=${onView} />`;
  if (item.kind === "sources") return html`<div class="made-list">${item.sources.map(row=>html`<button type="button" class="made-card" key=${row.id} onClick=${()=>onSource(row)}>
    <${Icon} name="grid" /><span class="made-text"><b>${row.title}</b><small>${row.format.toUpperCase()} · ${t(row.query?"made.matching_rows":row.count===1?"made.row":"made.rows",{count:row.count,hits:row.matches})}</small></span>
    <${Icon} name="chevron" /></button>`)}</div>`;
  if (item.kind === "matches") return html`<div class="made-list">${item.matches.map(m=>html`<button type="button" class="made-card" key=${m.id}
    onClick=${()=>dispatchEvent(new CustomEvent("atalaya:tournament",{detail:{id:m.championship,day:m.date,match:m.id}}))}>
    <${Icon} name=${m.watchable?"play":"trophy"} />
    <span class="made-text"><b>${m.a&&m.b?m.a+" vs "+m.b:t("made.match_n",{n:m.number})}</b><small>${m.name} · ${m.date}</small></span>
    <${Icon} name="chevron" /></button>`)}</div>`;
  if (item.kind === "views") return html`<div class="made-list">${item.views.map(page=>html`<${MadeCard} key=${page.id} page=${page} onOpen=${onView}/>`)}</div>`;
  if (item.kind === "shopping") return html`<${ShoppingChatCard} name=${item.name} result=${item.result} />`;
  return null;
}

function Draft({ item, onSave }) {
  const [open, setOpen] = useState(false);
  const { draft } = item;
  return html`<article class=${`draft${item.saved ? " saved" : ""}`}>
    <header>
      <span class="draft-kind"><${Icon} name=${draft.kind === "automation" ? "bolt" : "play"} />${t(`draft.${draft.kind}`)}</span>
      <h4>${draft.config.alias}</h4>
      ${draft.config.description && html`<p>${draft.config.description}</p>`}
    </header>
    ${draft.warnings?.length > 0 && html`<ul class="draft-warn">${draft.warnings.map((warning) => html`<li><${Icon} name="alert" />${warning}</li>`)}</ul>`}
    <button type="button" class="draft-toggle" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
      ${t(open ? "draft.hide" : "draft.show")}<${Icon} name=${open ? "up" : "down"} />
    </button>
    ${open && html`<pre class="draft-yaml">${draft.yaml}</pre>`}
    <div class="draft-actions">
      ${item.saved
        ? html`<span class="draft-done"><${Icon} name="check" />${t("draft.saved")}</span>`
        : html`<button type="button" class="btn ai-btn" disabled=${item.saving} onClick=${() => onSave(item)}>
            <${Icon} name="check" />${t(item.saving ? "draft.saving" : "draft.save")}
          </button>`}
    </div>
  </article>`;
}

function VoiceButton({ voice, onToggle }) {
  const state = voice?.state || "off";
  const active = state !== "off" && state !== "ended";
  return html`<button
    type="button"
    class=${`mic ${active ? `on ${state}` : ""}`}
    aria-pressed=${String(active)}
    aria-label=${t(active ? "voice.stop" : "voice.start")}
    title=${t(active ? "voice.stop" : "voice.start")}
    onClick=${onToggle}
  >
    <span class="rings" aria-hidden="true"></span>
    <${Icon} name=${active ? "stop" : "mic"} />
  </button>`;
}

export function AssistantPanel({ onClose, start }) {
  const [mode, setMode] = useState(store.assistant?.enabled ? start?.mode || "chat" : "views");
  const [viewId, setViewId] = useState(start?.viewId || null);
  const [area, setArea] = useState(start?.text ? "workshop" : "library");
  const [pickedSource, setPickedSource] = useState(null);
  const [items, setItems] = useState(memory[mode]);
  const [text, setText] = useState(start?.text || "");
  const [busy, setBusy] = useState(false);
  const [voice, setVoice] = useState(null); // {state, handle}
  const list = useRef(null);
  const input = useRef(null);
  const abort = useRef(null);
  const voiceRef = useRef(null);

  const update = (change) =>
    setItems((current) => {
      const next = change(current);
      memory[mode] = next;
      return next;
    });

  useEffect(() => setItems(memory[mode]), [mode]);
  useEffect(() => {
    if(start?.viewId) setViewId(start.viewId);
  }, [start?.viewId]);
  useEffect(() => {
    if (mode === "views" && area!=="workshop") return;
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [items, busy, area]);
  useEffect(() => () => {
    abort.current?.abort();
    voiceRef.current?.stop();
  }, []);

  const push = (item) => update((current) => [...current, { key: nextKey++, ...item }]);

  const onToolEvent = (event) => {
    if (event.draft) {
      push({ kind: "draft", draft: event.draft });
    } else if (event.view) {
      push({ kind: "view", view: event.view });
      setViewId(event.view.id);
    } else if (event.shopping) {
      push({ kind: "shopping", name: event.shopping.name, result: event.shopping.result });
    } else if (!QUIET_TOOLS.has(event.name) || !event.ok) {
      push({ kind: "action", label: actionLabel(event), ok: event.ok, error: event.error });
    }
  };

  const send = async (words) => {
    const message = (words ?? text).trim();
    if (!message || busy) return;
    if (mode==="views") setArea("workshop");
    setText("");
    const before = memory[mode];
    push({ kind: "user", text: message });
    setBusy(true);
    abort.current = new AbortController();
    try {
      await chat({
        cards: store.cards,
        messages: [...history(before), { role: "user", content: message }],
        mode,
        lang: effectiveLang(),
        signal: abort.current.signal,
        onEvent: (event) => {
          if (event.type === "reply") push({ kind: "assistant", text: event.text, design: event.design });
          else if (event.type === "error") push({ kind: "error", text: event.error });
          else if (event.type === "draft") onToolEvent({ draft: event.draft });
          else if (event.type === "view") onToolEvent({ view: event.view });
          else if (event.type === "views" && event.views?.length) push({kind:"views",views:event.views});
          else if (event.type === "sources" && event.sources?.length) push({kind:"sources",sources:event.sources});
          else if (event.type === "matches" && event.matches?.length) push({kind:"matches",matches:event.matches});
          else if (event.type === "shopping") onToolEvent({ shopping: event });
          else if (event.type === "tool") onToolEvent(event);
        },
      });
    } catch (error) {
      if (error.name !== "AbortError") push({ kind: "error", text: error.message });
    } finally {
      setBusy(false);
      input.current?.focus();
    }
  };

  const save = async (item) => {
    update((current) => current.map((other) => (other.key === item.key ? { ...other, saving: true } : other)));
    try {
      const result = await saveDraft(item.draft);
      update((current) => current.map((other) => (other.key === item.key ? { ...other, saving: false, saved: true } : other)));
      toast(t("draft.saved_toast", { name: result.alias }));
    } catch (error) {
      update((current) => current.map((other) => (other.key === item.key ? { ...other, saving: false } : other)));
      toast(error.message);
    }
  };

  const toggleVoice = async () => {
    if (voiceRef.current) {
      voiceRef.current.stop();
      voiceRef.current = null;
      setVoice(null);
      return;
    }
    if (!canListen()) {
      const secure = secureUrl(store.assistant.https_port);
      push({ kind: "error", text: secure ? t("voice.https", { url: secure }) : t("voice.unsupported") });
      return;
    }
    let liveKey = null;
    const recent = history(memory[mode])
      .slice(-8)
      .map((m) => `${m.role}: ${m.content}`)
      .join("\n");
    // It returns at once and records while it connects; failures arrive as an "ended" state.
    voiceRef.current = startVoice({
      lang: effectiveLang(),
      recent,
      onEvent: (event) => {
        if (event.type === "state") {
          if (event.state === "ended") {
            voiceRef.current = null;
            setVoice(null);
            if (event.error) push({ kind: "error", text: t(`voice.error.${event.error}`) === `voice.error.${event.error}` ? event.error : t(`voice.error.${event.error}`) });
          } else setVoice({ state: event.state });
        } else if (event.type === "user") {
          push({ kind: "user", text: event.text });
        } else if (event.type === "assistant") {
          if (liveKey == null) {
            liveKey = nextKey;
            push({ kind: "assistant", text: event.text, live: !event.done });
          } else {
            const key = liveKey;
            update((current) => current.map((item) => (item.key === key ? { ...item, text: event.text, live: !event.done } : item)));
          }
          if (event.done) liveKey = null;
        } else if (event.type === "tool") {
          onToolEvent(event);
        }
      },
    });
  };

  const clear = () => {
    abort.current?.abort();
    memory[mode] = [];
    setItems([]);
  };

  const view = viewId && (store.made || []).find((page) => page.id === viewId);
  const openSource = row => {
    if (busy) return;
    setMode("views");
    setPickedSource(row);
    setArea("sources");
  };
  const change = (page) => {
    setViewId(null);
    if (!busy) setMode("views");
    setArea("workshop");
    setText(t("made.change_text", { title: page.title+" · "+page.id }));
    setTimeout(() => input.current?.focus(), 60);
  };

  const listening = voice && voice.state !== "ended";
  const library = mode==="views" && area!=="workshop";
  const direct = !store.assistant?.enabled;
  const suggestions = direct ? ["made.list_views","made.list_sources","made.sc2"] : SUGGESTIONS[mode];
  const status = listening ? t(`voice.state.${voice.state}`) : busy ? t(mode === "views" ? "assistant.views.busy" : "assistant.thinking") : null;

  return html`<${Sheet}
    expanded=${!!start}
    label=${t("assistant.title")}
    className="assistant"
    onClose=${onClose}
    title=${html`<span class="ai-title"><${Icon} name="sparkles" />${t("assistant.title")}</span>`}
    subtitle=${t(`assistant.${mode}.sub`)}
    actions=${items.length > 0 && html`<button type="button" class="round" title=${t("assistant.clear")} aria-label=${t("assistant.clear")} onClick=${clear}><${Icon} name="refresh" /></button>`}
  >
    ${!direct && html`<nav class="seg ai-modes">
      ${Object.keys(MODES).map(
        (name) => html`<button type="button" aria-current=${mode === name ? "page" : null} onClick=${() => !busy && setMode(name)}>
          <${Icon} name=${MODES[name]} />${t(`assistant.mode.${name}`)}
        </button>`,
      )}
    </nav>`}
    ${mode==="views" && html`<nav class="made-sections">
      ${["library","sources","workshop"].map(name=>html`<button type="button" key=${name}
        aria-pressed=${String(name===area)} onClick=${()=>{setPickedSource(null);setArea(name)}}>${t(direct && name==="workshop" ? "made.direct" : "made."+name)}</button>`)}
    </nav>`}
    ${mode==="views" && html`<div class="ai-log" hidden=${!library}>
      <div hidden=${area!=="library"}><${SavedViews} Card=${MadeCard} onOpen=${setViewId} /></div>
      ${area==="sources" && html`<${SourceLibrary} key=${pickedSource?.id} initial=${pickedSource} onOpen=${setViewId} />`}
    </div>`}
    <div class="ai-log" hidden=${library} ref=${list} aria-live="polite">
      ${items.length === 0 &&
      html`<div class="ai-empty">
        <p>${t(direct ? "made.direct_help" : `assistant.${mode}.hello`)}</p>
        ${mode !== "build" && html`<${Howto} key=${mode} topic=${mode} />`}
        <div class="ai-suggest">
          ${suggestions.filter(key=>key!=="made.sc2" || store.esports).map((key) => html`<button type="button" onClick=${() => send(t(key))}>${t(key)}</button>`)}
        </div>
      </div>`}
      ${items.map((item) => html`<${Message} key=${item.key} item=${item} onSave=${save} onView=${setViewId} onSource=${openSource} />`)}
      ${status && html`<div class="ai-status"><span class="dots"><i></i><i></i><i></i></span>${status}</div>`}
    </div>
    ${mode==="views" && area==="sources" ? null : html`<form
      class="ai-input"
      onSubmit=${(event) => {
        event.preventDefault();
        send();
      }}
    >
      ${mode === "chat" && html`<${VoiceButton} voice=${voice} onToggle=${toggleVoice} />`}
      <input
        ref=${input}
        type="text"
        enterkeyhint="send"
        autocomplete="off"
        placeholder=${t(direct ? "made.direct_hint" : listening ? "voice.placeholder" : `assistant.${mode}.placeholder`)}
        value=${text}
        onInput=${(event) => setText(event.target.value)}
      />
      <button type="submit" class="send" disabled=${busy || !text.trim()} aria-label=${t("assistant.send")} title=${t("assistant.send")}>
        <${Icon} name="send" />
      </button>
    </form>`}
    ${!library && html`<p class="ai-foot">${t("assistant.ephemeral")}</p>`}
    ${view && html`<${Portal}><${MadeSheet} key=${view.id} page=${view} onOpen=${setViewId} onClose=${() => {
      if (start?.viewId===view.id) onClose();
      else setViewId(null);
    }} onChange=${store.assistant?.enabled ? change : null} /></${Portal}>`}
  </${Sheet}>`;
}

/** The button that opens it, for the top bar. */
export function AssistantButton({ onOpen }) {
  if (!store.assistant?.enabled) return html`<a class="iconbtn ai" href="#/vistas" aria-label=${t("assistant.mode.views")} title=${t("assistant.mode.views")}><${Icon} name="grid"/></a>`;
  return html`<button type="button" class="iconbtn ai" aria-label=${t("assistant.title")} title=${t("assistant.title")} onClick=${onOpen}>
    <${Icon} name="sparkles" />
  </button>`;
}
