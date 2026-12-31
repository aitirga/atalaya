// Settings › Assistant and AI: the owner's Claude and ChatGPT plans, and what each task uses (agents/ on the server).

import { html, useCallback, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { effectiveLang, toast } from "../store.js";
import { Howto } from "./howto.js";

const NAMES = { claude: "Claude", codex: "ChatGPT" };
const RESERVES = [0, 5, 10, 25, 50];
const POLL_MS = 2000;
const FIRST_MS = 500; // until the client gives its page

const capital = (text) => (text ? text[0].toUpperCase() + text.slice(1) : "");
const when = (at) => new Intl.DateTimeFormat(effectiveLang(), { weekday: "short", hour: "2-digit", minute: "2-digit" }).format(at * 1000);

/** How a choice reads: «Opus 5.6», «GPT-6.3-Astra» or the key. One no longer offered still says its name. */
export function choiceName(choice, clients) {
  if (choice === "api") return t("ag.api");
  const [client, model] = String(choice).split(":");
  return clients.find((one) => one.id === client)?.models.find((one) => one.id === model)?.name || model?.replace(/^gpt-(.+?)-(\w)/, (_, version, first) => `GPT-${version}-${first.toUpperCase()}`) || choice;
}

function Choice({ label, hint, value, clients, house, onChange, disabled }) {
  const known = value === "api" || !value || clients.some((one) => one.models.some((model) => `${one.id}:${model.id}` === value));
  return html`<label class="ag-choice">
    <span>${label}${hint && html`<small class="muted">${hint}</small>`}</span>
    <select class="select" value=${value || ""} disabled=${disabled} onChange=${(event) => onChange(event.target.value || null)}>
      ${house && html`<option value="">${t("ag.house")}</option>`}
      ${!known && html`<option value=${value}>${choiceName(value, clients)}</option>`}
      ${clients.filter((one) => one.models.length).map((one) => html`<optgroup key=${one.id} label=${NAMES[one.id]}>
        ${one.models.map((model) => html`<option key=${model.id} value=${`${one.id}:${model.id}`}>${model.name}</option>`)}
      </optgroup>`)}
      <option value="api">${t("ag.api")}</option>
    </select>
  </label>`;
}

function SignIn({ client, send }) {
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);
  const login = client.login || {};
  const name = NAMES[client.id];
  if (!login.url) return html`<p class="muted" role="status">${t("ag.wait")}</p>`;
  const open = html`<a class="btn small" href=${login.url} target="_blank" rel="noopener noreferrer"><${Icon} name="external" />${t("ag.open", { name })}</a>`;
  if (login.needs === "approval") {
    const copy = () => navigator.clipboard?.writeText(login.code).then(() => setCopied(true), () => { /* it can be read */ });
    return html`<div class="ag-login">
      <p class="muted">${t("ag.approve")}</p>
      <div class="ag-row"><b class="ag-code">${login.code}</b>
        <button type="button" class="btn small quiet" onClick=${copy}><${Icon} name=${copied ? "check" : "copy"} />${t(copied ? "sys.mcp.copied" : "sys.mcp.copy")}</button></div>
      ${open}
    </div>`;
  }
  const submit = (event) => {
    event.preventDefault();
    send(`${client.id}/code`, { code: code.trim() }).then(() => setCode(""));
  };
  return html`<form class="ag-login" onSubmit=${submit}>
    <p class="muted">${t("ag.paste")}</p>
    ${open}
    <div class="ag-row">
      <input class="search" type="text" autocomplete="off" autocapitalize="off" spellcheck=${false} aria-label=${t("ag.code")} placeholder=${t("ag.code")} value=${code} onInput=${(event) => setCode(event.target.value)} />
      <button type="submit" class="btn small" disabled=${!code.trim()}>${t("ag.send")}</button>
    </div>
  </form>`;
}

function Plan({ client, send, busy }) {
  const [sure, setSure] = useState(false);
  const { state } = client;
  const line = state === "ready" ? [t("ag.ready"), capital(client.plan)].filter(Boolean).join(" · ") : t(`ag.${state}`);
  const leave = () => {
    if (!sure) {
      setSure(true);
      setTimeout(() => setSure(false), 3000);
      return;
    }
    setSure(false);
    send(client.id, undefined, "DELETE");
  };
  return html`<div class="ag-plan">
    <div class="ag-row">
      <span class=${`dot ${state === "ready" ? "ok" : ""}`}></span>
      <span class="grow"><b>${NAMES[client.id]}</b><small class="muted" role="status">${line}</small></span>
      ${state === "signing_in"
        ? html`<button type="button" class="btn small quiet" onClick=${() => send(`${client.id}/cancel`)}>${t("ag.cancel")}</button>`
        : state === "ready"
          ? html`<button type="button" class=${`btn small quiet${sure ? " danger" : ""}`} disabled=${busy} onClick=${leave}>${t(sure ? "ag.leave.sure" : "ag.leave")}</button>`
          : state === "signed_out" && html`<button type="button" class="btn small" disabled=${busy} onClick=${() => send(`${client.id}/login`)}>${t("ag.connect")}</button>`}
    </div>
    ${client.failed && html`<p class="ag-warn" role="alert">${t("ag.failed")}</p>`}
    ${state === "signing_in" && html`<${SignIn} client=${client} send=${send} />`}
    ${state === "ready" && client.windows.map((row) => html`<div class="ag-window" key=${row.kind}>
      <small>${t(`ag.${row.kind}`)}</small>
      <span class="ag-bar" role="img" aria-label=${t("ag.used", { n: row.used })}><i class=${row.used >= 90 ? "high" : ""} style=${`width:${Math.min(100, row.used)}%`}></i></span>
      <small>${row.used} %${row.resets ? ` · ${when(row.resets)}` : ""}</small>
    </div>`)}
    ${state === "ready" && (client.spent || client.resting) && html`<small class="muted">${client.spent ? t("ag.spent") : t("ag.resting", { time: when(client.resting) })}</small>`}
  </div>`;
}

