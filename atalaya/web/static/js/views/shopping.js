// The shopping list: one card per aisle, ticked off like a reminders list, fed from here, the assistant and Siri.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import {
  AISLES,
  AISLE_ORDER,
  addItem,
  addText,
  aisleOf,
  byAisle,
  clearCart,
  inCart,
  pending,
  remove,
  setDone,
  setStaple,
  siriEndpoint,
  snooze,
  stapleInfo,
  unsent,
  update,
} from "../shopping.js";
import { Sheet } from "../sheet.js";
import { effectiveLang, store } from "../store.js";
import { secureUrl } from "../assistant.js";
import { SectionHead } from "../ui.js";
import { useStripMenu } from "./quick-actions.js";

const TICK_MS = 900; // a ticked item lingers in its aisle before it moves to the cart
const FRESH_MS = 2600;
const RHYTHMS = [3, 7, 14, 30];
const SOURCE_ICON = { siri: "wave", alexa: "wave", chat: "sparkles", voice: "sparkles", mcp: "bolt", suggestion: "repeat" };

const countText = (n) => (n === 0 ? t("shop.count.none") : n === 1 ? t("shop.count.one") : t("shop.count.many", { n }));
const whenAdded = (item) => (item.added ? ago(new Date(item.added * 1000).toISOString()) : null);
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const aisleStyle = (aisle) => `--aisle:${AISLES[aisle]?.color || AISLES.other.color};--aisle-rgb:${rgb(AISLES[aisle]?.color || AISLES.other.color).join(" ")}`;

function Progress({ done, total }) {
  const share = total ? done / total : 0;
  const length = 2 * Math.PI * 22;
  return html`<svg class="shop-ring" viewBox="0 0 52 52" aria-hidden="true">
    <circle cx="26" cy="26" r="22" class="track" />
    <circle cx="26" cy="26" r="22" class="fill" style=${`stroke-dasharray:${length};stroke-dashoffset:${length * (1 - share)}`} />
    <text x="26" y="30.5" text-anchor="middle">${total ? `${Math.round(share * 100)}%` : "–"}</text>
  </svg>`;
}

// Dictation: the browser's own speech recognition (Safari, Chrome, Edge), no key spent. Firefox has none.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;

function QuickAdd({ onAdded }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState(null);
  const [listening, setListening] = useState(false);
  const recognition = useRef(null);
  const ai = !!store.assistant?.enabled;
  useEffect(() => () => recognition.current?.abort(), []);

  const tell = (message, ms = 3200) => {
    setSaid(message);
    setTimeout(() => setSaid((current) => (current === message ? null : current)), ms);
  };
  const submit = (event) => {
    event.preventDefault();
    add(text.trim());
  };
  // Say it ("leche, pan y algo de fruta"): the words appear as you speak and go in when you stop.
  const listen = () => {
    if (recognition.current) {
      recognition.current.stop();
      return;
    }
    if (!window.isSecureContext) {
      const secure = secureUrl(store.assistant?.https_port);
      tell(secure ? t("voice.https", { url: secure }) : t("shop.voice.unsupported"), 7000);
      return;
    }
    const listener = new Recognition();
    listener.lang = effectiveLang() === "en" ? "en-GB" : "es-ES";
    listener.interimResults = true;
    listener.continuous = false;
    let heard = "";
    listener.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) heard += result[0].transcript;
        else interim += result[0].transcript;
      }
      setText(`${heard}${interim}`.trim());
    };
    listener.onerror = (event) => {
      if (event.error === "not-allowed" || event.error === "service-not-allowed") tell(t("shop.voice.denied"), 5000);
      else if (event.error !== "no-speech" && event.error !== "aborted") tell(t("shop.voice.failed"));
    };
    listener.onend = () => {
      recognition.current = null;
      setListening(false);
      if (heard.trim()) add(heard.trim());
    };
    recognition.current = listener;
    setSaid(null);
    setText("");
    setListening(true);
    listener.start();
  };

  const add = async (words) => {
    if (!words || busy) return;
    setBusy(true);
    const answer = await addText(words);
    setBusy(false);
    if (!answer) return;
    setText("");
    if (answer.queued) {
      tell(t("shop.kept")); // no connection: it is on the list here, and goes to the house later
      return;
    }
    const names = (answer.items || []).map((item) => item.name);
    onAdded(answer.items || []);
    tell(answer.speech || t("shop.added", { names: names.join(", ") }));
  };
  const dictate = Recognition && !text.trim() && !busy;
  return html`<form class=${`shop-add${ai ? " ai" : ""}${busy ? " busy" : ""}${listening ? " listening" : ""}`} onSubmit=${submit}>
    <span class="shop-add-icon"><${Icon} name=${ai ? "sparkles" : "plus"} /></span>
    <input
      type="text"
      enterkeyhint="done"
      autocomplete="off"
      aria-label=${t("shop.add")}
      placeholder=${listening ? t("shop.voice.listening") : t(ai ? "shop.add.placeholder_ai" : "shop.add.placeholder")}
      value=${text}
      disabled=${busy}
      readonly=${listening}
      onInput=${(event) => setText(event.target.value)}
    />
    ${dictate || listening
      ? html`<button
          type="button"
          class="shop-add-go mic"
          aria-pressed=${listening}
          aria-label=${t(listening ? "shop.voice.stop" : "shop.voice")}
          title=${t(listening ? "shop.voice.stop" : "shop.voice")}
          onClick=${listen}
        >
          <${Icon} name="mic" />
        </button>`
      : html`<button type="submit" class="shop-add-go" disabled=${busy || !text.trim()} aria-label=${t("shop.add")} title=${t("shop.add")}>
          ${busy ? html`<span class="dots"><i></i><i></i><i></i></span>` : html`<${Icon} name="plus" />`}
        </button>`}
    ${(said || busy) && html`<p class="shop-said" role="status">${busy ? t("shop.thinking") : said}</p>`}
  </form>`;
}

