// «Me sigue»: one button, whatever it listens with. A piano that is connected needs nothing else.
import { html, useEffect } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { MIC_PROBLEMS } from "../songs-listen.js";
import { toast } from "../store.js";

export function useFollowProblems(ear) {
  useEffect(() => { if (ear?.problem) toast(MIC_PROBLEMS[ear.problem] || "No se pudo escuchar. Vuelve a intentarlo."); }, [ear?.problem]);
}

/** What there is to say of it: nothing while it knows where they are. */
export function heard(ear, pulse = false) {
  if (!ear || ear.state === "off") return "";
  if (ear.state === "opening") return "Abriendo el micrófono…";
  if (ear.source === "midi" && !ear.lost && !(pulse && ear.bpm)) return ""; // a piano is always there: there is nothing to wait for
  if (ear.lost) return "No sé por dónde vas. Toca la parte que suena.";
  if (pulse && ear.bpm) return `Pulso · ${ear.bpm} BPM`;
  return ear.section === null ? "Escuchando. Empieza cuando quieras." : "";
}

export function FollowButton({ ear, small = false }) {
  if (!ear?.can) return null;
  const on = ear.state !== "off";
  const piano = ear.source === "midi";
  return html`<button type="button" class=${small ? "btn small sa-listening" : "sl-roll"} aria-pressed=${String(on)}
    aria-label=${on ? "Dejar de escuchar" : "Que la letra me siga al tocar"}
    title=${on ? `Te sigue con ${piano ? "el piano, que también lleva la banda" : "el micrófono"}. Pulsa para parar.` : "La hoja va por donde tocas. Sin ello, la banda va a tempo fijo."} onClick=${ear.toggle}>
    <${Icon} name=${piano ? "piano" : "mic"} /><span>Me sigue</span></button>`;
}
