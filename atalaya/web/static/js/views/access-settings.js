// Settings: the door to the internet. Let a device in (with the code it shows, or with a link
// made for it), see the devices that hold a key and who is connected now, and manage each one:
// its name, whose it is, a pause, and taking the key back (atalaya_server/access.py).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import "../strings-access.js";
import { effectiveLang, toast } from "../store.js";
import { SectionHead, Toggle } from "../ui.js";

const DIGITS = 6;
const REFRESH_MS = 20_000; // who is connected changes on its own
const GLOW = [59, 130, 246];
const api = (path) => new URL(path, document.baseURI);

async function send(path, body) {
  const response = await fetch(api(path), {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok || answer.ok === false) throw Object.assign(new Error(answer.error || response.statusText), { status: response.status });
  return answer;
}

const day = (seconds) => new Date(seconds * 1000).toLocaleDateString(effectiveLang(), { day: "numeric", month: "long" });
const since = (seconds) => ago(new Date(seconds * 1000).toISOString());
const iconOf = (name) => (/iPhone|Android|móvil|movil|phone/i.test(name) ? "phone" : "laptop");
const stateOf = (device) => (device.paused ? t("access.paused") : device.online ? t("access.online") : t("access.seen", { when: since(device.seen) }));

/** Whose a device is: one of the people the viewer may give, or nobody's. */
function Whose({ people, nameOf, value, onChange }) {
  // Somebody else's device stays theirs: it is shown, and can only be made nobody's.
  const shown = value && !people.includes(value) ? [...people, value] : people;
  return html`<div class="access-whose" role="group" aria-label=${t("access.whose")}>
    <button type="button" class="chip-toggle" aria-pressed=${String(!value)} onClick=${() => onChange(null)}>${t("access.nobody")}</button>
    ${shown.map(
      (id) =>
        html`<button type="button" class="chip-toggle" key=${id} aria-pressed=${String(value === id)} disabled=${!people.includes(id)} onClick=${() => onChange(id)}>
          ${nameOf(id)}
        </button>`,
    )}
  </div>`;
}

function DeviceSheet({ device, people, nameOf, change, revoke, onClose }) {
  const [name, setName] = useState(device.name);
  const [sure, setSure] = useState(false);
  const rename = () => {
    const clean = name.trim().replace(/\s+/g, " ");
    if (clean && clean !== device.name) change(device, { name: clean });
    else setName(device.name);
  };
  return html`<${Sheet}
    label=${device.name}
    title=${html`<span class="access-sheet-title"><span class="row-icon"><${Icon} name=${iconOf(device.name)} /></span>${device.name}</span>`}
    subtitle=${[device.current && t("access.this_device"), stateOf(device)].filter(Boolean).join(" · ")}
    className="lit access-sheet"
    glow=${GLOW}
    onClose=${onClose}
  >
    <label class="access-field">
      <span>${t("access.name")}</span>
      <input type="text" maxlength="40" value=${name} onInput=${(event) => setName(event.target.value)} onBlur=${rename} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />
    </label>
    <div class="group-title"><span>${t("access.whose")}</span></div>
    <${Whose} people=${people} nameOf=${nameOf} value=${device.person} onChange=${(person) => person !== device.person && change(device, { person })} />
    <p class="muted access-hint">${t("access.whose_hint")}</p>
    <div class="access-switch">
      <span>
        <b>${t("access.may_enter")}</b>
        <small>${device.current ? t("access.pause_self") : t("access.pause_hint")}</small>
      </span>
      <${Toggle} on=${!device.paused} label=${t("access.may_enter")} disabled=${device.current && !device.paused} onChange=${(on) => change(device, { paused: !on })} />
    </div>
    <dl class="access-facts">
      <div><dt>${t("access.since")}</dt><dd>${day(device.created)}</dd></div>
      ${device.address && html`<div><dt>${t("access.from")}</dt><dd>${device.address}</dd></div>`}
    </dl>
    <button
      type="button"
      class="btn access-remove"
      onClick=${() => {
        if (!sure) return setSure(true);
        revoke(device);
        return onClose();
      }}
    >
      <${Icon} name="trash" />${sure ? t("access.revoke_sure") : t("access.revoke_short")}
    </button>
  <//>`;
}

function InviteSheet({ people, nameOf, onClose }) {
  const [person, setPerson] = useState(null);
  const [invite, setInvite] = useState(null);
  const [busy, setBusy] = useState(false);
  const field = useRef(null);
  const make = async () => {
    setBusy(true);
    try {
      setInvite(await send("api/access/invite", { person }));
    } catch (error) {
      toast(error.message);
    }
    setBusy(false);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(invite.url);
    } catch {
      // Without https the clipboard is out of reach: select the link so it can be copied by hand.
      field.current?.select();
      if (!document.execCommand?.("copy")) return toast(t("access.invite_select"));
    }
    return toast(t("access.invite_copied"));
  };
  const share = () => navigator.share({ title: "Atalaya", url: invite.url }).catch(() => {});
  return html`<${Sheet} label=${t("access.invite")} title=${t("access.invite")} subtitle=${t("access.invite_sub")} className="lit access-sheet" glow=${GLOW} onClose=${onClose}>
    ${invite
      ? html`<input class="access-link" ref=${field} type="text" readonly value=${invite.url} aria-label=${t("access.invite_link")} onFocus=${(event) => event.target.select()} />
          <div class="access-actions">
            ${navigator.share && html`<button type="button" class="btn" onClick=${share}><${Icon} name="share" />${t("access.invite_share")}</button>`}
            <button type="button" class="btn" onClick=${copy}><${Icon} name="copy" />${t("access.invite_copy")}</button>
          </div>
          <p class="muted access-hint">${t("access.invite_once", { minutes: Math.round(invite.seconds / 60) })}</p>`
      : html`${people.length > 0 &&
          html`<div class="group-title"><span>${t("access.whose")}</span></div>
            <${Whose} people=${people} nameOf=${nameOf} value=${person} onChange=${setPerson} />`}
          <p class="muted access-hint">${t("access.invite_about")}</p>
          <button type="button" class="btn access-make" disabled=${busy} onClick=${make}><${Icon} name="plus" />${t("access.invite_make")}</button>`}
  <//>`;
}

