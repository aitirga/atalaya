import { StreetMap } from "./topo-street.js";
import { readPref, writePref } from "../store.js";
import { html, useState } from "../../vendor/preact-htm.js";

const amaraStops = [
  { name: "Parking Plaza Easo", point: [43.313599, -1.982010], address: "Plaza Easo, 8 · Amara · 24 h", query: "Parking Plaza Easo, Plaza Easo 8", x: 310, y: 127 },
  { name: "Bentaberri", point: [43.310021, -2.004926], address: "Ascensor frente al polideportivo", query: "Polideportivo Benta Berri", x: 82, y: 158 },
  { name: "Kontxa-Zentroa", point: [43.317183, -1.984126], address: "Ascensor en la calle Easo", query: "Estación Kontxa-Zentroa, calle Easo", x: 263, y: 87 },
  { name: "Amara", point: [43.311820, -1.982001], address: "Salida a la calle Autonomía", query: "Estación Amara Euskotren, calle Autonomía", x: 277, y: 164 },
];

const amaraPlan = [
  ["Aparcar en Amara", "10–15 min", "Dejad el coche en la plaza Easo. Caminad hasta la calle Autonomía para entrar en la nueva estación de Amara."],
  ["Amara → Bentaberri", "10–15 min", "Coged el Topo hacia Añorga o Lasarte-Oria. Pasad Kontxa-Zentroa y bajad en la segunda parada, Bentaberri."],
  ["Bentaberri → Kontxa-Zentroa", "15–20 min", "Explorad la estación y volved en dirección Pasaia o Hendaia. Bajad en la primera parada y salid a la calle Easo."],
  ["La Concha y vuelta a Amara", "25–30 min", "Acercaos a la bahía y volved por el Buen Pastor hasta la plaza Easo. Si preferís ir en Topo, Amara está a una parada hacia Pasaia o Hendaia."],
];

const ondarretaStops = [
  { name: "Parking Ondarreta", point: [43.30948, -2.00834], address: "Plaza Julio Caro Baroja, 1–2 · 24 h", query: "Parking Ondarreta, Plaza Julio Caro Baroja", x: 43, y: 112 },
  ...amaraStops.slice(1),
];

const ondarretaPlan = [
  ["Aparcar en el Antiguo", "10–15 min", "Dejad el coche en Ondarreta y caminad al polideportivo de Benta Berri. Enfrente está el ascensor del Topo."],
  ["Bentaberri → Amara", "10–15 min", "Buscad dirección Pasaia o Hendaia. Pasaréis por Kontxa-Zentroa y bajaréis en Amara. Son dos paradas, unos 5 min en tren."],
  ["Paseo hasta La Concha", "25–30 min", "Salid por Autonomía y pasad por la plaza Easo y el Buen Pastor. Bajad hasta la bahía y volved a entrar en Kontxa-Zentroa por Easo."],
  ["Kontxa-Zentroa → Bentaberri", "15–20 min", "Coged el Topo hacia Añorga o Lasarte-Oria. Bajad en la primera parada y volved andando al parking."],
];

function TopoMap({ amara }) {
  const stops = amara ? amaraStops : ondarretaStops;
  const [selected, select] = useState(0);
  const stop = stops[selected];
  const [street, showStreet] = useState(() => navigator.onLine);
  const destination = selected ? stop.point.join(",") : encodeURIComponent(stop.query + ", Donostia, España");
  const mode = selected === 0 ? "driving" : "walking";
  return html`<section class="topo-map" aria-label="Mapa orientativo de Donostia">
    <div class="topo-mode">
      <button aria-pressed=${street} onClick=${() => showStreet(true)}>Mapa en vivo</button>
      <button aria-pressed=${!street} onClick=${() => showStreet(false)}>Plano</button>
    </div>
    ${street ? html`<${StreetMap} stops=${stops} selected=${selected} select=${select} />` : html`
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
      <path d=${amara ? "M277 164L310 127L288 108L237 79L263 87" : "M43 112L82 158M277 164L295 131L266 113L237 79L263 87"} fill="none" stroke="#a44418" stroke-linecap="round" stroke-dasharray="2 6" stroke-width="3"/>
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
        <text x=${i || amara ? 0 : 21} y=${[amara ? -21 : 5, 32, -23, 31][i]} text-anchor=${i || amara ? "middle" : "start"}
          font-size="14" font-weight="750" fill="#102c50" stroke="#fff" stroke-width="4" paint-order="stroke">${i ? name : amara ? "Easo" : "Ondarreta"}</text>
      </g>`)}
    </svg>
    <div class="topo-key"><span>Topo</span><span>A pie</span>Plano orientativo</div>`}
    <div class="topo-go">
      <div aria-live="polite"><b>${stop.name}</b><small>${stop.address}</small></div>
      <a target="_blank" rel="noopener noreferrer" href=${"https://www.google.com/maps/dir/?api=1&destination=" + destination + "&travelmode=" + mode}>${selected ? "Ir a pie" : "Ir en coche"} ↗</a>
    </div>
  </section>`;
}

const starts = ["Amara", "Ondarreta"];
export function TopoShortcuts({ href }) {
  return html`<div class="topo-shortcuts">
    ${starts.map(name => html`<a href=${href} onClick=${() => writePref("topo.parking", name)}>Desde ${name}</a>`)}
  </div>`;
}

export function TopoView() {
  const [amara, setAmara] = useState(() => readPref("topo.parking") !== "Ondarreta");
  const plan = amara ? amaraPlan : ondarretaPlan;
  return html`<article class="topo-trip">
    <header><h1>El nuevo Topo</h1><b>60–80 min</b></header>
    <div class="topo-start" role="group" aria-label="Dónde aparcar">
      <b>Salida</b>
      ${starts.map(name => html`<button type="button" class="btn small"
        aria-pressed=${amara === (name === "Amara")} onClick=${() => {
          writePref("topo.parking", name);
          setAmara(name === "Amara");
        }}>${name}</button>`)}
    </div>
    <${TopoMap} amara=${amara} key=${String(amara)} />
    <ol>${plan.map(([title, time, detail]) => html`<li>
      <div><b>${title}</b><small>${time}</small></div>
      <p>${detail}</p>
    </li>`)}</ol>
    <footer>
      <a href="https://www.euskotren.eus/es/tren" target="_blank" rel="noopener noreferrer">Horarios ↗</a>
      <a href=${amara ? "https://www.telpark.com/es/ciudades/donostia-san-sebastian/parking-plaza-easo/" : "https://parkingondarreta.com/como-llegar/"} target="_blank" rel="noopener noreferrer">Parking ↗</a>
      <a href="https://www.topo.eus/es" target="_blank" rel="noopener noreferrer">El Topo ↗</a>
    </footer>
  </article>`;
}
