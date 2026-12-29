// The private library shares its catalogue and stable links with atalaya-publica.
const $ = (selector) => document.querySelector(selector);
const search = $("#q"), group = $("#group"), order = $("#order"), projects = $("#projects");
const dialog = $("dialog"), form = $("form"), commit = $("#commit"), cancel = $("#cancel");
const build = $('meta[name="app-build"]').content;
let items = JSON.parse($("#initial").content.textContent);
let project = "", editing, deleting, saving = false, timer, checking = false, pending = false;
const normalize = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const date = new Intl.DateTimeFormat("es-ES", { dateStyle: "medium", timeStyle: "short" });
const compare = (a, b) => a.localeCompare(b, "es", { numeric: true, sensitivity: "base" });
const size = (n) => {
  const scale = n < 1000 ? 0 : n < 1e6 ? 1 : n < 1e9 ? 2 : 3;
  return (n / 1000 ** scale).toLocaleString("es-ES", { maximumFractionDigits: 1 }) + " " + ["B", "kB", "MB", "GB"][scale];
};

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function notify(text) {
  const status = $('[role="status"]');
  status.textContent = text;
  status.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { status.hidden = true; }, 4000);
}

function row(item) {
  const card = $("#row").content.firstElementChild.cloneNode(true);
  const link = card.querySelector(".open");
  link.href = "/informes/" + item.id + "/";
  const format = card.querySelector(".format");
  format.textContent = format.dataset.type = item.entry.match(/\.([a-z0-9]{1,5})$/i)?.[1].toUpperCase() || "FILE";
  card.querySelector("h3").textContent = item.title;
  card.querySelector(".note").textContent = item.note;
  card.querySelector("small").textContent = [
    item.group, date.format(item.updated * 1000), item.files > 1 && item.files + " archivos", size(item.bytes),
  ].filter(Boolean).join(" · ");
  for (const action of card.querySelectorAll("[data-action]")) {
    action.title = action.getAttribute("aria-label") + " · " + item.title;
    if (action.dataset.action === "download") {
      action.href = "/assets/" + item.id + "/download";
    } else if (action.dataset.action === "copy") {
      action.onclick = async () => {
        try {
          await navigator.clipboard.writeText(item.url);
          notify("Enlace privado copiado");
        } catch { window.prompt("Copia el enlace privado", item.url); }
      };
    } else action.onclick = () => openDialog(item, action.dataset.action === "delete");
  }
  return card;
}

function catalogue() {
  const selected = group.value;
  const groups = [...new Set(items.map((item) => item.group).filter(Boolean))].sort(compare);
  group.replaceChildren(new Option("Todos los grupos", ""), ...groups.map((name) => new Option(name, name)));
  if (groups.includes(selected)) group.value = selected;
  const counts = new Map();
  for (const item of items) counts.set(item.project, 1 + (counts.get(item.project) || 0));
  if (!counts.has(project)) project = "";
  $("#summary").textContent = [
    counts.size + (counts.size === 1 ? " proyecto" : " proyectos"),
    items.length + (items.length === 1 ? " publicación" : " publicaciones"),
    size(items.reduce((total, item) => total + item.bytes, 0)),
  ].join(" · ");
  projects.replaceChildren();
  for (const name of ["", ...[...counts.keys()].sort(compare)]) {
    const button = element("button", name || "Todos");
    button.append(element("span", counts.get(name) || items.length));
    button.dataset.project = name;
    button.onclick = () => { project = name; render(); };
    projects.append(button);
  }
  render();
  const selectedProject = projects.querySelector('[aria-pressed=true]');
  projects.scrollLeft = selectedProject.offsetLeft - projects.offsetLeft;
}

