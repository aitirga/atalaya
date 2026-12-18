// One classic worker per open camera. The MediaPipe WASM glue uses importScripts.
self.exports = {};
const base = new URL("../../../nutrition-model/", self.location.href).href;
let model, analysis, surface, food, side;

async function start(options) {
  ({ food, side } = options);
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

function analyse(bitmap, time) {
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
    return analysis.posture(
      { w: mask.width, h: mask.height, pixels: mask.getAsFloat32Array(), points: result.landmarks[0] },
      side,
    );
  } finally {
    result.close?.();
  }
}

self.onmessage = async ({ data }) => {
  const { bitmap, time } = data;
  try {
    if (!bitmap) return await start(data);
    self.postMessage({ ...analyse(bitmap, time), w: bitmap.width, h: bitmap.height, time });
  } catch (e) {
    console.warn("Nutrition live", e.message);
    self.postMessage({ failed: true });
  } finally {
    bitmap?.close();
  }
};