export function AccessSettings({ home }) {
  const [info, setInfo] = useState(null);
  const [code, setCode] = useState("");
  const [person, setPerson] = useState(null);
  const [busy, setBusy] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [inviting, setInviting] = useState(false);

  const load = () =>
    send("api/access")
      .then(setInfo)
      .catch(() => {});
  useEffect(() => {
    load();
    const timer = setInterval(() => !document.hidden && load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, []);
  if (!info) return null;

  const nameOf = (id) => home.people.find((entry) => entry.id === id)?.name || id?.replace(/^person\./, "");
  const approve = async (event) => {
    event.preventDefault();
    if (code.length !== DIGITS || busy) return;
    setBusy(true);
    try {
      const { device } = await send("api/access/approve", { code, person });
      toast(t("access.approved", { name: device.name }));
      setCode("");
      setPerson(null);
    } catch (error) {
      toast(error.status === 404 ? t("access.unknown_code") : error.message);
    }
    setBusy(false);
    load();
  };
  const revoke = async (device) => {
    try {
      await send("api/access/revoke", { id: device.id });
      toast(t("access.revoked", { name: device.name }));
    } catch (error) {
      toast(error.message);
    }
    load();
  };
  const change = async (device, changes) => {
    try {
      await send("api/access/device", { id: device.id, ...changes });
      if ("paused" in changes) toast(t(changes.paused ? "access.paused_now" : "access.resumed", { name: device.name }));
    } catch (error) {
      toast(error.message);
    }
    await load();
  };

  const certificate = info.certificate;
  const devices = info.devices || [];
  const open = devices.find((device) => device.id === openId);
  const online = devices.filter((device) => device.online).length;
  return html`<section>
    <${SectionHead} title=${t("access.title")} />
    <div class="card access">
      ${!info.enabled
        ? html`<p class="muted">${t("access.off")}</p>`
        : html`<p class="access-line">
              <span class=${`dot ${certificate?.trusted ? "ok" : "warn"}`}></span>
              <span>
                <b>${t("access.on", { host: info.host })}</b>
                ${certificate &&
                html`<small>${certificate.trusted ? t("access.trusted", { date: day(certificate.until) }) : t("access.pending")}</small>`}
              </span>
            </p>
            ${!info.allowed
              ? html`<p class="muted">${t("access.guest")}</p>`
              : html`<form class="access-form" onSubmit=${approve}>
                    <p class="muted">${t("access.about")}</p>
                    <input
                      class="access-code"
                      type="text"
                      inputmode="numeric"
                      autocomplete="one-time-code"
                      maxlength=${DIGITS + 1}
                      placeholder=${"0".repeat(DIGITS)}
                      aria-label=${t("access.code")}
                      value=${code}
                      onInput=${(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, DIGITS))}
                    />
                    ${code.length === DIGITS &&
                    info.people.length > 0 &&
                    html`<div class="access-whose" role="group" aria-label=${t("access.whose")}>
                      <span class="muted">${t("access.whose")}</span>
                      ${info.people.map(
                        (id) =>
                          html`<button type="button" class="chip-toggle" aria-pressed=${String(person === id)} onClick=${() => setPerson(person === id ? null : id)}>
                            ${nameOf(id)}
                          </button>`,
                      )}
                    </div>`}
                    <button type="submit" class="btn" disabled=${code.length !== DIGITS || busy}><${Icon} name="check" />${t("access.approve")}</button>
                  </form>
                  <div class="access-head">
                    <h3>${t("access.devices")}${online > 0 && html` <small>${t("access.online_count", { n: online })}</small>`}</h3>
                    <button type="button" class="btn small" onClick=${() => setInviting(true)}><${Icon} name="plus" />${t("access.invite_short")}</button>
                  </div>
                  ${devices.length === 0
                    ? html`<p class="muted">${t("access.none")}</p>`
                    : html`<div class="rows card-ish">
                        ${devices.map(
                          (device) =>
                            html`<button type="button" class=${`row access-row${device.paused ? " dim" : ""}`} key=${device.id} onClick=${() => setOpenId(device.id)}>
                              <span class="row-icon">
                                <${Icon} name=${iconOf(device.name)} />
                                ${device.online && html`<span class="access-live" title=${t("access.online")}></span>`}
                              </span>
                              <span class="row-text">
                                <b>${device.name}${device.current ? html` <span class="tag">${t("access.this")}</span>` : ""}</b>
                                <small>${[device.person && nameOf(device.person), device.paused ? t("access.seen", { when: since(device.seen) }) : stateOf(device)].filter(Boolean).join(" · ")}</small>
                              </span>
                              ${device.paused && html`<span class="tag warn"><${Icon} name="pause" />${t("access.paused_tag")}</span>`}
                              <${Icon} name="chevron" />
                            </button>`,
                        )}
                      </div>`}`}`}
    </div>
    ${open && html`<${DeviceSheet} key=${open.id} device=${open} people=${info.people} nameOf=${nameOf} change=${change} revoke=${revoke} onClose=${() => setOpenId(null)} />`}
    ${inviting &&
    html`<${InviteSheet}
      people=${info.people}
      nameOf=${nameOf}
      onClose=${() => {
        setInviting(false);
        load();
      }}
    />`}
  </section>`;
}
