// File contents stay on the local panel until a preview is requested. Its parser
// runs in Atalaya, outside generated views. Nothing is written before Save.
import { html, useState } from "../../vendor/preact-htm.js";
import { t } from "../i18n.js";
import { Icon } from "../icons.js";

export function FileImport({ call, onAdd, source }) {
  const [action, setAction] = useState("append");
  const [file, setFile] = useState(null);
  const [title, setTitle] = useState("");
  const [path, setPath] = useState("");
  const [reference, setReference] = useState("");
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const choose = (event) => {
    const next = event.target.files?.[0];
    setTitle((next?.name || "").replace(/\.(json|csv|tsv)$/i, "").slice(0, 70));
    setPath("");
    setReference("");
    setPreview(null);
    setError("");
    setFile(next);
  };
  const submit = async (event) => {
    event.preventDefault();
    if (!file || busy) return;
    const form = event.currentTarget;
    setError("");
    setBusy(true);
    try {
      if (file.size > 128 * 1024) throw Error(t("made.file_size"));
      const content = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      const target = source ? { id: source.id, revision: source.revision, action } : { title, reference: reference.trim() };
      const args = { ...target, content, path, commit: !!preview };
      if (new Blob([JSON.stringify(args)]).size > 190 * 1024) throw Error(t("made.file_size"));
      const result = await call("source_file", args);
      if (result.preview) {
        setPreview(result.preview);
        return;
      }
      form.reset();
      const group = form.closest("details");
      if (group) group.open = false;
      setFile(null);
      setPreview(null);
      setPath("");
      setReference("");
      setTitle("");
      onAdd(result.source);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return html`<details class="made-group">
    <summary><${Icon} name=${source?"refresh":"plus"} />${t(source?"made.update_file":"made.file")}<${Icon} name="chevron" /></summary>
    <form class="made-form" onSubmit=${submit}>
      <small>${t("made.file_hint")}</small>
      ${source && html`<small>${t("made.update_hint")}</small>
        <select aria-label=${t("made.update_kind")} value=${action} disabled=${busy}
          onChange=${e => { setAction(e.target.value); setPreview(null); }}>
          <option value="append">${t("made.append")}</option>
          <option value="replace">${t("made.replace")}</option>
        </select>`}
      <input type="file" aria-label=${t("made.file")} disabled=${busy} accept=".json,.csv,.tsv" onChange=${choose} required />
      ${file && html`
        ${!source && html`<input aria-label=${t("made.title_field")} placeholder=${t("made.title_field")} maxlength="70" required
          value=${title} disabled=${busy} onInput=${e => setTitle(e.target.value)} />`}
        ${/\.json$/i.test(file.name) && html`<input placeholder=${t("made.json_path")} aria-label=${t("made.json_path")}
          maxlength="160" value=${path} disabled=${busy} onInput=${e => { setPath(e.target.value); setPreview(null); }} />`}
        ${!source && html`<input type="url" aria-label=${t("made.credit")} placeholder=${t("made.credit")} maxlength="1024"
          value=${reference} disabled=${busy} onInput=${e => setReference(e.target.value)} />`}
        ${preview && html`<small role="status">${t(preview.count===1 ? "made.row" : "made.rows", { count: preview.count })} · ${preview.fields.join(", ")}</small>`}
        <button class="btn ai-btn" type="submit" disabled=${busy || (!source && !title.trim())}>
          ${t(!preview ? "made.preview" : source ? "made." + action + "_yes" : "made.save_source")}
        </button>
      `}
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}

const columns = ["id", "begin", "a", "b", "end", "stage", "round", "format", "score", "maps", "previous"];
const initialColumns = fields => Object.fromEntries(columns.map(name => [
  name, fields.find(field => field.toLowerCase() === name) || "",
]));

export function TableImport({ source, call, onOpen, GameSelect }) {
  const [game, setGame] = useState("sc2");
  const [title, setTitle] = useState(source.title);
  const [fields, setFields] = useState(() => initialColumns(source.fields));
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      const result = await call("esports_from_source", {
        game, title, source: source.id, columns: fields, commit: !!preview, revision: preview?.source.revision,
      });
      if (result.preview) setPreview(result.preview);
      else onOpen(result.view.id);
    } catch (e) {
      setPreview(null);
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const missing = columns.slice(0, 4).some(key => !fields[key]);
  return html`<details class="made-group made-table-import">
    <summary><${Icon} name="trophy" />${t("made.from_table")}<${Icon} name="chevron" /></summary>
    <form class="made-form" onSubmit=${submit}>
      <small>${t("made.table_hint")}</small>
      <input aria-label=${t("made.event_name")} maxlength="85" required value=${title} disabled=${busy}
        onInput=${e => { setTitle(e.target.value); setPreview(null); }} />
      <${GameSelect} game=${game} setGame=${v => { setGame(v); setPreview(null); }} />
      <details open=${missing}>
        <summary>${t("made.match_columns")}<${Icon} name="chevron" /></summary>
        ${columns.map((name, i) => html`<label class="made-column" key=${name}>
          <span>${t("made.column." + name)}${i < 4 ? " *" : ""}</span>
          <select disabled=${busy} value=${fields[name]} onChange=${e => {
            setFields({ ...fields, [name]: e.target.value });
            setPreview(null);
          }}>
            <option value="">—</option>
            ${source.fields.map(field => html`<option key=${field} value=${field}>${field}</option>`)}
          </select>
        </label>`)}
      </details>
      ${preview && html`<small role="status">${preview.title} · ${preview.start} – ${preview.end}<br/>
        ${t("made.preview_count", { matches: preview.matches, games: preview.games })}</small>`}
      <button class="btn ai-btn" type="submit" disabled=${busy || missing || !title.trim()}>
        ${t(preview ? (preview.update ? "made.update_event" : "made.save_event") : "made.preview")}
      </button>
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}