function Suggestions({ items }) {
  if (items.length === 0) return null;
  return html`<section class="shop-suggest-wrap">
    <${SectionHead} title=${t("shop.suggest.title")}>
      <span class="shop-suggest-hint"><${Icon} name="repeat" /></span>
    <//>
    <div class="shop-suggest">
      ${items.map(
        (entry) => html`<div class="shop-chip" key=${entry.key} style=${aisleStyle(entry.category)}>
          <button
            type="button"
            class="shop-chip-main"
            aria-label=${t("shop.suggest.add", { name: entry.name })}
            onClick=${() => addItem({ name: entry.name, category: entry.category, emoji: entry.emoji }, "suggestion")}
          >
            <span class="shop-chip-emoji">${entry.emoji}</span>
            <span class="shop-chip-text">
              <b>${entry.name}</b>
              <small>${t("shop.suggest.every", { n: entry.every })} · ${t("shop.suggest.since", { n: entry.since })}</small>
            </span>
            <span class="shop-chip-plus"><${Icon} name="plus" /></span>
          </button>
          <button type="button" class="shop-chip-snooze" aria-label=${t("shop.suggest.snooze")} title=${t("shop.suggest.snooze")} onClick=${() => snooze(entry.key)}>
            <${Icon} name="x" />
          </button>
        </div>`,
      )}
    </div>
  </section>`;
}

function ItemRow({ item, ticking, fresh, onTick, onOpen }) {
  const done = item.done || ticking;
  const source = SOURCE_ICON[item.source];
  return html`<div class=${`shop-row${done ? " done" : ""}${fresh ? " fresh" : ""}`}>
    <button
      type="button"
      class="shop-check"
      role="checkbox"
      aria-checked=${String(!!done)}
      aria-label=${t(done ? "shop.uncheck" : "shop.check", { name: item.name })}
      onClick=${() => onTick(item, !item.done)}
    >
      <${Icon} name="check" />
    </button>
    <button type="button" class="shop-row-main" aria-label=${t("shop.edit", { name: item.name })} onClick=${() => onOpen(item.id)}>
      <span class="shop-emoji" aria-hidden="true">${item.emoji || "🛒"}</span>
      <span class="shop-name">
        <b>${item.name}</b>
        ${item.local
          ? html`<small class="shop-unsent"><${Icon} name="clock" />${t("shop.unsent")}</small>`
          : source && html`<small><${Icon} name=${source} />${t(`shop.source.${item.source}`)}</small>`}
      </span>
      ${item.quantity && html`<span class="shop-qty">${item.quantity}</span>`}
    </button>
  </div>`;
}

