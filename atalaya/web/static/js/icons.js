// A small stroke icon set, drawn on a 24px grid.

import { html } from "../vendor/preact-htm.js";

const CLOUD = "M7 17h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.6 1.5A3.5 3.5 0 0 0 7 17z";
const CLOUD_HIGH = "M7 15h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.6 1.5A3.5 3.5 0 0 0 7 15z";

const PATHS = {
  tower: ["M8 21 9.5 10h5L16 21", "M7 10h10", "M9 10V7l3-2 3 2v3", "M5 21h14", "M3.5 6.5l2 1", "M20.5 6.5l-2 1", "M12 2v1"],
  home: ["M4 11l8-7 8 7", "M6 10v9h12v-9"],
  thermo: ["M12 4a2 2 0 0 0-2 2v8.5a4 4 0 1 0 4 0V6a2 2 0 0 0-2-2z"],
  bulb: ["M9.5 18h5", "M10.5 21h3", "M8.5 14.5a6 6 0 1 1 7 0c-.6.5-1 1.2-1 2v.5h-5v-.5c0-.8-.4-1.5-1-2z"],
  blinds: ["M4 4h16", "M6 4v16h12V4", "M6 9h12", "M6 14h12"],
  bolt: ["M13 3 5 14h6l-1 7 8-11h-6z"],
  grid: ["M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z"],
  server: ["M4 5h16v6H4z", "M4 13h16v6H4z", "M7.5 8h.01", "M7.5 16h.01"],
  sun: ["M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", "M12 2v2", "M12 20v2", "M4.9 4.9l1.4 1.4", "M17.7 17.7l1.4 1.4", "M2 12h2", "M20 12h2", "M4.9 19.1l1.4-1.4", "M17.7 6.3l1.4-1.4"],
  moon: ["M20 14.5A8 8 0 0 1 9.5 4a7 7 0 1 0 10.5 10.5z"],
  cloud: [CLOUD],
  partly: ["M12 3v1.5", "M5.6 5.6l1 1", "M3 12h1.5", "M18.4 5.6l-1 1", "M8.5 9.2a4 4 0 0 1 7 .3", "M9 20h8a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6 1.2A3 3 0 0 0 9 20z"],
  rain: [CLOUD_HIGH, "M9 18l-1 3", "M13 18l-1 3", "M17 18l-1 3"],
  snow: [CLOUD_HIGH, "M9 19h.01", "M13 19h.01", "M17 19h.01", "M11 21.5h.01", "M15 21.5h.01"],
  storm: [CLOUD_HIGH, "M12.5 15l-2 3h3l-2 3"],
  fog: ["M4 9h16", "M4 13h16", "M6 17h12"],
  wind: ["M3 9h11a2.5 2.5 0 1 0-2.5-2.5", "M3 14h15a2.5 2.5 0 1 1-2.5 2.5"],
  x: ["M6 6l12 12", "M18 6 6 18"],
  chevron: ["M9 6l6 6-6 6"],
  plus: ["M12 5v14", "M5 12h14"],
  minus: ["M5 12h14"],
  up: ["M6 15l6-6 6 6"],
  down: ["M6 9l6 6 6-6"],
  stop: ["M7 7h10v10H7z"],
  play: ["M8 5v14l11-7z"],
  power: ["M12 3v8", "M6.3 7a8 8 0 1 0 11.4 0"],
  user: ["M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M4 21a8 8 0 0 1 16 0"],
  drop: ["M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"],
  alert: ["M12 4 2.5 20h19z", "M12 10v4", "M12 17h.01"],
  check: ["M5 12.5l4.5 4.5L19 7.5"],
  theme: ["M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18z", "M12 3v18", "M12 7l5.5 5.5", "M12 12l4 4"],
  external: ["M14 4h6v6", "M20 4l-9 9", "M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"],
  plug: ["M9 3v5", "M15 3v5", "M6 8h12v3a6 6 0 0 1-12 0z", "M12 17v4"],
  settings: ["M4 7h10", "M18 7h2", "M16 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4z", "M4 17h2", "M10 17h10", "M8 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"],
  flame: ["M12 3c.6 3 2.2 4.6 3.7 6.2A7 7 0 0 1 17.5 14a5.5 5.5 0 0 1-11 0c0-1.5.6-2.9 1.5-4 .3 1.2 1 2 2 2.4C9.6 9.3 10.3 6 12 3z"],
  snowflake: ["M12 3v18", "M4.2 7.5l15.6 9", "M19.8 7.5l-15.6 9", "M9.5 4.5 12 7l2.5-2.5", "M9.5 19.5 12 17l2.5 2.5"],
  auto: ["M4 12a8 8 0 0 1 13.7-5.7L20 8.5", "M20 4v4.5h-4.5", "M20 12a8 8 0 0 1-13.7 5.7L4 15.5", "M4 20v-4.5h4.5"],
  sparkles: ["M11 4l1.9 4.6L17.5 10.5l-4.6 1.9L11 17l-1.9-4.6L4.5 10.5l4.6-1.9z", "M18.5 15.5v4", "M16.5 17.5h4"],
  globe: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M3 12h18", "M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z"],
  bell: ["M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z", "M10 20.5a2 2 0 0 0 4 0"],
  walk: ["M13 5.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z", "M10 21l2-6 2.5 2.5V21", "M8 12l2.5-4.5 3 1 2 3 2.5 1", "M12 15l-1.5-3.5"],
  pin: ["M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21z", "M12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"],
  battery: ["M4 8h14v8H4z", "M20 11v2", "M7 11v2"],
};

const CONDITIONS = {
  sunny: "sun",
  "clear-night": "moon",
  partlycloudy: "partly",
  cloudy: "cloud",
  rainy: "rain",
  pouring: "rain",
  "snowy-rainy": "snow",
  snowy: "snow",
  hail: "snow",
  lightning: "storm",
  "lightning-rainy": "storm",
  fog: "fog",
  windy: "wind",
  "windy-variant": "wind",
};

export function Icon({ name, ...rest }) {
  const paths = PATHS[name] || PATHS.cloud;
  return html`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" ...${rest}>
    ${paths.map((d) => html`<path d=${d} />`)}
  </svg>`;
}

export const conditionIcon = (condition) => CONDITIONS[condition] || "cloud";