/** Aijune's chess tutor: its key lets the owner's plan write the reviews a player asks for there (chess_tutor.py). */
function ChessTutor() {
  const [data, setData] = useState(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    const load = () => getJson("api/chess-tutor").then((found) => alive.current && setData(found), () => { /* the last one stays */ });
    load();
    window.addEventListener("focus", load);
    return () => {
      alive.current = false;
      window.removeEventListener("focus", load);
    };
  }, []);
  if (!data?.here) return null;
  const send = async (method, body) => {
    setBusy(true);
    setWrong("");
    try {
      const found = await post("api/chess-tutor", body || {}, method);
      if (alive.current) {
        setData(found);
        setKey("");
      }
    } catch (error) {
      if (alive.current) setWrong(t({ "invalid key": "ag.chess.invalid", "no plan": "ag.chess.noplan" }[error.message] || "ag.chess.down"));
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const submit = (event) => {
    event.preventDefault();
    send("PUT", { key: key.trim() });
  };
  const on = data.connected && !data.refused;
  return html`<div class="ag-plan ag-chess">
    <div class="ag-row">
      <span class=${`dot ${on ? "ok" : ""}`}></span>
      <span class="grow"><b>${t("ag.chess")}</b><small class="muted" role="status">${on ? (data.last ? t("ag.chess.last", { time: when(data.last) }) : t("ag.ready")) : t(data.refused ? "ag.chess.refused" : "ag.signed_out")}</small></span>
      ${data.connected && html`<button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send("DELETE")}>${t("ag.leave")}</button>`}
    </div>
    ${!on && html`<form class="ag-login" onSubmit=${submit}>
      <p class="muted">${t("ag.chess.about")}</p>
      <div class="ag-row">
        <input class="search" type="password" autocomplete="off" autocapitalize="off" spellcheck=${false} aria-label=${t("ag.chess.key")} placeholder=${t("ag.chess.key")} value=${key} onInput=${(event) => setKey(event.target.value)} />
        <button type="submit" class="btn small" disabled=${busy || !key.trim()}>${t("ag.connect")}</button>
      </div>
    </form>`}
    ${wrong && html`<p class="ag-warn" role="alert">${wrong}</p>`}
  </div>`;
}

export function AgentSettings() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  const load = useCallback(() => getJson("api/agents").then((found) => alive.current && setData(found), () => { /* the last one stays */ }), []);
  const send = useCallback(async (path, body, method = "POST") => {
    setBusy(true);
    try {
      const found = await post(["api/agents", path].filter(Boolean).join("/"), body || {}, method);
      if (alive.current) setData(found);
    } catch (error) {
      toast(error.message === "unknown_person" ? t("ag.unknown_person") : error.message);
    } finally {
      if (alive.current) setBusy(false);
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    load();
    window.addEventListener("focus", load);
    return () => {
      alive.current = false;
      window.removeEventListener("focus", load);
    };
  }, []);
  const signing = data?.clients.some((client) => client.state === "signing_in");
  const waiting = data?.clients.some((client) => client.state === "signing_in" && !client.login?.url);
  useEffect(() => {
    if (!signing) return undefined;
    const timer = setInterval(load, waiting ? FIRST_MS : POLL_MS);
    return () => clearInterval(timer);
  }, [signing, waiting]);
  if (!data) return null;
  const choose = (choice) => send("", choice, "PUT");
  const { clients } = data;
  const any = clients.some((client) => client.state === "ready");
  return html`<div class="ag">
    <div class="ag-row"><h3 class="grow">${t("ag.title")}</h3>
      <button type="button" class="btn small quiet" disabled=${busy} onClick=${() => send("check")}><${Icon} name="refresh" />${t("ag.check")}</button></div>
    <p class="muted">${t("ag.about")}</p>
    <${Howto} topic="accounts" open=${!any} />
    ${clients.map((client) => html`<${Plan} key=${client.id} client=${client} send=${send} busy=${busy} />`)}
    ${any && html`<h3>${t("ag.uses")}</h3>
      <${Choice} label=${t("ag.default")} value=${data.default} clients=${clients} disabled=${busy} onChange=${(value) => choose({ default: value })} />
      <${Choice} label=${t("ag.second")} value=${data.second} clients=${clients} disabled=${busy} onChange=${(value) => choose({ second: value })} />
      <label class="ag-choice"><span>${t("ag.reserve")}<small class="muted">${t("ag.reserve.help")}</small></span>
        <select class="select" value=${data.reserve} disabled=${busy} onChange=${(event) => choose({ reserve: Number(event.target.value) })}>
          ${[...new Set([...RESERVES, data.reserve])].sort((a, b) => a - b).map((n) => html`<option key=${n} value=${n}>${n} %</option>`)}
        </select></label>
      <details class="ag-tasks"><summary>${t("ag.tasks")}</summary>
        ${Object.entries(data.tasks).map(([task, value]) => html`<${Choice} key=${task} house label=${t(`ag.task.${task}`)}
          hint=${data.last[task] && t("ag.last", { name: choiceName(data.last[task].choice, clients), time: when(data.last[task].at) })}
          value=${value} clients=${clients} disabled=${busy} onChange=${(choice) => choose({ tasks: { [task]: choice } })} />`)}
      </details>
      <small class="muted">${t("ag.note")}</small>
      <${ChessTutor} />`}
  </div>`;
}
