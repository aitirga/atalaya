// The native gallery may remove EXIF. File modification time, the current
// location and the journal day are all unsafe substitutes for the original.
const metadata = new WeakMap();

export function timestamp(canvas) {
  metadata.set(canvas, { source: "camera", taken: new Date().toISOString() });
}

export function infoFor(canvas) {
  return metadata.get(canvas) || { source: "file" };
}

export async function readPhotoInfo(canvas, file) {
  const info = { source: "file" };
  metadata.set(canvas, info);
  try {
    const { parse } = await import("../../vendor/exifr/lite.js");
    const exif = await parse(file, { reviveValues: false, gps: true });
    const date = exif?.DateTimeOriginal?.match?.(/^(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)$/);
    if (date) {
      const offset = /^[+-]\d\d:\d\d$/.test(exif.OffsetTimeOriginal) ? exif.OffsetTimeOriginal : "";
      info.taken = date[1] + "-" + date[2] + "-" + date[3] + "T" + date[4] + offset;
    }
    if (Number.isFinite(exif?.latitude) && Number.isFinite(exif?.longitude)) {
      info.latitude = exif.latitude;
      info.longitude = exif.longitude;
    }
  } catch {
    // Metadata is optional. A supported photo must still be usable.
  }
}

export function when(value) {
  if (!value) return "";
  const [day, clock] = value.split("T");
  return (
    day.split("-").reverse().join("/") +
    " · " +
    clock.slice(0, 5) +
    (clock.length > 8 ? " UTC" + clock.slice(8) : "")
  );
}
