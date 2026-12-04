// Settings: the door to the internet. Type the code a new device shows to let it in, see the
// devices that hold a key and take one back (atalaya_server/access.py).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, t } from "../i18n.js";
import "../strings-access.js";
import { effectiveLang, toast } from "../store.js";
import { SectionHead } from "../ui.js";

const DIGITS = 6;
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
const iconOf = (name) => (/iPhone|Android/.test(name) ? "phone" : "laptop");

export function AccessSettings({ home }) {
  const [info, setInfo] = useState(null);
  const [code, setCode] = useState("");
  const [person, setPerson] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = () =>
    send("api/access")
      .then(setInfo)
      .catch(() => setInfo(null));
  useEffect(() => {
    load();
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

  const certificate = info.certificate;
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
                  <h3>${t("access.devices")}</h3>
                  ${info.devices.length === 0
                    ? html`<p class="muted">${t("access.none")}</p>`
                    : html`<div class="rows card-ish">
                        ${info.devices.map(
                          (device) =>
                            html`<div class="row" key=${device.id}>
                              <span class="row-icon"><${Icon} name=${iconOf(device.name)} /></span>
                              <span class="row-text">
                                <b>${device.name}${device.current ? html` <span class="tag">${t("access.this")}</span>` : ""}</b>
                                <small>
                                  ${[device.person && nameOf(device.person), t("access.seen", { when: ago(new Date(device.seen * 1000).toISOString()) })]
                                    .filter(Boolean)
                                    .join(" · ")}
                                </small>
                              </span>
                              <button type="button" class="round" title=${t("access.revoke", { name: device.name })} aria-label=${t("access.revoke", { name: device.name })} onClick=${() => revoke(device)}>
                                <${Icon} name="trash" />
                              </button>
                            </div>`,
                        )}
                      </div>`}`}`}
    </div>
  </section>`;
}
