// The piano leads the band: its tempo, bar by bar, and the part it is in. Only with the keys themselves: by the
// microphone the band would be heard too, and would follow itself.

import { useEffect, useRef } from "../vendor/preact-htm.js";
import { Conductor } from "./songs-conductor.js";
import { findBar } from "./songs-cues.js";

/** `band` is what useBand gives, `links` where each part of the arrangement is in the sheet, and `loop` the bars chosen
 * to practise, which are not left. Tells whether the piano leads, and `heard`: the bar it is in, { id, section, bar },
 * while the band is not playing. */
export function useLead({ ear, band, links, plan, loop = null }) {
  const conductor = useRef(null);
  conductor.current ??= new Conductor();
  const leads = ear?.source === "midi";
  useEffect(() => (leads ? ear.onStrike((hit) => conductor.current.strike(hit)) : undefined), [leads]);
  band.leader.current = leads ? (bar, usual) => conductor.current.next(bar, usual) : null;
  const playing = band.playing && !band.cursor?.count;
  const at = band.cursor?.section, bar = band.cursor?.number;
  const apart = useRef({}); // since which bar the band is not where the piano is
  useEffect(() => {
    const { section, since } = apart.current;
    apart.current = { section: ear?.section, since: null };
    if (!leads || !playing || ear.section === null || band.repeat || at == null) return;
    if (!links?.[at] || links[at].cue.section === ear.section) return;
    // The piano has gone somewhere else: with it. The band has gone on by itself: a bar of grace, and back.
    if (section === ear.section && since === null) { apart.current.since = bar; return; }
    const there = findBar(links, at, ear.section, ear.line ?? 0);
    if (!there || band.jump(there.section, there.bar) || loop?.partial || loop?.step) return;
    band.setScope("here"); // it was going round a part that is not the one being played
    band.play(null, { id: plan.parts[there.section].id, bar: there.bar }, true);
  }, [leads, playing, ear?.section, bar]);
  const there = leads && !band.playing && ear.section !== null && links && plan ? findBar(links, 0, ear.section, ear.line ?? 0) : null;
  return { leads, heard: there && { ...there, id: plan.parts[there.section].id } };
}
