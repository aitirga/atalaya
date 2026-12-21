// Fit the plate rim exactly as the camera does (plate.js), on raw RGBA frames from stdin.
// Input: one JSON object per line {name, width, height, rgba: base64}. Output: {name, rim} per line.
import { createInterface } from "node:readline";
import { contrast, fitRim } from "../../atalaya/web/static/js/nutrition/plate.js";

for await (const line of createInterface({ input: process.stdin })) {
  if (!line.trim()) continue;
  const { name, width, height, rgba } = JSON.parse(line);
  const frame = { data: new Uint8ClampedArray(Buffer.from(rgba, "base64")), width, height };
  const rim = fitRim(frame);
  if (rim && rim.ry / rim.rx >= 0.82) rim.contrast = contrast(frame, rim);
  console.log(JSON.stringify({ name, rim }));
}
