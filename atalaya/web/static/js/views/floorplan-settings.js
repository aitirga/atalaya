// Settings: the floor plan behind the 3D view, as JSON (the format is in atalaya_server/floorplan.py
// and in the Documentation tab). It is saved in the app's data folder, never in the repository.

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { store, toast } from "../store.js";
import { SectionHead } from "../ui.js";

const api = (path) => new URL(path, document.baseURI);

async function send(method, body) {
  const response = await fetch(api("api/floorplan"), {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ?? undefined,
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok || answer.ok === false) throw new Error(answer.error || response.statusText);
  return answer;
}

export function FloorplanSettings() {
  const current = store.floorplan;
  const [text, setText] = useState(null); // null: not editing
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const plan = current?.plan;

  const start = () => {
    setError("");
    setText(plan ? JSON.stringify(plan, null, 1) : "");
  };
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      JSON.parse(text); // say so here rather than after a round trip
      await send("PUT", text);
      setText(null);
      toast(t("house.saved"));
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    setBusy(true);
    try {
      await send("DELETE");
      setText(null);
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  };

  const summary = plan
    ? t("house.summary", { rooms: plan.rooms.length, lights: plan.lights.length, things: plan.things.length })
    : t("house.none");
  return html`<section>
    <${SectionHead} title=${t("house.plan")} />
    <div class="card floorplan-card">
      <div class="row">
        <span class="row-icon"><${Icon} name="cube" /></span>
        <span class="row-text"><b>${summary}</b><small>${current?.custom ? t("house.custom") : plan ? t("house.demo") : t("house.none_hint")}</small></span>
        ${text === null && html`<button type="button" class="btn small" onClick=${start}>${t("house.edit")}</button>`}
      </div>
      ${text !== null &&
      html`<div class="floorplan-edit">
        <textarea spellcheck="false" autocomplete="off" value=${text} onInput=${(event) => setText(event.currentTarget.value)} placeholder='{"cell": 0.8, "grid": ["#####", "#...#", "#####"], "rooms": [], "lights": [], "things": []}'></textarea>
        ${error && html`<div class="floorplan-error" role="alert">${error}</div>`}
        <div class="floorplan-actions">
          ${current?.custom && html`<button type="button" class="btn small quiet" disabled=${busy} onClick=${remove}>${t("house.remove")}</button>`}
          <span class="grow"></span>
          <button type="button" class="btn small" disabled=${busy} onClick=${() => setText(null)}>${t("house.cancel")}</button>
          <button type="button" class="btn small primary" disabled=${busy || !text.trim()} onClick=${save}>${t("house.save")}</button>
        </div>
      </div>`}
    </div>
  </section>`;
}
