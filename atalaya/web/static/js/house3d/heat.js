// The temperature map's colours: cold blue, fresh green, comfortable sand, warm orange, hot red.
// Kept apart from three.js so the page can draw the legend without loading the model.

const STOPS = [
  [16, [0x4f, 0x8d, 0xff]],
  [19, [0x6f, 0xd0, 0xc6]],
  [21.5, [0xe9, 0xe2, 0xa6]],
  [24, [0xff, 0xb0, 0x67]],
  [27, [0xff, 0x5f, 0x4f]],
];

const hex = (rgb) => `#${rgb.map((value) => Math.round(value).toString(16).padStart(2, "0")).join("")}`;

/** The colour of a temperature on the map, as #rrggbb. */
export function heatHex(degrees) {
  if (!(degrees > STOPS[0][0])) return hex(STOPS[0][1]);
  for (let i = 1; i < STOPS.length; i++) {
    const [at, to] = STOPS[i];
    if (degrees <= at) {
      const [from, start] = STOPS[i - 1];
      const share = (degrees - from) / (at - from);
      return hex(start.map((value, index) => value + (to[index] - value) * share));
    }
  }
  return hex(STOPS.at(-1)[1]);
}

/** A CSS gradient from one temperature to another, for the legend. */
export function heatGradient(low, high) {
  const steps = 6;
  const colours = Array.from({ length: steps + 1 }, (_, i) => heatHex(low + ((high - low) * i) / steps));
  return `linear-gradient(90deg, ${colours.join(", ")})`;
}
