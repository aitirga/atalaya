import { html, useState } from "../../vendor/preact-htm.js";

const stops = [
  { name: "Parking Ondarreta", address: "Plaza Julio Caro Baroja, 1–2 · 24 h", query: "Parking Ondarreta, Plaza Julio Caro Baroja", x: 43, y: 112 },
  { name: "Bentaberri", address: "Ascensor frente al polideportivo", query: "Polideportivo Benta Berri", x: 82, y: 158 },
  { name: "Kontxa-Zentroa", address: "Ascensor en la calle Easo", query: "Estación Kontxa-Zentroa, calle Easo", x: 263, y: 87 },
  { name: "Amara", address: "Salida a la calle Autonomía", query: "Estación Amara Euskotren, calle Autonomía", x: 277, y: 164 },
];

const plan = [
  ["Aparcar en el Antiguo", "10–15 min", "Dejad el coche en Ondarreta y caminad al polideportivo de Benta Berri. Enfrente está el ascensor del Topo."],
  ["Bentaberri → Amara", "10–15 min", "Buscad dirección Pasaia o Hendaia. Pasaréis por Kontxa-Zentroa y bajaréis en Amara. Son dos paradas, unos 5 min en tren."],
  ["Paseo hasta La Concha", "25–30 min", "Salid por Autonomía y pasad por la plaza Easo y el Buen Pastor. Bajad hasta la bahía y volved a entrar en Kontxa-Zentroa por Easo."],
  ["Kontxa-Zentroa → Bentaberri", "15–20 min", "Coged el Topo hacia Añorga o Lasarte-Oria. Bajad en la primera parada y volved andando al parking."],
];

function TopoMap() {
  const [selected, select] = useState(0);
  const stop = stops[selected];
  const destination = encodeURIComponent(stop.query + ", Donostia, España");
  const mode = selected === 0 ? "driving" : "walking";
  return html`<section class="topo-map" aria-label="Mapa orientativo de Donostia">
    <svg viewBox="0 0 360 210" role="group" aria-label="Selecciona un punto para llegar">
      <defs>
        <pattern id="topo-blocks" width="21" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(-18)">
          <rect width="21" height="16" fill="#fbf8ee"/>
          <rect x="1" y="1" width="18" height="13" rx="3" fill="#e9e5d9"/>
        </pattern>
      </defs>
      <rect width="360" height="210" fill="url(#topo-blocks)"/>
      <path d="M0 64L97 73Q158 154 208 140L246 210H0Z M176 0Q192 42 233 27L256 0Z" fill="#badfbd"/>
      <path d="M0 0H198Q215 16 214 31C255 63 195 131 122 90L109 78Q32 92 0 52Z" fill="#8ad9e4"/>
      <path d="M20 66Q62 87 108 78M124 92C198 130 248 62 218 35" fill="none" stroke="#efcf83" stroke-width="6"/>
      <path d="M292 -6C357 63 297 90 348 151Q371 181 329 220" fill="none" stroke="#8ad9e4" stroke-width="12"/>
      <path d="M92 27Q99 11 124 18Q137 30 112 37L97 35Z" fill="#7fb698"/>
      <text x="114" y="62" fill="#16586b" font-size="12" font-style="italic">La Concha</text>
      <path d="M43 112L82 158M277 164L295 131L266 113L237 79L263 87" fill="none" stroke="#a44418" stroke-linecap="round" stroke-dasharray="2 6" stroke-width="3"/>
      <path d="M82 158C167 152 183 87 263 87L277 164" fill="none" stroke="#fff" stroke-width="10"/>
      <path d="M82 158C167 152 183 87 263 87L277 164" fill="none" stroke="#1554b8" stroke-width="5"/>
      ${stops.map(({ x, y, name }, i) => html`<g transform=${"translate(" + x + " " + y + ")"} role="button" tabindex="0"
        aria-label=${name} aria-pressed=${selected === i} onClick=${() => select(i)}
        onKeyDown=${(event) => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(i); }
        }}>
        <circle r="23" fill="transparent"/>
        ${selected === i && html`<circle r="17" fill="#1554b8" fill-opacity=".2" stroke="#1554b8"/>`}
        <circle r=${i ? 7 : 12} fill=${i ? "#fff" : "#1554b8"} stroke="#1554b8" stroke-width="4"/>
        ${!i && html`<text fill="white" text-anchor="middle" y="5" font-weight="800" font-size="15">P</text>`}
        <text x=${i ? 0 : 21} y=${[5, 32, -23, 31][i]} text-anchor=${i ? "middle" : "start"}
          font-size="14" font-weight="750" fill="#102c50" stroke="#fff" stroke-width="4" paint-order="stroke">${i ? name : "Ondarreta"}</text>
      </g>`)}
    </svg>
    <div class="topo-key"><span>Topo</span><span>A pie</span>Plano orientativo</div>
    <div class="topo-go">
      <div aria-live="polite"><b>${stop.name}</b><small>${stop.address}</small></div>
      <a target="_blank" rel="noopener noreferrer" href=${"https://www.google.com/maps/dir/?api=1&destination=" + destination + "&travelmode=" + mode}>${selected ? "Ir a pie" : "Ir en coche"} ↗</a>
    </div>
  </section>`;
}

export function TopoView() {
  return html`<article class="topo-trip">
    <header><h1>El nuevo Topo</h1><b>60–80 min</b></header>
    <${TopoMap} />
    <ol>${plan.map(([title, time, detail]) => html`<li>
      <div><b>${title}</b><small>${time}</small></div>
      <p>${detail}</p>
    </li>`)}</ol>
    <footer>
      <a href="https://www.euskotren.eus/es/tren" target="_blank" rel="noopener noreferrer">Horarios ↗</a>
      <a href="https://parkingondarreta.com/como-llegar/" target="_blank" rel="noopener noreferrer">Parking ↗</a>
      <a href="https://www.topo.eus/es" target="_blank" rel="noopener noreferrer">El Topo ↗</a>
    </footer>
  </article>`;
}
