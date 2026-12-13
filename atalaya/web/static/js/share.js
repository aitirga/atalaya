// Sending somebody of the house a link to something in Atalaya: the phone's own share sheet (Messages,
// WhatsApp…) where the browser has one, else the address copied. At home the page is plain http, where
// browsers lend neither the share sheet nor the clipboard's new API, so the copy falls back to the old way.
// The link opens Atalaya at the same thing on the other device (a channel: main.js and views/creators.js).

import { html, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { toast } from "./store.js";
import "./strings-creators.js";

/** This Atalaya's address at `path` (a hash route: «canal/youtube/UC…»). */
export const linkTo = (path) => `${location.origin}${location.pathname}#/${path}`;

function copyOldWay(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.cssText = "position:fixed;top:0;left:0;opacity:0;";
  document.body.append(area);
  area.select();
  let done = false;
  try {
    done = document.execCommand("copy");
  } catch {
    done = false;
  }
  area.remove();
  return done;
}

/** Copy `text`, saying so: "copied", or "shown" when the browser refused (the toast then shows it). */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("share.copied"));
    return "copied";
  } catch {
    if (copyOldWay(text)) {
      toast(t("share.copied"));
      return "copied";
    }
    toast(text);
    return "shown";
  }
}

/** Share the link to `path`: "shared", "copied", "shown", or null when the person closed the share sheet. */
export async function shareLink({ title, text, path }) {
  const url = linkTo(path);
  if (navigator.share) {
    try {
      await navigator.share({ title, text, url });
      return "shared";
    } catch (error) {
      if (error?.name === "AbortError") return null;
    }
  }
  return copyText(url);
}

/** A button that shares the link to `path`; its words say what happens on this device. */
export function ShareButton({ title, text, path, className = "chip", label }) {
  const [busy, setBusy] = useState(false);
  const words = label || t(navigator.share ? "share.send" : "share.copy");
  return html`<button type="button" class=${className} disabled=${busy} onClick=${() => {
    setBusy(true);
    shareLink({ title, text, path }).finally(() => setBusy(false));
  }}><${Icon} name=${navigator.share ? "share" : "copy"} />${words}</button>`;
}
