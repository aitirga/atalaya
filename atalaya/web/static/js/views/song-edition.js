// Private rehearsal drafts. Editing is immediate on this device. "Guardar" is the only
// operation that changes the arrangement in the house, and it checks its own revision.
import { useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { fromSheet, patternFor, TRACKS } from "../songs-arrangement.js";
import { readPref, writePref } from "../store.js";
import { songsApi } from "./songs.js";

// A saved edition can still be reopened from the score if the device loses Wi-Fi mid-session.
// Edited drafts also survive a closed tab. Avoid a permanent second copy of the whole library.
const recent = new Map();
function remember(id, response) {
  recent.delete(id);
  recent.set(id, response);
  if (recent.size > 8) recent.delete(recent.keys().next().value);
}

function draftOf(key) {
  try {
    const draft = JSON.parse(readPref(key));
    const { meter, parts, bpm } = draft.plan;
    const size = patternFor(meter).rows[0].length;
    if (Number.isInteger(draft.rev) && Number.isInteger(bpm) && parts.length && parts.every((part) =>
      Array.isArray(part.bars) && part.bars.length && part.bars.every(Array.isArray) &&
      part.rows.length === 7 && part.rows.every((row) => row.length === size && /^[012]+$/.test(row)) &&
      part.levels.length === TRACKS.length && part.on.length === TRACKS.length)) return draft;
  } catch { /* No draft or an old format. */ }
  return null;
}

export function useEdition(id, song, rhythm) {
  const key = `songs.rehearsal.${id}`, path = `/${id}/arrangement`;
  const [view, draw] = useState({ status: "loading" });
  const doc = useRef({ past: [], future: [], stamp: 0, mounted: true }).current;
  const show = () => {
    if (!doc.mounted) return;
    draw({
      plan: doc.plan, selected: doc.selected, ai: doc.ai, status: doc.status, info: doc.info,
      canUndo: !!doc.past.length, canRedo: !!doc.future.length, conflict: !!doc.conflict,
      error: doc.error, unsaved: doc.unsaved, saving: doc.saving,
    });
  };
  const keep = () => {
    doc.unsaved = doc.plan !== doc.saved;
    const value = doc.unsaved ? JSON.stringify({ plan: doc.plan, rev: doc.rev }) : null;
    writePref(key, value);
    doc.status = !value ? "Guardado" : readPref(key) === value ? "Borrador en este dispositivo" : "Sin guardar en este dispositivo";
    show();
  };
  const load = async () => {
    doc.status = "loading";
    doc.error = "";
    show();
    const draft = draftOf(key);
    let response;
    try {
      response = await songsApi(path);
      remember(id, response);
    } catch (error) {
      if (error.status && error.status < 500) {
        doc.error = error.message;
        doc.status = "failed";
        show();
        return;
      }
    }
    if (!doc.mounted) return;
    doc.ai = !!response?.ai;
    const available = response || recent.get(id);
    doc.rev = draft?.rev ?? available?.rev ?? 0;
    doc.saved = available?.arrangement;
    const same = draft && JSON.stringify(draft.plan) === JSON.stringify(doc.saved);
    if (draft && !same) {
      doc.plan = draft.plan;
      if (response && draft.rev !== response.rev) doc.conflict = response;
      doc.status = "Borrador en este dispositivo";
    } else if (doc.saved) {
      doc.rev = available.rev;
      doc.plan = doc.saved;
      doc.status = response ? "Guardado" : "Guardado · Sin conexión";
      if (same) writePref(key, null);
    } else {
      const first = fromSheet(song, rhythm);
      doc.plan = first.plan;
      doc.info = first;
      doc.status = response ? "Sin guardar" : "Sin conexión · Desde la hoja";
    }
    doc.selected = doc.plan.parts[0].id;
    doc.unsaved = doc.plan !== doc.saved;
    show();
  };
  useEffect(() => {
    load();
    const reconnect = async () => {
      if (!doc.plan || doc.saving || doc.conflict) return;
      const revision = doc.rev;
      try {
        const response = await songsApi(path);
        if (!doc.mounted || doc.rev !== revision || doc.saving) return;
        remember(id, response);
        doc.ai = response.ai;
        doc.error = "";
        if (response.rev !== revision) doc.conflict = response;
        else if (!doc.unsaved) doc.status = "Guardado";
        show();
      } catch { /* Continue rehearsing with the local edition until the next successful request. */ }
    };
    addEventListener("online", reconnect);
    return () => { doc.mounted = false; removeEventListener("online", reconnect); };
  }, []);
  const select = (ident) => { doc.selected = ident; show(); };
  const snapshot = () => ({ plan: doc.plan, selected: doc.selected });
  const take = ({ plan, selected }) => {
    doc.plan = plan;
    doc.selected = selected;
    doc.error = "";
    doc.info = null;
    keep();
  };
  const change = (plan, selected = doc.selected, stroke = null) => {
    if (plan === doc.plan) return;
    if (!stroke || stroke !== doc.stroke || Date.now() - doc.stamp > 950) {
      doc.past = [...doc.past.slice(-79), snapshot()];
    }
    doc.stamp = Date.now();
    doc.stroke = stroke;
    doc.future = [];
    take({ plan, selected });
  };
  const step = (from, to) => {
    if (!doc[from].length) return;
    doc[to].push(snapshot());
    doc.stroke = null;
    take(doc[from].pop());
  };
  const save = async () => {
    if (doc.saving || doc.conflict) return;
    const sent = doc.plan, before = readPref(key);
    doc.saving = true;
    doc.error = "";
    show();
    try {
      const saved = await songsApi(path, "PUT", { rev: doc.rev, arrangement: sent });
      remember(id, saved);
      if (!doc.mounted) {
        if (before && before === readPref(key)) writePref(key, null);
        return;
      }
      doc.rev = saved.rev;
      doc.saved = sent;
      doc.info = null;
      keep();
    } catch (error) {
      if (error.answer?.stale) doc.conflict = error.answer;
      else doc.error = error.status ? error.message : "Sin conexión. Vuelve a pulsar Guardar cuando recuperes la red.";
    } finally {
      doc.saving = false;
      show();
    }
  };
  const resolve = (mine) => {
    const { rev, arrangement } = doc.conflict;
    doc.rev = rev;
    doc.saved = arrangement;
    doc.conflict = null;
    if (mine) keep(); // a second, explicit Save is required
    else {
      const current = arrangement || fromSheet(song, rhythm).plan;
      change(current, current.parts[0].id);
    }
  };
  return {
    ...view, load, select, change, save, resolve, read: () => doc.plan,
    undo: () => step("past", "future"), redo: () => step("future", "past"),
  };
}
