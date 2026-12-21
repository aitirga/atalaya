// One classic worker per open camera. The MediaPipe WASM glue uses importScripts.
self.exports = {};
const base = new URL("../../../nutrition-model/", self.location.href).href;
let model, analysis, surface, food, mirror, hints = {}, nextMirror = 0;

async function start(options) {
  food = options.food;
  if (!food && typeof OffscreenCanvas !== "undefined") mirror = await import("./mirror.js");
  analysis = await import("./live-analysis.js");
  importScripts(base + "vision_bundle.js");
  const { FilesetResolver, PoseLandmarker, ObjectDetector } = self.exports;
  const files = await FilesetResolver.forVisionTasks(base.slice(0, -1));
  const setup = {
    runningMode: "VIDEO",
    baseOptions: { modelAssetPath: base + (food ? "objects.tflite" : "pose-lite.task"), delegate: "CPU" },
  };
  model = food
    ? await ObjectDetector.createFromOptions(files, { ...setup, scoreThreshold: 0.32, maxResults: 8 })
    : await PoseLandmarker.createFromOptions(files, { ...setup, numPoses: 1, outputSegmentationMasks: true });
  self.postMessage({ started: true });
}

function analyse(bitmap, time, step, side) {
  const result = model.detectForVideo(bitmap, time);
  try {
    if (food) {
      if (!surface || surface.width !== bitmap.width || surface.height !== bitmap.height) {
        surface = new OffscreenCanvas(bitmap.width, bitmap.height);
      }
      const ctx = surface.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(bitmap, 0, 0);
      return analysis.mealGuide(ctx.getImageData(0, 0, surface.width, surface.height), result.detections, side);
    }
    const mask = result.segmentationMasks?.[0];
    if (!mask || !result.landmarks[0]) return { shapes: {}, hint: "Encuadra de hombros a cadera" };
    const pose = { w: mask.width, h: mask.height, pixels: mask.getAsFloat32Array(), points: result.landmarks[0], world: result.worldLandmarks?.[0] };
    const guidance = analysis.posture(pose, side || step >= 3, step >= 3);
    if (mirror && time >= nextMirror) {
      nextMirror = time + 470;
      try {
        surface ||= new OffscreenCanvas(1,1);
        hints = mirror.mirrorHints(bitmap, pose.points, surface, pose);
      } catch {
        mirror = null;
        hints = {};
      }
    }
    Object.assign(guidance.shapes, hints);
    return guidance;
  } finally {
    result.close?.();
  }
}

self.onmessage = async ({ data }) => {
  const { bitmap, time } = data;
  try {
    if (!bitmap) return await start(data);
    self.postMessage({ ...analyse(bitmap, time, data.step, data.side), side: data.side, step: data.step, w: bitmap.width, h: bitmap.height, time });
  } catch (e) {
    console.warn("Nutrition live", e.message);
    self.postMessage({ failed: true });
  } finally {
    bitmap?.close();
  }
};
