// Stream the XML locally. Only the workout summaries selected in the UI leave
// the browser, never the source archive, routes, notes or health records.
const sports = {
  Running: "Carrera", Walking: "Caminar", Hiking: "Senderismo", Cycling: "Ciclismo",
  Swimming: "Natación", Soccer: "Fútbol", Basketball: "Baloncesto", Tennis: "Tenis",
  PaddleSports: "Deportes de remo", Pickleball: "Pickleball", Badminton: "Bádminton",
  TraditionalStrengthTraining: "Fuerza", FunctionalStrengthTraining: "Fuerza funcional",
  HighIntensityIntervalTraining: "HIIT", CoreTraining: "Core", CrossTraining: "Entrenamiento cruzado",
  Yoga: "Yoga", Pilates: "Pilates", Elliptical: "Elíptica", Rowing: "Remo", Dance: "Baile",
  Climbing: "Escalada", SkatingSports: "Patinaje", Boxing: "Boxeo", MartialArts: "Artes marciales",
  MixedCardio: "Cardio", IndoorCycle: "Ciclismo indoor", StairClimbing: "Escaleras",
  Flexibility: "Flexibilidad", Cooldown: "Vuelta a la calma", Other: "Otro deporte",
};

async function xmlStream(file) {
  if (!/\.zip$/i.test(file.name)) return file.stream();
  // Locate the XML via the central directory (local lengths can be absent).
  const read = async (offset, n) => new DataView(await file.slice(offset, offset + n).arrayBuffer());
  const tail = await read(Math.max(0, file.size - 65557), 65557);
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0 || tail.getUint32(end + 12, true) > 16000000) throw Error("Abre el ZIP y elige el XML de Salud.");
  const dir = await read(tail.getUint32(end + 16, true), tail.getUint32(end + 12, true));
  const decoder = new TextDecoder();
  let selected;
  for (let i = 0; i + 46 <= dir.byteLength && dir.getUint32(i, true) === 0x02014b50;) {
    const n = dir.getUint16(i + 28, true);
    const name = decoder.decode(new Uint8Array(dir.buffer, i + 46, n));
    const size = dir.getUint32(i + 20, true);
    if (/\.xml$/i.test(name) && !/cda|__MACOSX/i.test(name) && size > (selected?.size ?? 0))
      selected = { size, method: dir.getUint16(i + 10, true), offset: dir.getUint32(i + 42, true) };
    i += 46 + n + dir.getUint16(i + 30, true) + dir.getUint16(i + 32, true);
  }
  if (!selected) throw Error("No hay un XML de Salud en este ZIP.");
  const { offset, size, method } = selected;
  const header = await read(offset, 30);
  const start = offset + 30 + header.getUint16(26, true) + header.getUint16(28, true);
  if (header.getUint32(0, true) !== 0x04034b50 || start + size > file.size) throw Error("Archivo incompleto.");
  const stream = file.slice(start, start + size).stream();
  if (method === 0) return stream;
  if (method === 8) {
    try { return stream.pipeThrough(new DecompressionStream("deflate-raw")); } catch { /* use uncompressed XML */ }
  }
  throw Error("Descomprime el ZIP en Archivos y elige el XML de Salud.");
}

const attributes = (tag) => Object.fromEntries([...tag.matchAll(/(\w+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));
const timestamp = (s) => Date.parse(s?.replace(" ", "T").replace(/ ([-+]\d\d)(\d\d)$/, "$1:$2"));
function workout(block) {
  const a = attributes(block.slice(0, block.indexOf(">")));
  const sport = a.workoutActivityType?.replace(/^HKWorkoutActivityType/, "");
  const start = timestamp(a.startDate), end = timestamp(a.endDate);
  const minutes = Number(a.duration) * ({ min: 1, s: 1 / 60, hr: 60 }[a.durationUnit] || 0) || (end - start) / 60000;
  if (!/^[A-Za-z0-9]{1,70}$/.test(sport || "") || !(start > 0 && end > start && minutes > 0 && minutes <= 1440)) return;
  const name = Object.hasOwn(sports, sport) ? sports[sport] : sport.replace(/([a-z])([A-Z])/g, "$1 $2");
  const row = { start, name, minutes: Math.max(0.01, Math.round(minutes * 100) / 100) };
  for (const [tag] of block.matchAll(/<WorkoutStatistics\s[^>]*>/g)) {
    const stat = attributes(tag);
    if (stat.type === "HKQuantityTypeIdentifierActiveEnergyBurned" && Number(stat.sum) >= 0) {
      const kcal = Number(stat.sum) * ({ kcal: 1, kJ: 1 / 4.184 }[stat.unit] ?? NaN);
      if (kcal <= 15000) row.kcal = Math.round(kcal);
    }
  }
  return row;
}

export async function readWorkouts(file, progress = () => {}, signal) {
  const reader = (await xmlStream(file)).getReader();
  const decoder = new TextDecoder(), rows = new Map();
  let buffer = "", bytes = 0, last = 0;
  try {
    while (true) {
      signal?.throwIfAborted();
      const { value, done } = await reader.read();
      if (done) break;
      bytes += value.length;
      if (bytes > 4000000000) throw Error("El XML es demasiado grande.");
      buffer += decoder.decode(value, { stream: true });
      while (true) {
        const start = buffer.search(/<Workout\s/);
        if (start < 0) { buffer = buffer.slice(-10); break; }
        buffer = buffer.slice(start);
        const open = buffer.indexOf(">");
        const close = buffer.indexOf("</Workout>");
        const end = open > 0 && buffer[open - 1] === "/" ? open + 1 : close < 0 ? 0 : close + 10;
        if (!end) break;
        const row = workout(buffer.slice(0, end));
        if (row) rows.set(row.start, row);
        buffer = buffer.slice(end);
      }
      if (buffer.length > 2000000) throw Error("No se reconoce el formato de los entrenamientos.");
      if (bytes - last > 8000000) {
        progress(Math.floor(bytes / 1000000));
        last = bytes;
        await new Promise((resolve) => setTimeout(resolve, 0));
      }
    }
  } finally { await reader.cancel().catch(() => {}); }
  return [...rows.values()].sort((a, b) => b.start - a.start);
}
