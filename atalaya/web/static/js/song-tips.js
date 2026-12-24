// What others' chords say of a song's own, one line at a time (songs/beside.py): each tip has the lines it is about,
// { s, l, edits: [{ at, name, old? }] }, where `old` is the chord it would be instead of.

import { closed, echo, opened } from "../songbook/model.js";

/** A line with what a tip says of it; the chords that are new in it are `fresh`. */
export function editedLine(line, edits) {
  const end = line.text.length;
  const over = (at) => Math.min(at, end); // the line may be here without its «(bis)»
  const chords = line.chords.map((chord) => {
    const edit = edits.find((one) => one.old && over(one.at) === over(chord.at) && one.old === chord.name);
    if (!edit) return chord;
    const { doubt, alt, ...sure } = chord;
    return { ...sure, name: edit.name, fresh: true };
  });
  for (const { at, name, old } of edits) {
    if (old || (at < end && chords.some((chord) => chord.at === at))) continue;
    const after = chords.findIndex((chord) => chord.at > over(at));
    chords.splice(after < 0 ? chords.length : after, 0, { at: over(at), name, fresh: true });
  }
  return { ...line, chords };
}

const lineAt = (song, { s, l }) => song.sections[s]?.lines[l];

/** Whether a tip still says something of the song, which may have been changed since. */
export const stands = (song, tip) =>
  tip.lines.some((one) => {
    const line = lineAt(song, one);
    return !!line && one.edits.every(({ at, old }) => (old ? line.chords.some((chord) => chord.at === at && chord.name === old) : at <= line.text.length)) && editedLine(line, one.edits).chords.some((chord) => chord.fresh);
  });

/** The song with what a tip says, in every line it is about. What a «(bis)» sings again changes too, unless it has
 * chords of its own. */
export function takeTip(song, tip) {
  let full = opened(song);
  for (const s of new Set(tip.lines.map((one) => one.s))) {
    let l = -1; // the lines as they are kept, without the ones sung again
    const lines = full.sections[s].lines.map((line) => {
      if (line.again) return line;
      l += 1;
      const one = tip.lines.find((other) => other.s === s && other.l === l);
      return one ? { ...line, chords: editedLine(line, one.edits).chords.map(({ fresh, ...chord }) => chord) } : line;
    });
    full = echo(full, { ...full, sections: full.sections.map((section, i) => (i === s ? { ...section, lines } : section)) }, s);
  }
  return closed(full);
}

/** What a tip is about, in a few words. */
export function tipName(tip, song) {
  if (tip.kind === "fill") {
    const parts = new Set(tip.lines.map((one) => one.s)).size;
    const verses = [...new Set(tip.lines.map((one) => one.s))].every((s) => song.sections[s]?.kind === "verse");
    return parts === 1 ? `${verses ? "Una estrofa" : "Una parte"} sin acordes` : `${parts} ${verses ? "estrofas" : "partes"} sin acordes`;
  }
  const { edits } = tip.lines[0];
  if (tip.kind === "swap") return edits.length === 1 ? "Otro acorde aquí" : "Otros acordes aquí";
  return edits.length === 1 ? "Falta un acorde" : `Faltan ${edits.length} acordes`;
}

/** Those that look like a mistake or something missing, and those that look done on purpose. */
export const splitTips = (tips) => [tips.filter((tip) => !tip.yours), tips.filter((tip) => tip.yours)];