function Aisle({ aisle, items, ticking, fresh, onTick, onOpen }) {
  return html`<article class="aisle" style=${aisleStyle(aisle)}>
    <header class="aisle-head">
      <span class="aisle-badge" aria-hidden="true">${AISLES[aisle].emoji}</span>
      <h3>${t(`aisle.${aisle}`)}</h3>
      <span class="aisle-count">${items.filter((item) => !item.done && !ticking.has(item.id)).length || ""}</span>
    </header>
    <div class="aisle-rows">
      ${items.map(
        (item) => html`<${ItemRow} key=${item.id} item=${item} ticking=${ticking.has(item.id)} fresh=${fresh.has(item.id)} onTick=${onTick} onOpen=${onOpen} />`,
      )}
    </div>
  </article>`;
}

function Cart({ items, onTick, onOpen }) {
  const [open, setOpen] = useState(false);
  if (items.length === 0) return null;
  return html`<section class="shop-cart card">
    <div class="shop-cart-head">
      <button type="button" class="shop-cart-toggle" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
        <${Icon} name="cart" /><span>${t("shop.cart")}</span><span class="count">${items.length}</span>
        <${Icon} name=${open ? "up" : "down"} />
      </button>
      <span class="grow"></span>
      <button type="button" class="btn small" onClick=${clearCart}><${Icon} name="trash" /><span>${t("shop.cart.clear")}</span></button>
    </div>
    ${open &&
    html`<div class="aisle-rows">
      ${items.map((item) => html`<div key=${item.id} style=${aisleStyle(item.category)}><${ItemRow} item=${item} ticking=${false} fresh=${false} onTick=${onTick} onOpen=${onOpen} /></div>`)}
    </div>`}
  </section>`;
}

function SiriCard() {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const endpoint = siriEndpoint();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(endpoint);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* the clipboard needs HTTPS on most browsers: the address is there to select */
    }
  };
  return html`<section class="shop-siri card">
    <button type="button" class="shop-siri-head" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
      <span class="shop-siri-orb" aria-hidden="true"></span>
      <span class="grow"><b>${t("shop.siri.title")}</b><small>${t("shop.siri.sub")}</small></span>
      <${Icon} name=${open ? "up" : "down"} />
    </button>
    ${open &&
    html`<ol class="shop-siri-steps">
        <li>${t("shop.siri.step1")}</li>
        <li>${t("shop.siri.step2")}</li>
        <li>
          ${t("shop.siri.step3")}
          <span class="shop-siri-url"><code>${endpoint}</code><button type="button" class="btn small" onClick=${copy}><${Icon} name=${copied ? "check" : "external"} /><span>${t(copied ? "shop.siri.copied" : "shop.siri.copy")}</span></button></span>
        </li>
        <li>${t("shop.siri.step4")}</li>
      </ol>
      <p class="muted shop-siri-also">${t("shop.siri.also")}</p>`}
  </section>`;
}

