// Classic worker: MediaPipe loads its matching Emscripten glue via importScripts.
self.exports = {};
const base = new URL("../../../nutrition-model/", self.location.href).href;
let model;
self.onmessage = async ({ data: bitmap }) => {
  try {
    if (!model) {
      importScripts(base + "vision_bundle.js");
      const { FilesetResolver, PoseLandmarker } = self.exports;
      model = await PoseLandmarker.createFromOptions(await FilesetResolver.forVisionTasks(base.slice(0, -1)), {
        baseOptions: { modelAssetPath: base + "pose.task", delegate: "CPU" },
        runningMode: "IMAGE",
        numPoses: 2,
        outputSegmentationMasks: true,
      });
    }
    const result = model.detect(bitmap);
    try {
      if (result.landmarks.length !== 1 || !result.segmentationMasks?.length) {
        self.postMessage({ error: "Encuadra a una sola persona con los hombros y la cadera visibles." });
        return;
      }
      const m = result.segmentationMasks[0];
      const pixels = m.getAsFloat32Array().slice();
      self.postMessage(
        { points: result.landmarks[0], world: result.worldLandmarks[0], w: m.width, h: m.height, pixels },
        [pixels.buffer],
      );
    } finally {
      result.close();
    }
  } catch (err) {
    console.warn("Pose Landmarker", err.message);
    self.postMessage({
      error: "No se pudo iniciar el modelo local. Comprueba el navegador y la instalación de Nutrition.",
    });
  } finally {
    bitmap.close();
  }
};
