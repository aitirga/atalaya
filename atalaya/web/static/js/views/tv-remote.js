// The TV block's «Mando» tab: the Apple TV's remote (a round pad whose arrows repeat while
// held, back, home, play/pause and the open apps), a field that types on the Apple TV, and
// the computer's own keys while the tab is open.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { toast } from "../store.js";

const REPEAT_AFTER_MS = 420;
const REPEAT_EVERY_MS = 170;
const TYPE_AFTER_MS = 260;
// The computer's keys that drive the Apple TV while the remote is on screen.
const KEYBOARD = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "select", Backspace: "menu", " ": "play_pause" };

export function pressKey(appliance, key) {
  navigator.vibrate?.(8);
  return post(`api/tv/${encodeURIComponent(appliance.id)}/key`, { key }).catch((error) => toast(error.message));
}

/** One key. An arrow goes on the way down and repeats while held, to run through a long row. */
function Key({ appliance, name, icon, label, extra = "", repeat = false }) {
  const timers = useRef({});
  const stop = () => {
    clearTimeout(timers.current.wait);
    clearInterval(timers.current.every);
    timers.current = {};
  };
  useEffect(() => stop, []);
  const start = (event) => {
    if (event.button) return;
    stop();
    pressKey(appliance, name);
    timers.current.wait = setTimeout(() => {
      timers.current.every = setInterval(() => pressKey(appliance, name), REPEAT_EVERY_MS);
    }, REPEAT_AFTER_MS);
  };
  const held = repeat ? { onPointerDown: start, onPointerUp: stop, onPointerLeave: stop, onPointerCancel: stop } : {};
  return html`<button
    type="button"
    class=${`pad-key ${name} ${extra}${repeat ? " held" : ""}`}
    aria-label=${label}
    title=${label}
    ...${held}
    onContextMenu=${(event) => event.preventDefault()}
    onClick=${(event) => (!repeat || event.detail === 0) && pressKey(appliance, name)}
  >
    ${icon ? html`<${Icon} name=${icon} />` : html`<span>${label}</span>`}
  </button>`;
}

/** What is typed here is written in the text field the Apple TV has on screen (a search box, a password). */
function TypeField({ appliance }) {
  const [text, setText] = useState("");
  const [failed, setFailed] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const send = (value) =>
    post(`api/tv/${encodeURIComponent(appliance.id)}/text`, { text: value })
      .then(() => setFailed(false))
      .catch(() => setFailed(true));
  const change = (value, now = false) => {
    setText(value);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => send(value), now ? 0 : TYPE_AFTER_MS);
  };
  return html`<div class="tv-type">
    <label class="tv-field">
      <${Icon} name="keyboard" />
      <input
        type="text"
        value=${text}
        placeholder=${t("tv.type.placeholder")}
        aria-label=${t("tv.type.placeholder")}
        autocomplete="off"
        autocapitalize="off"
        spellcheck=${false}
        enterkeyhint="search"
        onInput=${(event) => change(event.target.value)}
        onKeyDown=${(event) => {
          if (event.key !== "Enter") return;
          event.preventDefault();
          pressKey(appliance, "select");
        }}
      />
      ${text && html`<button type="button" class="tv-field-clear" aria-label=${t("tv.type.clear")} title=${t("tv.type.clear")} onClick=${() => change("", true)}><${Icon} name="x" /></button>`}
    </label>
    ${failed && html`<small class="hint">${t("tv.type.none")}</small>`}
  </div>`;
}

/** The Apple TV's remote. */
export function Remote({ appliance }) {
  useEffect(() => {
    const onKey = (event) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const key = KEYBOARD[event.key];
      const target = event.target;
      if (!key || target?.closest?.("input, textarea, select, [contenteditable]")) return;
      if ((event.key === "Enter" || event.key === " ") && target?.closest?.("button, a")) return;
      event.preventDefault();
      pressKey(appliance, key);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [appliance.id]);
  const key = (name, icon, label, extra = "", repeat = false) => html`<${Key} appliance=${appliance} name=${name} icon=${icon} label=${label} extra=${extra} repeat=${repeat} />`;
  return html`<div class="tv-remote">
      <div class="pad-side">${key("menu", "back", t("tv.key.back"), "round")} ${key("skip_backward", "rewind", t("tv.key.back10"), "round")}</div>
      <div class="pad" role="group" aria-label=${t("tv.remote")}>
        ${key("up", "up", t("tv.key.up"), "", true)} ${key("left", "left", t("tv.key.left"), "", true)} ${key("select", null, t("tv.key.ok"), "ok")}
        ${key("right", "chevron", t("tv.key.right"), "", true)} ${key("down", "down", t("tv.key.down"), "", true)}
      </div>
      <div class="pad-side">${key("home", "home", t("tv.key.home"), "round")} ${key("skip_forward", "forward", t("tv.key.fwd10"), "round")}</div>
    </div>
    <div class="chips tv-remote-more">
      <button type="button" class="chip" onClick=${() => pressKey(appliance, "play_pause")}><${Icon} name="playpause" />${t("tv.play_pause")}</button>
      <button type="button" class="chip" onClick=${() => pressKey(appliance, "home_hold")}><${Icon} name="layers" />${t("tv.key.switcher")}</button>
    </div>
    <${TypeField} appliance=${appliance} />
    <small class="hint tv-keys-hint">${t("tv.remote.keys")}</small>`;
}
