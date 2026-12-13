// The controllers and keyboard of a VirtualHere hub, used by the PC plugged into a TV (pc.py, and the
// agent's virtualhere.py): the PC takes them when anything is opened on it (a game, before it starts)
// and keeps them. The remote says whether they are all with the PC («Mandos 3/3») and takes the missing
// ones with a tap; the PC's settings choose which ones, and can let them go.

import { html, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { toast } from "../store.js";
import "../strings-usb.js";

const api = (pc) => `api/pc/${encodeURIComponent(pc.id)}/usb`;
/** How VirtualHere is on the PC, as its agent last looked: null when it is off or has no client. */
export const usbOf = (pc) => (pc?.online && pc.state?.usb?.client ? pc.state.usb : null);

function useUsb(pc) {
  const [busy, setBusy] = useState(null);
  const run = (action) => {
    if (busy) return;
    navigator.vibrate?.(8);
    setBusy(action);
    post(api(pc), { action })
      .then((answer) => {
        const usb = answer.usb;
        if (action === "connect") toast(usb?.synced ? t("usb.connected", { n: usb.mine }) : t("usb.partly", { n: usb?.mine || 0, of: usb?.wanted || 0 }));
        if (action === "release") toast(t("usb.released"));
      })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(null));
  };
  return [busy, run];
}

/** What the devices are up to in a few words: «3/3 con el PC», «1 de 3», «VirtualHere cerrado». */
function usbLine(usb) {
  if (usb.error) return t("usb.error");
  if (!usb.running) return t("usb.closed");
  if (!usb.hubs?.length) return t("usb.no_hub");
  if (!usb.wanted) return t("usb.none");
  return usb.synced ? t("usb.synced", { n: usb.mine }) : t("usb.missing", { n: usb.mine, of: usb.wanted });
}

/** On the remote: whether the controllers are with the PC; a tap takes the missing ones. */
export function UsbChip({ pc }) {
  const usb = usbOf(pc);
  const [busy, run] = useUsb(pc);
  if (!usb || pc.usb_keep === false) return null;
  const ok = usb.synced;
  return html`<button
    type="button"
    class=${`chip small usb-chip${ok ? " ok" : " warn"}${busy ? " busy" : ""}`}
    title=${t(ok ? "usb.chip.ok" : "usb.chip.fix")}
    disabled=${!!busy}
    onClick=${() => run("connect")}
  >
    <${Icon} name=${ok ? "check" : "gamepad"} />${busy === "connect" ? t("usb.connecting") : `${t("usb.title.short")} · ${usbLine(usb)}`}
  </button>`;
}

/** In the PC's settings: keeping them, which ones, and taking or letting them go now. */
export function UsbSettings({ pc }) {
  const usb = usbOf(pc);
  const [busy, run] = useUsb(pc);
  if (!usb) return null;
  const settle = (body) => post(`api/pc/${encodeURIComponent(pc.id)}`, body, "PUT").catch((error) => toast(error.message));
  const skip = pc.usb_skip || [];
  const toggle = (name) => settle({ usb_skip: skip.includes(name) ? skip.filter((n) => n !== name) : [...skip, name] });
  return html`<div class="group-title"><span>${t("usb.title")}</span></div>
    <div class="chips">
      <button type="button" class="chip" aria-pressed=${String(pc.usb_keep !== false)} title=${t("usb.keep.hint")} onClick=${() => settle({ usb_keep: pc.usb_keep === false })}>
        <${Icon} name="repeat" />${t("usb.keep")}
      </button>
    </div>
    <small class=${`hint${usb.synced ? "" : " warn"}`}>${usbLine(usb)}</small>
    ${usb.devices?.length > 0 &&
    html`<div class="chips usb-devices" role="group" aria-label=${t("usb.devices")}>
      ${usb.devices.map(
        (device) => html`<button type="button" key=${device.address} class=${`chip usb-device${device.mine ? " mine" : device.other ? " busy" : ""}`} aria-pressed=${String(!skip.includes(device.name))} title=${device.other ? t("usb.other", { who: device.other }) : device.mine ? t("usb.mine") : t("usb.free")} onClick=${() => toggle(device.name)}>
          <span class="usb-dot" aria-hidden="true"></span>${device.name}
        </button>`,
      )}
    </div>`}
    <div class="pc-row">
      <button type="button" class="btn small" disabled=${!!busy} onClick=${() => run("connect")}><${Icon} name="gamepad" />${t(busy === "connect" ? "usb.connecting" : "usb.connect")}</button>
      <button type="button" class="btn small quiet" disabled=${!!busy || !usb.mine} onClick=${() => run("release")}><${Icon} name="x" />${t("usb.release")}</button>
    </div>`;
}
