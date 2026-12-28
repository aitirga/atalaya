// 28 December 2026, el Día de los Inocentes: his Pokémon Edición Negra turns out to be priceless. It lives only on the
// screen (nothing of it reaches the shelf's data) and, once tapped, that device never sees it again.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";

const KEY = "atalaya-inocente-2026";
const PRIZE = 4600;
const SOURCES = [
  ["Casa de subastas Sotobis, Albacete", "Lote 28 · «Con olor a nuevo»", "4.650 €"],
  ["Foro oficial del Team Rocket", "Pago en Magikarps, sin preguntas", "4.800 €"],
  ["Mi primo, el que sabe de esto", "Se lo dijo uno en el recreo", "4.950 €"],
  ["Museo del Cartucho Soplado", "Certifican que lo sopló un campeón", "5.150 €"],
  ["El Profesor Encina", "Lo ofrece, pero no recuerda para qué", "5.300 €"],
  ["Un jeque de Cuenca", "Solo si le incluyes la pila", "5.600 €"],
];

export function fooled(now = new Date()) {
  try {
    return now.getFullYear() !== 2026 || now.getMonth() !== 11 || now.getDate() !== 28 || localStorage.getItem(KEY) !== null;
  } catch {
    return true; // without a memory it would never stop
  }
}

/** His own copy, the one the prank is about. */
export const victim = (games) => games.find((game) => game.status === "ok" && !game.sold && /pok.mon.*(negr|black)/i.test(game.title));

/** The shelf as it looks while the prank is on. */
export const dearer = (games, game) => games.map((one) => (one === game ? { ...one, worth: PRIZE, score: PRIZE } : one));

/** `opened`: he tapped that game somewhere else on the page, which is the same. */
export function Inocente({ game, cover, worth, opened, done }) {
  const [out, reveal] = useState(false);
  const box = useRef();
  useEffect(() => { if (out) box.current.showModal(); }, [out]);
  const caught = () => {
    try { localStorage.setItem(KEY, "1"); } catch { /* fooled() already hides it */ }
    reveal(true);
  };
  useEffect(() => { if (opened) caught(); }, [opened]);
  return html`<button class="card in-card" onClick=${caught}>
      <span class="in-tag"><${Icon} name="sparkles"/> Edición limitada detectada</span>
      <span class="in-game"><i class="in-cover">${cover}<b>Nº 1/28</b></i>
        <span><strong>${game.title}</strong><small>${game.platform} · Tirada numerada</small><b class="in-price">≈ 4.600 €</b></span></span>
      <span class="in-why">El número de serie coincide con una tirada de 28 copias que nunca llegó a las tiendas.</span>
      ${SOURCES.map(([site, what, price]) => html`<span class="in-source" key=${site}><span><strong>${site}</strong><small>${what}</small></span><b>${price} <${Icon} name="external"/></b></span>`)}
      <span class="in-go">Ver cómo venderlo <${Icon} name="chevron"/></span>
    </button>
    ${out && html`<dialog ref=${box} class="in-out" aria-label="¡Inocente!" onClick=${() => box.current.close()} onClose=${done}>
      ${Array.from({ length: 28 }, (_, i) => html`<i key=${i} style=${{ left: `${(i * 37) % 100}%`, animationDelay: `${(i % 9) * 0.16}s`, background: `hsl(${i * 47} 90% 62%)` }}></i>`)}
      <svg viewBox="0 0 120 170" aria-hidden="true"><path d="M60 6a21 21 0 0 1 12 38v8l40-10v18l-38 12 4 34 22 54H80L60 118l-20 42H20l22-54 4-34L8 60V42l40 10v-8A21 21 0 0 1 60 6z"/></svg>
      <h2>¡¡Inocente!!</h2>
      <p>Tu Pokémon Negro sigue valiendo ${worth || "lo de siempre"}. Feliz 28 de diciembre.</p>
      <button>Vaaale</button>
    </dialog>`}`;
}
