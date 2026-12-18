import test from "node:test";
import assert from "node:assert/strict";
import { delivery, exportTemplate, receiptState } from "../../atalaya/web/static/js/nutrition/health-export.js";

const endpoint = "https://casa.example/api/nutrition/apple";

test("the two iPhone templates start disabled and never embed the key, cookies or profile", () => {
  for (const feed of ["metrics", "workouts"]) {
    const link = exportTemplate(endpoint, feed);
    assert.ok(link.startsWith("com.HealthExport://automation?"));
    assert.doesNotMatch(link, /Bearer|Authorization|person|headers|[+ ]/i);
    const params = new URL(link).searchParams;
    assert.equal(params.get("url"), endpoint);
    assert.equal(params.get("enabled"), "false");
    assert.equal(params.get("period"), "none");
    assert.equal(params.get("format"), "json");
    assert.equal(params.get("exportversion"), "v2");
    assert.equal(params.get("syncinterval"), "hours");
    assert.equal(params.get("syncquantity"), "1");
    assert.equal(params.get("batchrequests"), "false");
  }
  for (const bad of [
    endpoint + "?key=example",
    endpoint + "#token",
    "http://casa.example/api/nutrition/apple",
    "https://user:pass@casa.example/api/nutrition/apple",
    "file:///tmp/x",
    "",
  ]) {
    assert.equal(exportTemplate(bad, "metrics"), null);
  }
  assert.equal(exportTemplate(endpoint, "other"), null);
});

test("Health Auto Export needs exact metric names, ordered options, daily summary and no routes", () => {
  const link = exportTemplate(endpoint, "metrics");
  assert.ok(link.indexOf("datatype=") < link.indexOf("metrics="));
  assert.ok(link.indexOf("format=") < link.indexOf("aggregatedata="));
  assert.match(link, /Weight%20%26%20Body%20Mass/);
  const metrics = new URL(link).searchParams;
  assert.equal(metrics.get("datatype"), "healthMetrics");
  assert.equal(metrics.get("metrics"), "Active Energy,Basal Energy Burned,Weight & Body Mass");
  assert.equal(metrics.get("aggregatedata"), "true");
  assert.equal(metrics.get("interval"), "days");
  const workouts = new URL(exportTemplate(endpoint, "workouts")).searchParams;
  assert.equal(workouts.get("datatype"), "workouts");
  assert.equal(workouts.get("includeroutes"), "false");
  assert.equal(workouts.get("includeworkoutmetadata"), "false");
  for (const k of ["metrics", "aggregatedata", "interval"]) assert.equal(workouts.has(k), false);
});

test("setup distinguishes waiting, partial deliveries, rest, empty health data and stale receipts", () => {
  const now = Date.parse("2026-12-17T10:00:00Z");
  const one = { received: "2026-12-17T11:00:00+01:00", count: 1 };
  const blank = { ...one, count: 0 };
  const all = { metrics: one, workouts: one, active: one, resting: one };
  assert.equal(receiptState(undefined, now).text, "Pendiente");
  assert.match(delivery({}, now), /ningún envío/);
  assert.match(delivery({ metrics: one }, now), /Falta probar el envío de entrenamientos/);
  assert.match(delivery({ workouts: one }, now), /Falta probar el envío de métricas/);
  assert.match(delivery({ ...all, workouts: blank }, now), /descansaste/);
  assert.match(delivery({ ...all, metrics: blank }, now), /vacías/);
  assert.match(delivery({ ...all, resting: null }, now), /energías/);
  assert.match(delivery(all, now), /Han llegado los dos/);
  assert.match(delivery(all, now + 49 * 3600000), /48 h/);
});
