// Gasto's estimates, editable: the devices behind each measured plug (their W on and in standby) and the
// house's base (what is always plugged in and nothing measures). Kept by the server (plug_blocks.py,
// /api/spending/estimates); the report is made again after a save.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson, post } from "../assistant.js";
import { Icon } from "../icons.js";
import { t } from "../i18n.js";
import { toast } from "../store.js";

const number = (value) => Number(String(value).replace(",", "."));
const slug = (name) =>
  name
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 40) || "aparato";

function unique(id, taken) {
  let found = id;
  for (let n = 2; taken.has(found); n += 1) found = `${id}_${n}`;
  return found;
}

/** A W field: decimal, small. */
function Watts({ label, value, onInput }) {
  return html`<label class="est-w">
    <span>${label}</span>
    <input type="text" inputmode="decimal" autocomplete="off" value=${value} onInput=${(event) => onInput(event.currentTarget.value)} />
  </label>`;
}

function Remove({ name, onRemove }) {
  return html`<button type="button" class="est-remove" aria-label=${t("spend.est.remove", { name })} title=${t("spend.est.remove", { name })} onClick=${onRemove}>
    <${Icon} name="x" />
  </button>`;
}

export function EstimatesEditor({ onSaved }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState({}); // block id -> {name, entity, on_w, standby_w}
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open || data) return;
    getJson("api/spending/estimates")
      .then(setData)
      .catch((error) => toast(t("spend.est.error", { error: error.message })));
  }, [open]);

  const setMember = (b, m, key, value) =>
    setData({
      ...data,
      blocks: data.blocks.map((block, i) => (i !== b ? block : { ...block, members: block.members.map((member, j) => (j !== m ? member : { ...member, [key]: value })) })),
    });
  const removeMember = (b, m) =>
    setData({ ...data, blocks: data.blocks.map((block, i) => (i !== b ? block : { ...block, members: block.members.filter((_, j) => j !== m) })) });
  const addMember = (b) => {
    const draft = adding[data.blocks[b].id] || {};
    const name = String(draft.name || "").trim();
    if (!name) return;
    const block = data.blocks[b];
    const entity = String(draft.entity || "").trim();
    const member = {
      id: unique(slug(name), new Set(block.members.map((item) => item.id))),
      name,
      kind: entity ? "media" : "fixed",
      on_w: draft.on_w ?? "0",
      standby_w: draft.standby_w ?? "0",
      ...(entity ? { entity } : {}),
    };
    setData({ ...data, blocks: data.blocks.map((item, i) => (i !== b ? item : { ...item, members: [...item.members, member] })) });
    setAdding({ ...adding, [block.id]: {} });
  };
  const setLine = (l, key, value) => setData({ ...data, basal: data.basal.map((line, i) => (i !== l ? line : { ...line, [key]: value })) });
  const addLine = () => setData({ ...data, basal: [...data.basal, { id: "", name: "", watts: "" }] });

  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const blocks = data.blocks.map((block) => ({
        ...block,
        members: block.members.map((member) => ({
          ...member,
          on_w: number(member.on_w),
          standby_w: number(member.standby_w),
          ...(member.idle_w != null ? { idle_w: number(member.idle_w) } : {}),
        })),
      }));
      const kept = data.basal.filter((line) => String(line.name).trim());
      const taken = new Set(kept.map((line) => line.id).filter(Boolean));
      const basal = kept.map((line) => {
        const id = line.id || unique(slug(line.name), taken);
        taken.add(id);
        return { id, name: String(line.name).trim(), watts: number(line.watts) };
      });
      const answer = await post("api/spending/estimates", { blocks, basal }, "PUT");
      setData(answer);
      toast(t("spend.est.saved"));
      onSaved?.();
    } catch (error) {
      toast(t("spend.est.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  };

  return html`<details class="gas-settings est" open=${open} onToggle=${(event) => setOpen(event.currentTarget.open)}>
    <summary>${t("spend.est.title")}</summary>
    ${data &&
    html`<form class="est-form" onSubmit=${save}>
      ${data.blocks.map(
        (block, b) => html`<fieldset class="est-group" key=${block.id}>
          <legend>${t("spend.est.block", { name: block.name })}</legend>
          ${block.members.map(
            (member, m) => html`<div class="est-row" key=${member.id}>
              <span class="est-name">${member.name}</span>
              <${Watts} label=${t("spend.est.on")} value=${member.on_w} onInput=${(value) => setMember(b, m, "on_w", value)} />
              <${Watts} label=${t("spend.est.standby")} value=${member.standby_w} onInput=${(value) => setMember(b, m, "standby_w", value)} />
              <${Remove} name=${member.name} onRemove=${() => removeMember(b, m)} />
            </div>`,
          )}
          <div class="est-row add">
            <input
              class="est-text"
              placeholder=${t("spend.est.name")}
              value=${adding[block.id]?.name || ""}
              onInput=${(event) => setAdding({ ...adding, [block.id]: { ...adding[block.id], name: event.currentTarget.value } })}
            />
            <input
              class="est-text"
              placeholder=${t("spend.est.entity")}
              value=${adding[block.id]?.entity || ""}
              onInput=${(event) => setAdding({ ...adding, [block.id]: { ...adding[block.id], entity: event.currentTarget.value } })}
            />
            <${Watts}
              label=${t("spend.est.on")}
              value=${adding[block.id]?.on_w ?? ""}
              onInput=${(value) => setAdding({ ...adding, [block.id]: { ...adding[block.id], on_w: value } })}
            />
            <${Watts}
              label=${t("spend.est.standby")}
              value=${adding[block.id]?.standby_w ?? ""}
              onInput=${(value) => setAdding({ ...adding, [block.id]: { ...adding[block.id], standby_w: value } })}
            />
            <button type="button" class="btn small" disabled=${!String(adding[block.id]?.name || "").trim()} onClick=${() => addMember(b)}>
              <${Icon} name="plus" /><span>${t("spend.est.add_device")}</span>
            </button>
          </div>
        </fieldset>`,
      )}
      <fieldset class="est-group">
        <legend>${t("spend.est.basal")}</legend>
        ${data.basal.map(
          (line, l) => html`<div class="est-row basal" key=${line.id || `new-${l}`}>
            <input class="est-text" placeholder=${t("spend.est.name")} value=${line.name} onInput=${(event) => setLine(l, "name", event.currentTarget.value)} />
            <${Watts} label=${t("spend.est.watts")} value=${line.watts} onInput=${(value) => setLine(l, "watts", value)} />
            <${Remove} name=${line.name} onRemove=${() => setData({ ...data, basal: data.basal.filter((_, i) => i !== l) })} />
          </div>`,
        )}
        <div class="est-row add">
          <button type="button" class="btn small" onClick=${addLine}><${Icon} name="plus" /><span>${t("spend.est.add_line")}</span></button>
        </div>
      </fieldset>
      <p class="est-hint">${t("spend.est.hint")}</p>
      <button type="submit" class="btn small primary" disabled=${busy}>${t("spend.est.save")}</button>
    </form>`}
  </details>`;
}
