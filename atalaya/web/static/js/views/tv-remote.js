// The TV block's «Mando» tab: the Apple TV's remote (a round pad whose arrows repeat while
// held, back, home, play/pause and the open apps), a field that types on the Apple TV, the
// computer's own keys while the tab is open, «Hoy» (what plays summed up and today's matches, the same
// sheet as the PC's: watch-boards.js) and turning the TV off later (tv.py's Sleep).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store, toast } from "../store.js";
import { TvToday } from "./watch-boards.js";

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
  const [today, setToday] = useState(false);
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
      <button type="button" class="chip" onClick=${() => setToday(true)}><${Icon} name="calendar" />${t("pc.board.today")}</button>
    </div>
    ${today && html`<${TvToday} appliance=${appliance} onClose=${() => setToday(false)} />`}
    <${TypeField} appliance=${appliance} />
    <small class="hint tv-keys-hint">${t("tv.remote.keys")}</small>`;
}

const SLEEP_MINUTES = [30, 60, 90];

/** "27 min", "1 h", "1 h 05". */
function remaining(until, now) {
  const minutes = Math.max(1, Math.ceil((until * 1000 - now) / 60000));
  if (minutes < 60) return t("tv.sleep.min", { n: minutes });
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? t("tv.sleep.hours", { h: hours, m: String(minutes % 60).padStart(2, "0") }) : t("tv.sleep.hour", { h: hours });
}

/**
 * Turn the TV off later: in a while, or when the episode ends. One at a time; what is pending can be dropped.
 * `action` sits at the end of its first line (the sheet puts «Apagar» there, to turn it off now).
 */
export function SleepTimer({ appliance, episode, action = null }) {
  const timer = store.tvSleep?.[appliance.id] || null;
  const [now, setNow] = useState(Date.now());
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!timer?.until) return undefined;
    setNow(Date.now());
    const every = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(every);
  }, [timer?.until]);
  const ask = (body) => {
    if (busy) return;
    setBusy(true);
    navigator.vibrate?.(8);
    post(`api/tv/${encodeURIComponent(appliance.id)}/sleep`, body)
      .then((answer) => {
        store.tvSleep = answer.tv_sleep || {};
      })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  if (timer) {
    return html`<div class="tv-sleep on" role="status">
      <${Icon} name="moon" />
      <span>${timer.until ? t("tv.sleep.in", { time: remaining(timer.until, now) }) : t("tv.sleep.after_episode")}</span>
      <button type="button" class="chip small" disabled=${busy} onClick=${() => ask({ cancel: true })}><${Icon} name="x" />${t("tv.sleep.cancel")}</button>
      ${action}
    </div>`;
  }
  return html`<div class="tv-sleep">
    <div class="tv-sleep-head"><small><${Icon} name="moon" />${t("tv.sleep")}</small>${action}</div>
    <div class="chips">
      ${SLEEP_MINUTES.map((minutes) => html`<button type="button" class="chip" disabled=${busy} onClick=${() => ask({ minutes })}>${remaining(Date.now() / 1000 + minutes * 60, Date.now())}</button>`)}
      ${episode && html`<button type="button" class="chip" disabled=${busy} onClick=${() => ask({ after: "episode" })}>${t("tv.sleep.episode")}</button>`}
    </div>
  </div>`;
}
