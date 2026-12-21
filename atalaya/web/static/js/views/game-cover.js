// A Steam game's cover, for the library, the remote and the game played on the Mac.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";

const coverUrl = (pc, appid, wide = false) => `api/pc/${encodeURIComponent(pc.id)}/games/${appid}/cover${wide ? "?wide=1" : ""}`;

/**
 * A game's cover: the tall one Steam shows in its library; failing that its wide header, laid over a
 * blurred copy of itself; failing that its name.
 */
export function Cover({ pc, game, small = false, children = null }) {
  const [step, setStep] = useState(0); // 0: tall, 1: wide, 2: none
  useEffect(() => setStep(0), [pc.id, game.appid]);
  const src = coverUrl(pc, game.appid, step === 1);
  const fail = () => setStep((now) => now + 1);
  return html`<span class=${`tv-show-art steam${step === 1 ? " wide" : ""}${small ? " small" : ""}`}>
    ${step === 1 && html`<img class="game-blur" src=${src} alt="" aria-hidden="true" draggable=${false} />`}
    ${step < 2 ? html`<img key=${step} src=${src} alt="" loading="lazy" draggable=${false} onError=${fail} />` : html`<span class="tv-show-initials" aria-hidden="true">${game.name}</span>`}
    ${children}
  </span>`;
}