/** Everything about one product: its name, quantity, aisle, and how often it runs out. */
function ItemSheet({ item, onClose }) {
  const [name, setName] = useState(item.name);
  const [quantity, setQuantity] = useState(item.quantity || "");
  const [rhythm, setRhythm] = useState(null);
  useEffect(() => {
    stapleInfo(item.key).then(setRhythm, () => setRhythm(null));
  }, [item.key]);
  const commit = (changes) => {
    const real = Object.fromEntries(Object.entries(changes).filter(([key, value]) => (item[key] || "") !== value));
    if (Object.keys(real).length) update(item.id, real);
  };
  const choose = async (every) => setRhythm(await setStaple(item.key, every).catch(() => rhythm));
  const aisle = aisleOf(item);
  const chosen = rhythm && !rhythm.learned ? rhythm.every : null;
  const source = item.source && t(`shop.source.${item.source}`);
  return html`<${Sheet}
    label=${item.name}
    title=${html`<span class="shop-sheet-title"><span class="shop-emoji big">${item.emoji}</span>${item.name}</span>`}
    subtitle=${source ? t("shop.item.added_by", { when: whenAdded(item), source }) : t("shop.item.added", { when: whenAdded(item) })}
    className="lit shop-sheet"
    glow=${rgb(aisle.color)}
    onClose=${onClose}
  >
    <div class="shop-fields">
      <label>
        <span>${t("shop.item.name")}</span>
        <input type="text" value=${name} onInput=${(event) => setName(event.target.value)} onBlur=${() => name.trim() && commit({ name: name.trim() })} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />
      </label>
      <label class="qty">
        <span>${t("shop.item.quantity")}</span>
        <input type="text" placeholder=${t("shop.item.quantity_ph")} value=${quantity} onInput=${(event) => setQuantity(event.target.value)} onBlur=${() => commit({ quantity: quantity.trim() })} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />
      </label>
    </div>
    <div class="group-title"><span>${t("shop.item.aisle")}</span></div>
    <div class="shop-aisle-pick">
      ${AISLE_ORDER.map(
        (key) => html`<button type="button" style=${aisleStyle(key)} aria-pressed=${String(item.category === key)} onClick=${() => update(item.id, { category: key })}>
          <span>${AISLES[key].emoji}</span>${t(`aisle.${key}`)}
        </button>`,
      )}
    </div>
    <div class="group-title"><span>${t("shop.item.rhythm")}</span></div>
    <div class="shop-rhythm">
      <p class="muted">
        ${rhythm == null
          ? "…"
          : chosen
            ? t("shop.item.rhythm.chosen", { n: chosen })
            : rhythm.every
              ? t("shop.item.rhythm.learned", { n: rhythm.every, p: rhythm.purchases })
              : t("shop.item.rhythm.unknown")}
      </p>
      <nav class="seg">
        <button type="button" aria-pressed=${String(!chosen)} onClick=${() => choose(null)}>${t("shop.item.rhythm.auto")}</button>
        ${RHYTHMS.map((days) => html`<button type="button" aria-pressed=${String(chosen === days)} onClick=${() => choose(days)}>${t("shop.item.rhythm.days", { n: days })}</button>`)}
      </nav>
    </div>
    <button
      type="button"
      class="btn shop-delete"
      onClick=${() => {
        remove(item.id);
        onClose();
      }}
    >
      <${Icon} name="trash" /><span>${t("shop.item.delete")}</span>
    </button>
  <//>`;
}

/** Without a connection, or with changes still to send: said once, quietly, under the list's header. */
function Unsent() {
  const waiting = unsent();
  const offline = store.link !== "open";
  if (!waiting && !offline) return null;
  const text = waiting ? t(waiting === 1 ? "shop.unsent_one" : "shop.unsent_n", { n: waiting }) : t("shop.offline");
  return html`<p class=${`shop-sync${offline ? " offline" : ""}`} role="status"><${Icon} name=${offline ? "wifi" : "clock"} /><span>${text}</span></p>`;
}