function render() {
  for (const button of projects.children) button.setAttribute("aria-pressed", String(project === button.dataset.project));
  const terms = normalize(search.value.trim()).split(/\s+/);
  const visible = items.filter((item) => {
    if ((project && item.project !== project) || (group.value && item.group !== group.value)) return false;
    const text = normalize([item.title, item.project, item.group, item.note, item.key, item.entry].join(" "));
    return terms.every((term) => text.includes(term));
  });
  if (order.value === "name") visible.sort((a, b) => compare(a.title, b.title));
  if (order.value === "size") visible.sort((a, b) => b.bytes - a.bytes);
  const results = $("#results");
  results.replaceChildren();
  const byProject = new Map();
  for (const item of visible) {
    if (!byProject.has(item.project)) byProject.set(item.project, []);
    byProject.get(item.project).push(item);
  }
  for (const [name, list] of byProject) {
    const section = document.createElement("section");
    const header = element("h2", name);
    header.append(element("span", list.length));
    section.append(header, ...list.map(row));
    results.append(section);
  }
  if (!visible.length) {
    const empty = element("div", items.length ? "No hay resultados con estos filtros." : "Aún no hay publicaciones. Pide a Claude o Codex que suba un archivo a Assets.");
    empty.className = "empty";
    if (items.length) {
      const reset = element("button", "Limpiar filtros");
      reset.onclick = () => { project = group.value = search.value = ""; render(); };
      empty.append(reset);
    }
    results.append(empty);
  }
  history.replaceState({ project, q: search.value, group: group.value, order: order.value }, "");
}

function openDialog(item, remove) {
  editing = item;
  deleting = remove;
  $("#heading").textContent = remove ? "¿Borrar la publicación?" : "Editar publicación";
  $("#context").textContent = remove
    ? item.project + " · " + item.title + ". Se eliminará la copia de Atalaya y el enlace dejará de funcionar. El original local se conserva."
    : item.project + " · " + item.key;
  $("fieldset").hidden = $("fieldset").disabled = remove;
  for (const key of ["title", "group", "note"]) form.elements.namedItem(key).value = item[key];
  commit.classList.toggle("danger", remove);
  commit.textContent = remove ? "Borrar" : "Guardar";
  $('[role="alert"]').textContent = "";
  dialog.showModal();
  if (remove) cancel.focus();
}

cancel.onclick = () => dialog.close();
dialog.oncancel = (e) => { if (saving) e.preventDefault(); };
dialog.onclose = () => refresh();
form.onsubmit = async (e) => {
  e.preventDefault();
  if (saving) return;
  const data = Object.fromEntries(new FormData(form));
  if (!deleting && !data.title.trim()) {
    $('[role="alert"]').textContent = "Escribe un título.";
    return;
  }
  saving = cancel.disabled = commit.disabled = true;
  $("fieldset").disabled = true;
  const headers = { "If-Match": '"' + editing.revision + '"' };
  try {
    const response = await fetch("/api/informes/" + editing.id, deleting
      ? { method: "DELETE", headers }
      : { method: "PATCH", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(data) });
    if ([404, 412].includes(response.status)) {
      $('[role="alert"]').textContent = "La publicación ha cambiado. Cierra para actualizar la lista.";
      return;
    }
    if (!response.ok) throw new Error();
    const result = await response.json();
    items = items.filter((item) => item.id !== editing.id);
    if (!deleting) items.unshift(result.item);
    catalogue();
    dialog.close();
    notify(deleting ? "Publicación borrada" : "Cambios guardados");
  } catch {
    $('[role="alert"]').textContent = "No se pudo confirmar el cambio. Comprueba el acceso y la conexión.";
  } finally {
    $("fieldset").disabled = deleting;
    saving = cancel.disabled = commit.disabled = false;
  }
};

// Recheck the build and catalogue together. A form in progress always wins.
async function refresh() {
  if (document.hidden || dialog.open || saving) return;
  if (checking) { pending = true; return; }
  checking = true;
  try {
    const response = await fetch("/api/informes", { cache: "no-store" });
    if (dialog.open || saving || pending || document.hidden) return;
    if (response.status === 401 || response.status === 403) { location.replace("/assets/"); return; }
    if (!response.ok) return;
    const fresh = await response.json();
    if (dialog.open || saving || pending) return;
    if (fresh.build && fresh.build !== build) { location.reload(); return; }
    if (JSON.stringify(items) !== JSON.stringify(fresh.items)) {
      items = fresh.items;
      catalogue();
    }
  } catch { /* Keep the last visible catalogue while offline. */ }
  finally {
    checking = false;
    if (pending) { pending = false; refresh(); }
  }
}

const state = history.state || {};
project = state.project || "";
search.value = state.q || "";
order.value = state.order || "recent";
if (state.group) group.add(new Option(state.group, state.group));
search.oninput = group.onchange = order.onchange = render;
catalogue();
for (const event of ["pageshow", "online", "focus"]) window.addEventListener(event, refresh);
document.addEventListener("visibilitychange", refresh);
