// The native library is available with or without a model. Its controls are outside the sandbox.
import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { t } from "../i18n.js";
import { Icon } from "../icons.js";
import { effectiveLang, store, toast } from "../store.js";
import { FileImport, TableImport } from "./view-import.js";
import "../strings-views.js";

export const library = async (tool, args = {}) => (await post("api/made/library", { tool, args })).result;

const normalize = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
const GameSelect = ({ game, setGame }) => html`<select aria-label=${t("made.game")} value=${game} onChange=${e=>setGame(e.target.value)}>
  ${(store.esports?.all_games || store.esports?.games || []).map(one=>html`<option value=${one.key} key=${one.key}>${one.name}</option>`)}
</select>`;

function SeasonForm({ onOpen }) {
  const [game, setGame] = useState("sc2");
  const [year, setYear] = useState(2026);
  const [scope, setScope] = useState("full");
  const extra = game==="sc2" && Number(year)===2026;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await library("esports_import", { game, year:Number(year), scope:extra?scope:"full", videos:true });
      onOpen(result.view.id);
    } catch (e) {
      setError(e.message);
    } finally { setBusy(false); }
  };
  return html`<details class="made-group season">
    <summary><${Icon} name="trophy" />${t("made.season")}<${Icon} name="chevron" /></summary>
    <form class="made-form" onSubmit=${submit}>
      <small>${t("made.season_hint")}</small>
      <div class="made-fields">
        <${GameSelect} game=${game} setGame=${setGame} />
        <input type="number" min="1990" max="2100" aria-label=${t("made.year")} required value=${year} onInput=${e=>setYear(e.target.value)} />
      </div>
      ${extra && html`<select aria-label=${t("made.scope")} value=${scope} onChange=${e=>setScope(e.target.value)}>
        <option value="full">${t("made.full")}</option>
        <option value="pandascore">${t("made.only_ps")}</option>
        <option value="directory">${t("made.only_links")}</option>
      </select>`}
      <button type="submit" class="btn ai-btn" disabled=${busy}>${t(busy?"made.refreshing":"made.import")}</button>
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}

function DirectoryForm({ onAdd }) {
  const [query, setQuery] = useState("");
  const [year, setYear] = useState("2026");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [found, setFound] = useState(null);
  const inspect = async (event, connect=false) => {
    event.preventDefault();
    if(busy) return;
    setBusy(true);
    setError("");
    try {
      if(connect) {
        const {source} = await library("source_add",{title:"SC2Links",url:"https://www.sc2links.com/vods/",format:"sc2links"});
        onAdd(source);
      } else {
        setFound(await library("esports_directory",{query,year:year?Number(year):undefined,limit:50}));
      }
    } catch(e) {setError(e.message)}
    finally {setBusy(false)}
  };
  return html`<details class="made-group">
    <summary><${Icon} name="trophy" />${t("made.directory")}<${Icon} name="chevron" /></summary>
    <form class="made-form" onSubmit=${event=>inspect(event)}>
      <small>${t("made.directory_hint")}</small>
      <div class="made-fields">
        <input aria-label="SC2Links" type="search" placeholder="GSL, HomeStory…" value=${query}
          maxlength="120" onInput=${e=>{setQuery(e.target.value);setFound(null)}} />
        <input type="number" min="1990" max="2100" aria-label=${t("made.year")} value=${year}
          onInput=${e=>{setYear(e.target.value);setFound(null)}} />
      </div>
      <button class="btn small" disabled=${busy} type="submit"><${Icon} name="search" />${t("made.search_directory")}</button>
      ${found && html`<div class="made-directory">
        <small>${t("made.listed",{n:found.events.length,total:found.total})}</small>
        ${found.events.map(row=>html`<a key=${row.id} href=${row.url} target="_blank" rel="noopener noreferrer">
          <span>${row.name}</span><small>${row.listed}</small></a>`)}
      </div>`}
      <button class="btn ai-btn" disabled=${busy} type="button" onClick=${e=>inspect(e,true)}>${t(busy?"made.refreshing":"made.directory_add")}</button>
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}

