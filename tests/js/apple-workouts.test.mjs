import test from "node:test";
import assert from "node:assert/strict";
import { readWorkouts } from "../../atalaya/web/static/js/nutrition/apple-workouts.js";

const head = '<Workout workoutActivityType="HKWorkoutActivityTypeCycling" duration="1200" durationUnit="s" ' +
  'startDate="2026-01-03 00:11:12 +0100" endDate="2026-01-03 00:41:12 +0100" totalEnergyBurned="999"';
const xml = head + '><MetadataEntry key="private" value="hidden"/><WorkoutRoute/>' +
  '<WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" sum="418.4" unit="kJ"/></Workout>';

test("stream Apple workouts across boundaries and keep active energy only", async () => {
  const bytes = new TextEncoder().encode('<HealthData><Record/>' + xml + xml + '</HealthData>');
  const stream = () => new ReadableStream({
    start(c) {
      for (let i = 0; i < bytes.length; i += 5) c.enqueue(bytes.slice(i, i + 5));
      c.close();
    },
  });
  const result = await readWorkouts({ name: "export.xml", stream });
  assert.deepEqual(result, [{ start: Date.parse("2026-01-02T23:11:12Z"), name: "Ciclismo", minutes: 20, kcal: 100 }]);
});

test("omit total calories, skip invalid sessions, reject broken ZIP, support cancellation", async () => {
  const file = Object.assign(new Blob([head + "/><Workout/>" + head.replace("2026", "invalid") + "/>"]), { name: "export.xml" });
  const result = await readWorkouts(file);
  assert.equal(result.length, 1);
  assert.equal(result[0].kcal, undefined);
  await assert.rejects(readWorkouts(file, undefined, AbortSignal.abort()), {name: "AbortError"});
  await assert.rejects(readWorkouts(Object.assign(file, { name: "export.zip" })), /ZIP/);
});