export function ShoppingView() {
  const [ticking, setTicking] = useState(() => new Set());
  const [fresh, setFresh] = useState(() => new Set());
  const [openId, setOpenId] = useState(null);
  const timers = useRef([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  const later = (fn, ms) => timers.current.push(setTimeout(fn, ms));
  const onTick = (item, done) => {
    setDone(item.id, done);
    if (!done) return;
    setTicking((current) => new Set(current).add(item.id));
    later(() => setTicking((current) => {
      const next = new Set(current);
      next.delete(item.id);
      return next;
    }), TICK_MS);
  };
  const onAdded = (items) => {
    const ids = items.map((item) => item.id);
    setFresh(new Set(ids));
    later(() => setFresh(new Set()), FRESH_MS);
  };

  const list = store.shopping;
  const todo = pending();
  const cart = inCart();
  const shown = list.items.filter((item) => !item.done || ticking.has(item.id));
  const open = openId && list.items.find((item) => item.id === openId);

  return html`
    <section class="shop-hero card">
      <div class="shop-hero-top">
        <div class="grow">
          <h1>${t("shop.title")}</h1>
          <p>${countText(todo.length)}${cart.length > 0 && html` · <span>${t("shop.in_cart", { n: cart.length })}</span>`}</p>
          <${Unsent} />
        </div>
        <${Progress} done=${cart.length} total=${todo.length + cart.length} />
      </div>
      <${QuickAdd} onAdded=${onAdded} />
    </section>
    <${Suggestions} items=${list.suggestions || []} />
    ${shown.length === 0
      ? html`<div class="shop-empty card">
          <span class="shop-empty-art" aria-hidden="true">🧺</span>
          <b>${t("shop.empty.title")}</b>
          <p class="muted">${t("shop.empty.sub")}</p>
        </div>`
      : html`<div class="aisles">
          ${byAisle(shown).map(([aisle, items]) => html`<${Aisle} key=${aisle} aisle=${aisle} items=${items} ticking=${ticking} fresh=${fresh} onTick=${onTick} onOpen=${setOpenId} />`)}
        </div>`}
    <${Cart} items=${cart.filter((item) => !ticking.has(item.id))} onTick=${onTick} onOpen=${setOpenId} />
    <${SiriCard} />
    ${open && html`<${ItemSheet} key=${open.id} item=${open} onClose=${() => setOpenId(null)} />`}
  `;
}

/** On the home view: how much there is to buy, at a glance, and what is running out. */
export function ShoppingGlance() {
  const todo = pending();
  const due = store.shopping.suggestions || [];
  if (todo.length === 0 && due.length === 0) return null;
  const emojis = todo.slice(0, 7).map((item) => item.emoji);
  // Holding it: what is running out goes onto the list from here, one tap each.
  const [hold, floating] = useStripMenu([
    ...due.slice(0, 4).map((entry) => ({
      id: `add:${entry.name}`,
      label: t("life.menu.shop_add", { name: entry.name }),
      icon: "plus",
      place: entry.emoji,
      run: () => addItem({ name: entry.name, category: entry.category, emoji: entry.emoji }, "suggestion"),
    })),
    { id: "open", label: t("life.menu.shop_open"), icon: "cart", place: countText(todo.length), run: () => (location.hash = "#/compra") },
  ]);
  return html`<a class="shop-glance card" href="#/compra" aria-haspopup="menu" ...${hold}>
    <span class="shop-glance-icon"><${Icon} name="cart" /></span>
    <span class="shop-glance-text">
      <b>${t("shop.title")} · ${countText(todo.length)}</b>
      <small>
        ${due.length > 0
          ? t("shop.glance.running_out", { names: due.slice(0, 3).map((entry) => `${entry.emoji} ${entry.name}`).join(", ") })
          : todo.slice(0, 4).map((item) => item.name).join(", ")}
      </small>
    </span>
    <span class="shop-glance-emojis" aria-hidden="true">
      ${emojis.map((emoji, i) => html`<span key=${i} style=${`--i:${i}`}>${emoji}</span>`)}
      ${todo.length > emojis.length && html`<span class="more">+${todo.length - emojis.length}</span>`}
    </span>
    <${Icon} name="chevron" />
  </a>${floating}`;
}

const CARD_TITLE = { bought: "shop.card.bought", remove: "shop.card.removed", not_bought: "shop.card.back" };
const CARD_ROWS = 8;

/** What the assistant did with the list, drawn in the chat. */
export function ShoppingChatCard({ name, result }) {
  if (!result) return null;
  const emojiOf = (label) => store.shopping.items.find((item) => item.name === label)?.emoji || "🛒";
  let title;
  let rows;
  if (name === "shopping_add") {
    title = t("shop.card.added");
    rows = (result.added || []).map((item) => ({ emoji: item.emoji, name: item.name, quantity: item.quantity, category: item.category }));
  } else if (name === "shopping_update") {
    title = t(CARD_TITLE[result.action] || "shop.card.list");
    rows = (result.changed || []).map((label) => ({ emoji: emojiOf(label), name: label, done: result.action === "bought" }));
  } else {
    title = t("shop.card.list");
    rows = (result.items || [])
      .filter((item) => !item.done)
      .map((item) => ({ emoji: item.emoji, name: item.name, quantity: item.quantity, category: item.category }));
  }
  if (rows.length === 0) return null;
  return html`<article class="shop-card">
    <header><${Icon} name="cart" /><span>${title}</span></header>
    <ul>
      ${rows.slice(0, CARD_ROWS).map(
        (row) => html`<li class=${row.done ? "done" : ""} style=${row.category ? aisleStyle(row.category) : ""}>
          <span class="shop-emoji">${row.emoji}</span><span class="grow">${row.name}</span>${row.quantity && html`<span class="shop-qty">${row.quantity}</span>`}
        </li>`,
      )}
    </ul>
    <footer>
      ${rows.length > CARD_ROWS && html`<span class="muted">${t("shop.card.more", { n: rows.length - CARD_ROWS })}</span>`}
      <a href="#/compra">${t("shop.card.open")}<${Icon} name="chevron" /></a>
    </footer>
  </article>`;
}