function ChannelForm() {
  const [game, setGame] = useState("sc2");
  const [channel, setChannel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async (event)=>{
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await library("esports_channel_add", {game, channel});
      toast(t("made.verified"));
      setChannel("");
    } catch (e) {setError(e.message)}
    finally {setBusy(false)}
  };
  return html`<details class="made-group">
    <summary><${Icon} name="tv" />${t("made.channel")}<${Icon} name="chevron" /></summary>
    <form class="made-form" onSubmit=${save}>
      <${GameSelect} game=${game} setGame=${setGame} />
      <input placeholder=${t("made.handle")} aria-label=${t("made.handle")} value=${channel} required onInput=${e=>setChannel(e.target.value)} />
      <button class="btn ai-btn" disabled=${busy} type="submit">${t(busy?"made.refreshing":"made.connect")}</button>
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}

function AddSource({ onAdd, empty }) {
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [format, setFormat] = useState("");
  const [path, setPath] = useState("");
  const [candidates, setCandidates] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const select = (row) => {
    setUrl(row.url);
    setFormat(row.format);
    setPath(row.path || "");
    if (!title) setTitle(row.title || "");
    setCandidates(null);
  };
  const submit = async (event, inspect = false) => {
    event.preventDefault();
    if (busy) return;
    const element = event.currentTarget.closest("details");
    setBusy(true);
    setError("");
    try {
      if (inspect) {
        const data = await library("source_discover", {url});
        setCandidates(data.candidates);
        return;
      }
      const { source } = await library("source_add", {title, url, format:format || undefined, path:path || undefined});
      onAdd(source);
      setTitle(""); setUrl(""); setPath(""); setFormat(""); setCandidates(null);
      element.open = false;
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  };
  return html`<details class="made-group" open=${empty}>
    <summary><${Icon} name="plus" />${t("made.add")}<${Icon} name="chevron" /></summary>
    <form onSubmit=${(e)=>submit(e)} class="made-form">
      <small>${t("made.public")}</small>
      <input placeholder=${t("made.title_field")} aria-label=${t("made.title_field")} required maxlength="70" value=${title} onInput=${e=>setTitle(e.target.value)} />
      <input placeholder="https://…" aria-label=${t("made.url")} type="url" required pattern="https://.*" maxlength="1024" value=${url} onInput=${e=>{setUrl(e.target.value); setCandidates(null);}} />
      <button type="button" class="btn small" disabled=${busy || !url.startsWith("https://")} onClick=${e=>submit(e,true)}><${Icon} name="search" />${t("made.inspect")}</button>
      ${candidates && !candidates.length && html`<small>${t("made.no_data")}</small>`}
      ${candidates?.map(row=>html`<button class="made-candidate" type="button" onClick=${()=>select(row)}>
        <b>${[row.format.toUpperCase(),row.path,row.title].filter(Boolean).join(" · ")}</b><small>${row.url}</small>
      </button>`)}
      <select aria-label=${t("made.format")} value=${format} onChange=${e=>{setFormat(e.target.value);setPath("");}}>
        <option value="">${t("made.auto")}</option><option value="json">JSON</option><option value="csv">CSV</option>
        <option value="rss">RSS / Atom</option><option value="table">${t("made.table")}</option>
        ${format==="sc2links" && html`<option value="sc2links">SC2Links</option>`}
      </select>
      ${!["csv","rss","sc2links"].includes(format) && html`<input placeholder=${t("made.path")} aria-label=${t("made.path")} maxlength="160" value=${path} onInput=${e=>setPath(e.target.value)} />`}
      <button class="btn ai-btn" type="submit" disabled=${busy || !title.trim() || !url.trim()}>${t(busy ? "made.refreshing" : "made.connect")}</button>
      ${error && html`<small role="alert">${error}</small>`}
    </form>
  </details>`;
}

export function SourceLibrary({ onOpen, page, onSaved, initial }) {
  const [sources, setSources] = useState(null);
  const [editing, setEditing] = useState(null);
  const [sure, setSure] = useState(false);
  const [chosen, setChosen] = useState(page?.sources || []);
  const [filter, setFilter] = useState(initial?.query || "");
  const [hits, setHits] = useState(null);
  const [title, setTitle] = useState("");
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(()=>{
    let live=true;
    library("view_sources").then(result=>{
      if (!live) return;
      setSources(result.sources);
      const row = initial && result.sources.find(s=>s.id===initial.id);
      if (row) {
        setChosen([row.id]);
        setTitle(row.title);
        setQuery(row.title);
      }
    }).catch(e=>{if(live)setError(e.message)});
    return ()=>{live=false};
  },[]);
  const put = (source) => setSources(rows=>[...(!rows?.some(r=>r.id===source.id)?[source]:[]),...(rows || []).map(r=>r.id===source.id?{...r,...source}:r)]);
  const add = (source) => {
    put(source);
    setHits(null);
    if (!chosen.includes(source.id) && chosen.length<8) setChosen([...chosen,source.id]);
    if (!title) setTitle(source.title);
    setQuery("");
  };
  const act = async (fn) => {
    if(busy) return;
    setBusy(true);setError("");
    try {await fn()} catch(e){setError(e.message)} finally{setBusy(false)}
  };
  const toggle = row => {
    if(chosen.includes(row.id)) setChosen(chosen.filter(key=>key!==row.id));
    else if(chosen.length<8) {
      setChosen([...chosen,row.id]);
      if(!title) setTitle(row.title);
    }
  };
  const save = () => act(async () => {
    if (page) {
      await post(`api/made/${page.id}/manage`,{action:"bind",sources:chosen,revision:page.revision});
      onSaved();
    } else {
      const result = await library("view_from_sources",{title, sources:chosen,query:filter});
      onOpen(result.view.id);
    }
  });
  const manage = (row,action) => act(async()=>{
    const result = await library("source_manage",{action,id:row.id,title:action==="remove"?row.title:editing.title,revision:row.revision});
    if(result.removed) {
      setChosen(ids=>ids.filter(id=>id!==row.id));
      setSources(rows=>rows.filter(r=>r.id!==row.id));
    } else put(result.source);
    setEditing(null);
  });
  const search = () => act(async()=>{
    const data = await library("source_search",{query});
    setHits(Object.fromEntries(data.sources.map(r=>[r.id,r.matches])));
    if (!page && data.total) setFilter(query);
  });
  const terms = normalize(query).split(/\s+/);
  const matches = (sources || []).filter(r=>{
    if(hits) return hits[r.id] > 0;
    const label = normalize([r.title,r.url,r.reference,r.format,...r.fields].join(" "));
    return terms.every(term=>label.includes(term));
  });
  return html`<div class="made-library">
    <${AddSource} onAdd=${add} empty=${sources?.length===0} />
    <${FileImport} onAdd=${add} call=${library} />
    ${!page && store.esports && html`<${DirectoryForm} onAdd=${add} /><${ChannelForm} />`}
    <b>${t("made.linked_sources")}</b>
    <small>${t(sources?.length?"made.data_hint":"made.no_sources")}</small>
    ${sources?.length>0 && html`<form class="made-form" onSubmit=${e=>{e.preventDefault();if(query.trim()) search()}}>
      <input type="search" placeholder=${t("made.source_search")} aria-label=${t("made.source_search")} disabled=${busy}
        maxlength="250" value=${query} onInput=${e=>{setQuery(e.target.value);setHits(null);setError("");}} />
      ${query.trim() && html`<button class="btn small" disabled=${busy} type="submit">${t("made.data_search")}</button>`}
      ${hits && !matches.length && html`<small role="status">${t("made.no_rows")}</small>`}
    </form>`}
    ${matches.map(row=>html`<div class="made-source" key=${row.id}>
      <button type="button" class="made-pick" aria-pressed=${String(chosen.includes(row.id))} disabled=${chosen.length>=8&&!chosen.includes(row.id)} onClick=${()=>toggle(row)}>
        <${Icon} name=${chosen.includes(row.id)?"check":"plus"} />
        <span><b>${row.title}</b><small>${row.format.toUpperCase()} · ${t(hits?"made.matching_rows":row.count===1 ? "made.row" : "made.rows",{count:row.count,hits:hits?.[row.id]})}${row.url?" · "+new URL(row.url).hostname:""}</small>
        <small>${new Date(row.at*1000).toLocaleString(effectiveLang())} · ${row.fields.join(", ")}</small></span>
      </button>
      <button type="button" aria-expanded=${String(editing?.id===row.id)} aria-label=${t("made.options")+" · "+row.title} class="round"
        onClick=${()=>{setSure(false);setError("");setEditing(editing?.id===row.id?null:row)}}><${Icon} name="settings" /></button>
      ${editing?.id===row.id && html`<div class="made-actions">
        ${row.url && html`<small>${row.url}</small>`}
        ${row.reference && html`<small>${row.reference}</small>`}
        ${row.format==="local" && html`<${FileImport} key=${"file-"+row.revision} source=${row}
          call=${library} onAdd=${next=>{put(next);setEditing(next);setSure(false);}} />`}
        ${!page && store.esports && row.format!=="sc2links" && html`<${TableImport} key=${row.revision} source=${row}
          call=${library} onOpen=${onOpen} GameSelect=${GameSelect} />`}
        <input aria-label=${t("made.rename")} value=${editing.title} maxlength="70" onInput=${e=>setEditing({...editing,title:e.target.value})} />
        <button type="button" class="btn small" disabled=${busy||!editing.title.trim()||editing.title===row.title} onClick=${()=>manage(row,"rename")}>${t("made.rename")}</button>
        ${row.url && html`<button type="button" class="btn small" disabled=${busy} onClick=${()=>act(async()=>put((await library("source_refresh",{id:row.id})).source))}><${Icon} name="refresh" />${t("made.refresh")}</button>`}
        ${row.views?.length>0 && html`<small>${t("made.uses",{count:row.views.length})}</small>`}
        ${row.championships?.length>0 && html`<small>${t("made.usage_events",{count:row.championships.length})}</small>`}
        ${!row.views?.length && !row.championships?.length && html`<button type="button" class=${`btn small${sure?" danger":""}`} disabled=${busy} onClick=${()=>sure?manage(row,"remove"):setSure(true)}><${Icon} name="trash" />${t(sure?"made.remove_source":"made.delete")}</button>`}
      </div>`}
    </div>`)}
    ${!page && chosen.length>0 && html`<input aria-label=${t("made.title_field")} placeholder=${t("made.title_field")} maxlength="60" value=${title} onInput=${e=>setTitle(e.target.value)}/>
      <label class="made-form"><small>${t("made.initial_filter")}</small>
        <input type="search" maxlength="250" value=${filter} onInput=${e=>setFilter(e.target.value)}/>
      </label>`}
    ${(page || chosen.length>0) && html`<button type="button" class="btn ai-btn" disabled=${busy||(!page&&!title.trim())} onClick=${save}>${t(page?"made.save":"made.create_table",{count:chosen.length})}</button>`}
    ${error && html`<small role="alert">${error}</small>`}
  </div>`;
}

export function SavedViews({ onOpen, Card }) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState(null);
  const pages = store.made || [];
  const [error,setError] = useState("");
  useEffect(()=>{
    setHits(null);
    if (!query.trim()) return;
    let live = true;
    const timer=setTimeout(()=>library("view_list",{query}).then(result=>{if(live)setHits(result.views)}).catch(e=>{if(live)setError(e.message)}),230);
    return ()=>{live=false;clearTimeout(timer)};
  },[query,pages]);
  const list = hits || pages.filter(p=>normalize([p.title,p.about,...(p.tools||[])].join(" ")).includes(normalize(query)));
  return html`<div class="made-library">
    <input type="search" aria-label=${t("made.search")} placeholder=${t("made.search")} value=${query} onInput=${e=>{setError("");setQuery(e.target.value)}} />
    ${error && html`<small role="alert">${error}</small>`}
    ${!query && store.esports && html`<${SeasonForm} onOpen=${onOpen} />`}
    ${list.length===0 && html`<small>${t(query?"made.none":"made.empty")}</small>`}
    ${list.map(page=>html`<${Card} page=${page} key=${page.id} onOpen=${onOpen} />`)}
  </div>`;
}
