// Linking the owner's tado° account (tado.py): tado's sign-in page confirms a code, and this waits for it.
// Clima offers to link it while the heating is only worked out; Integraciones shows it and unlinks it.

import { useEffect, useState } from "../vendor/preact-htm.js";
import { forgetHeating } from "./charts.js";
import { t } from "./i18n.js";
import { toast } from "./store.js";
import "./strings-spending.js";

/** { status, pending, busy, link(), unlink() }; status is null until known, and false where there is no tado (demo). */
export function useTadoLink(onChange = () => {}) {
  const [status, setStatus] = useState(null);
  const [pending, setPending] = useState(null);
  const [busy, setBusy] = useState(false);

  const read = async () => {
    const response = await fetch("api/tado");
    if (response.status === 404) return false;
    return response.json();
  };

  useEffect(() => {
    read().then(setStatus, () => setStatus(false));
  }, []);

  useEffect(() => {
    if (!pending) return undefined;
    const timer = setInterval(async () => {
      try {
        const answer = await read();
        if (answer.linked) {
          setPending(null);
          setStatus(answer);
          forgetHeating();
          onChange();
          toast(t("tado.linked"));
        } else if (!answer.pending) {
          setPending(null);
          if (answer.error) toast(t("tado.error", { error: answer.error }));
        }
      } catch {
        /* the next try will tell */
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [pending]);

  const send = async (method) => {
    setBusy(true);
    try {
      const response = await fetch(method === "DELETE" ? "api/tado" : "api/tado/link", { method });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok || !answer.ok) throw new Error(answer.error || response.statusText);
      if (method === "DELETE") {
        setStatus(answer);
        forgetHeating();
        onChange();
      } else {
        setPending(answer.pending);
        window.open(answer.pending.url, "_blank", "noopener");
      }
    } catch (error) {
      toast(t("tado.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  };

  return { status, pending, busy, link: () => send("POST"), unlink: () => send("DELETE") };
}
