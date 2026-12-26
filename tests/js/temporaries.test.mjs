import test from "node:test";
import assert from "node:assert/strict";
import { activeTools, toolPath } from "../../atalaya/web/static/js/temporaries.js";

test("temporary pages share one list, preserving order until the exclusive local end", () => {
  const end = "2026-12-29T00:00:00+01:00";
  const trip = { id: "trip", start: "2026-12-26T00:00:00+01:00", end };
  const book = { id: "book", end };
  const tools = [trip, book, { id: "broken" }];
  assert.deepEqual(activeTools(tools, Date.parse(trip.start) - 1), [book]);
  assert.deepEqual(activeTools(tools, Date.parse(trip.start)), [trip, book]);
  assert.deepEqual(activeTools(tools, Date.parse("2026-12-28T23:00:00Z")), []);
  assert.equal(toolPath(), "temporal");
  assert.equal(toolPath(trip.id), "temporal/trip");
});
