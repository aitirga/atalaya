// Settings: the door to the internet. Let a device in (with the code it shows, or with a link
// made for it), see the devices that hold a key grouped by whose they are and who is connected
// now, and manage each one: its name, whose it is, a pause, and taking the key back. The people
// can be called by a name of their own and added (atalaya_server/access.py).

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

function InviteSheet({ people, nameOf, onClose, initial = null }) {
  const [person, setPerson] = useState(initial);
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

function DeviceRow({ device, nameOf, showPerson, onOpen }) {
  const state = device.paused ? t("access.seen", { when: since(device.seen) }) : stateOf(device);
  return html`<button type="button" class=${`row access-row${device.paused ? " dim" : ""}`} onClick=${() => onOpen(device.id)}>
    <span class="row-icon">
      <${Icon} name=${iconOf(device.name)} />
      ${device.online && html`<span class="access-live" title=${t("access.online")}></span>`}
    </span>
    <span class="row-text">
      <b>${device.name}${device.current ? html` <span class="tag">${t("access.this")}</span>` : ""}</b>
      <small>${[showPerson && device.person && nameOf(device.person), state].filter(Boolean).join(" · ")}</small>
    </span>
    ${device.paused && html`<span class="tag warn"><${Icon} name="pause" />${t("access.paused_tag")}</span>`}
    <${Icon} name="chevron" />
  </button>`;
}

const countOf = (n) => (n === 0 ? t("access.count_none") : n === 1 ? t("access.count_one") : t("access.count", { n }));
const initialOf = (name) => (name || "?").trim().charAt(0).toUpperCase();

function PersonSheet({ person, nameOf, mayRename, devices, loose, mayGive, onOpen, onGive, onInvite, onRenamed, onClose }) {
  const name = nameOf(person);
  const [draft, setDraft] = useState(name);
  useEffect(() => setDraft(name), [name]); // a new person's name arrives a moment after the sheet opens
  const rename = async () => {
    const clean = draft.trim().replace(/\s+/g, " ");
    if (clean === name) return;
    try {
      await send("api/access/person", { person, name: clean });
      if (clean) toast(t("access.renamed", { name: clean }));
      onRenamed();
    } catch (error) {
      toast(error.message);
      setDraft(name);
    }
  };
  return html`<${Sheet}
    label=${name}
    title=${html`<span class="access-sheet-title"><span class="access-avatar">${initialOf(name)}</span>${name}</span>`}
    subtitle=${countOf(devices.length)}
    className="lit access-sheet"
    glow=${GLOW}
    onClose=${onClose}
  >
    ${mayRename &&
    html`<label class="access-field">
        <span>${t("access.name")}</span>
        <input type="text" maxlength="40" value=${draft} onInput=${(event) => setDraft(event.target.value)} onBlur=${rename} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />
      </label>
      <p class="muted access-hint">${t("access.person_name_hint")}</p>`}
    <div class="group-title"><span>${t("access.person_devices")}</span></div>
    ${devices.length > 0 && html`<div class="rows card-ish">${devices.map((device) => html`<${DeviceRow} key=${device.id} device=${device} nameOf=${nameOf} onOpen=${onOpen} />`)}</div>`}
    <p class="muted access-hint">${t("access.person_keep")}</p>
    ${mayGive &&
    loose.length > 0 &&
    html`<div class="group-title"><span>${t("access.give")}</span></div>
      <div class="access-whose">
        ${loose.map(
          (device) =>
            html`<button type="button" class="chip-toggle" key=${device.id} aria-pressed="false" onClick=${() => onGive(device)}>
              <${Icon} name=${iconOf(device.name)} />${device.name}
            </button>`,
        )}
      </div>`}
    ${mayGive && html`<button type="button" class="btn access-make" onClick=${onInvite}><${Icon} name="plus" />${t("access.invite_for")}</button>`}
  <//>`;
}

function AddPersonSheet({ onAdded, onClose }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const field = useRef(null);
  useEffect(() => {
    const timer = setTimeout(() => field.current?.focus(), 250); // once the sheet has slid in
    return () => clearTimeout(timer);
  }, []);
  const add = async (event) => {
    event.preventDefault();
    const clean = name.trim().replace(/\s+/g, " ");
    if (!clean || busy) return;
    setBusy(true);
    try {
      const { person } = await send("api/access/people", { name: clean });
      toast(t("access.added", { name: clean }));
      onAdded(person);
    } catch (error) {
      toast(error.message);
      setBusy(false);
    }
  };
  return html`<${Sheet} label=${t("access.add_person")} title=${t("access.add_person")} subtitle=${t("access.add_person_sub")} className="lit access-sheet" glow=${GLOW} onClose=${onClose}>
    <form class="access-add" onSubmit=${add}>
      <label class="access-field">
        <span>${t("access.name")}</span>
        <input type="text" maxlength="40" ref=${field} value=${name} onInput=${(event) => setName(event.target.value)} />
      </label>
      <p class="muted access-hint">${t("access.add_person_about")}</p>
      <button type="submit" class="btn access-make" disabled=${!name.trim() || busy}><${Icon} name="plus" />${t("access.add")}</button>
    </form>
  <//>`;
}

export function AccessSettings({ home }) {
  const [info, setInfo] = useState(null);
  const [code, setCode] = useState("");
  const [person, setPerson] = useState(null);
  const [busy, setBusy] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [inviting, setInviting] = useState(false); // false, or { person } it is for
  const [openPerson, setOpenPerson] = useState(null);
  const [adding, setAdding] = useState(false);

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
  // Everybody the viewer may give devices to, then anybody else a device is said to be of, then nobody's.
  const byName = (a, b) => nameOf(a).localeCompare(nameOf(b), effectiveLang());
  const owners = [...new Set([...(info.people || []), ...devices.map((device) => device.person).filter(Boolean)])].sort(byName);
  if (info.me && owners.includes(info.me)) owners.splice(0, 0, ...owners.splice(owners.indexOf(info.me), 1));
  const devicesOf = (person) => devices.filter((device) => device.person === person);
  const loose = devicesOf(null);
  const opened = openPerson && owners.includes(openPerson) ? openPerson : null;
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
                    <h3>${t("access.people")}${online > 0 && html` <small>${t("access.online_count", { n: online })}</small>`}</h3>
                    <button type="button" class="btn small" onClick=${() => setInviting({ person: null })}><${Icon} name="plus" />${t("access.invite_short")}</button>
                  </div>
                  <p class="muted access-hint">${t("access.sessions")}</p>
                  <div class="access-people">
                    ${owners.map((person) => {
                      const theirs = devicesOf(person);
                      const live = theirs.filter((device) => device.online).length;
                      const me = home.me?.id === person && home.me.reading;
                      return html`<div class="access-person" key=${person}>
                        <button type="button" class="access-person-head" onClick=${() => setOpenPerson(person)}>
                          <span class="access-avatar">${initialOf(nameOf(person))}</span>
                          <span class="row-text">
                            <b>${nameOf(person)}${me?.where && html` · ${t("who.me." + me.where, { zone: me.zone })}`}</b>
                            <small>${[countOf(theirs.length), live > 0 && t("access.online_count", { n: live })].filter(Boolean).join(" · ")}</small>
                          </span>
                          <${Icon} name="chevron" />
                        </button>
                        ${theirs.length > 0 &&
                        html`<div class="rows">${theirs.map((device) => html`<${DeviceRow} key=${device.id} device=${device} nameOf=${nameOf} onOpen=${setOpenId} />`)}</div>`}
                      </div>`;
                    })}
                    ${loose.length > 0 &&
                    html`<div class="access-person">
                      <div class="access-person-head static">
                        <span class="access-avatar none"><${Icon} name="users" /></span>
                        <span class="row-text"><b>${t("access.no_person")}</b><small>${t("access.no_person_hint")}</small></span>
                      </div>
                      <div class="rows">${loose.map((device) => html`<${DeviceRow} key=${device.id} device=${device} nameOf=${nameOf} onOpen=${setOpenId} />`)}</div>
                    </div>`}
                    ${devices.length === 0 && html`<p class="muted">${t("access.none")}</p>`}
                  </div>
                  ${info.everyone && html`<button type="button" class="btn small access-add-person" onClick=${() => setAdding(true)}><${Icon} name="user" />${t("access.add_person")}</button>`}`}`}
    </div>
    ${open && html`<${DeviceSheet} key=${open.id} device=${open} people=${info.people} nameOf=${nameOf} change=${change} revoke=${revoke} onClose=${() => setOpenId(null)} />`}
    ${opened &&
    !open &&
    !inviting &&
    html`<${PersonSheet}
      key=${opened}
      person=${opened}
      nameOf=${nameOf}
      mayRename=${info.everyone || opened === info.me}
      mayGive=${info.people.includes(opened)}
      devices=${devicesOf(opened)}
      loose=${loose}
      onOpen=${setOpenId}
      onGive=${(device) => change(device, { person: opened })}
      onInvite=${() => setInviting({ person: opened })}
      onRenamed=${load}
      onClose=${() => setOpenPerson(null)}
    />`}
    ${adding &&
    html`<${AddPersonSheet}
      onAdded=${(person) => {
        setAdding(false);
        load().then(() => setOpenPerson(person));
      }}
      onClose=${() => setAdding(false)}
    />`}
    ${inviting &&
    html`<${InviteSheet}
      people=${info.people}
      nameOf=${nameOf}
      initial=${inviting.person}
      onClose=${() => {
        setInviting(false);
        load();
      }}
    />`}
  </section>`;
}
