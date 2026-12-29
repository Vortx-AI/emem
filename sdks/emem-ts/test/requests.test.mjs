// Does the server take what each client method sends? The requests are held
// against the OpenAPI document of a node, cut to its requests by
// sdks/emem-py/tests/test_openapi_requests.py. A field the server does not
// know is dropped there without a word.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { Client, EmemError, READ_POSTS } from "../dist/index.js";

const SPEC = JSON.parse(readFileSync(new URL("../../emem-py/tests/vectors/openapi-requests.json", import.meta.url), "utf8"));
const BOX = { min_lat: 30.8, min_lng: 75.8, max_lat: 30.805, max_lng: 75.805 };
const LIST = [75.8, 30.8, 75.805, 30.805];
const SQUARE = { type: "Polygon", coordinates: [[[75.8, 30.8], [75.805, 30.8], [75.805, 30.805], [75.8, 30.8]]] };
const cell = "defi.zb55f.zaced.tehE";
const cid = "e".repeat(52);
const point = { lat: 30.9, lng: 75.85 };
const days = { start_date: "2026-06-01", end_date: "2026-06-30" };

const CALLS = [
  ["locate", { place: "Mount Fuji" }], ["locate", point],
  ["recall", { cell, bands: ["indices.ndvi"], tslot: 20804 }],
  ["recallMany", { cells: [cell], bands: ["indices.ndvi"] }],
  ["recallPolygon", { place: "Ludhiana", bands: ["b"], max_cells: 4, cells_per_sqkm: 1, drill_on_water: false }],
  ["recallPolygon", { polygon_bbox: BOX }], ["recallPolygon", { polygon_bbox: LIST }], ["recallPolygon", { polygon_geojson: SQUARE }],
  ["findSimilar", { key: cell, k: 5, band: "geotessera", mode: "cosine" }],
  ["compare", { a: cell, b: cell, family: "indices" }],
  ["compareBands", { cell, a: "a", b: "b", tslot_a: 1, tslot_b: 2, predicate: { kind: "abs_diff_le", threshold: 0.1 } }],
  ["trajectory", { cell, band: "indices.ndvi", window: [1, 2] }],
  ["diff", { cell, band: "indices.ndvi", tslot_a: 1, tslot_b: 2 }],
  ["queryRegion", { geometry: cell, bands: ["b"], agg: "mean" }], ["queryRegion", { bbox: BOX, max_cells: 9 }], ["queryRegion", { bbox: LIST }],
  ["verify", { cell, claim: { band: "indices.ndvi", op: "gt", value: 0.1, tslot: 1 }, mode: "fast" }],
  ["ask", { q: "how high?", place: "Mount Fuji", cell, ...point, include_image: true, verbose: true }],
  ["fetch", { cid }], ["fetch", { cell, band: "b", tslot: 1 }],
  ["backfill", { cell, band: "b", start_unix: 1, end_unix: 2, max_facts: 3 }],
  ["intent", { q: "how green is it?", place: "Ludhiana", cell }],
  ["intent", { type: "did_change", cell, band: "b", window: [1, 2] }],
  ["intent", { type: "area_over_time", bbox: LIST, index: "ndvi", ...days }],
  ["heatSolve", { cell, hours_ahead: 3, diffusivity_m2_per_s: 1e-6 }],
  ["waveSolve", { coastal_cell: cell, offshore_height_m: 2, period_s: 8, n_offshore_cells: 4 }],
  ["jepaPredict", { cell, band: "b", lookback_months: 6, forecast_horizon_months: 1 }],
  ["fieldSeries", { ...days, index: "ndvi", bbox: BOX, max_scenes: 5, min_support_px: 4, season: true }],
  ["fieldSeries", { ...days, bbox: LIST }], ["fieldSeries", { ...days, geometry: SQUARE }],
  ["fieldSeries", { ...days, fields: [{ id: "a", geometry: SQUARE }] }],
  ["fieldSeries", { ...days, fields: [{ id: "a", geometry: SQUARE }], form: "short", looks: 6 }],
  ["fieldBoundaries", { place: "Ludhiana", max_features: 5, min_area_m2: 100, clean: true, regularize: true }],
  ["fieldBoundaries", { polygon_bbox: BOX }], ["fieldBoundaries", { polygon_bbox: LIST }],
  ["memoryToken", { cell, fact_cid: cid }],
  ["resolve", `emem:fact:${cell}:${cid}`], ["memoryTokenResolve", `emem:fact:${cell}:${cid}`],
  ["factByCid", cid], ["factBytes", cid], ["algorithms", "flood_risk@2"],
  ...["ndvi", "elevation", "air", "lst", "soil", "water", "forest", "weather"].flatMap((m) => [[m, point], [m, { place: "Mount Fuji" }]]),
  ...["bands", "algorithms", "sources", "schema", "manifests", "topics", "gridInfo", "coverageMatrix", "agentCard", "discover", "openapi", "health"].map((m) => [m]),
];
// Fields the server reads and its document leaves out, seen in its request types.
const UNDOCUMENTED = new Set(["/v1/field_series season"]);

const is = {
  object: (v) => typeof v === "object" && v !== null && !Array.isArray(v), array: Array.isArray,
  string: (v) => typeof v === "string", integer: Number.isInteger, number: (v) => typeof v === "number", boolean: (v) => typeof v === "boolean",
};
function faults(v, s, at = "body") {
  const want = s.type === undefined ? [] : [s.type].flat();
  if (want.length > 0 && !want.some((w) => is[w]?.(v))) return [`${at} is not ${want.join("/")}`];
  const out = [];
  if (s.enum && !s.enum.includes(v)) out.push(`${at} is ${v}, not one of ${s.enum}`);
  if (is.object(v)) {
    for (const k of s.required ?? []) if (!(k in v)) out.push(`${at}.${k} is missing`);
    for (const k of Object.keys(v)) {
      if (s.properties?.[k]) out.push(...faults(v[k], s.properties[k], `${at}.${k}`));
      else if (s.properties && Object.keys(s.properties).length > 0) out.push(`${at}.${k} is not a field of this route`);
    }
  }
  if (Array.isArray(v)) {
    if (v.length < (s.minItems ?? 0) || v.length > (s.maxItems ?? Infinity)) out.push(`${at} has ${v.length} items`);
    v.forEach((x, i) => out.push(...faults(x, s.items ?? {}, `${at}[${i}]`)));
  }
  for (const k of ["anyOf", "oneOf"]) {
    if (s[k]?.every((x) => faults(v, { ...x, properties: {} }, at).length > 0)) out.push(`${at} fits none of ${k}`);
  }
  return out;
}

const matches = (pattern, path) => new RegExp(`^${pattern.replace(/\{[^}]+\}/g, "[^/]+")}$`).test(path);

for (const [method, ...args] of CALLS) {
  test(`${method}(${JSON.stringify(args[0]) ?? ""})`.slice(0, 90), async () => {
    const seen = [];
    const fetch = async (url, init) => (seen.push([new URL(url), init]), new Response("{}", { headers: { "content-type": "application/json" } }));
    await new Client({ baseUrl: "https://test.invalid", apiKey: "", fetch })[method](...args);
    assert.equal(seen.length, 1);
    const [url, init] = seen[0];
    if (url.pathname === "/openapi.json") return; // it does not list itself
    const path = SPEC.paths[url.pathname] ? url.pathname : Object.keys(SPEC.paths).find((p) => p.includes("{") && matches(p, url.pathname));
    const route = SPEC.paths[path]?.[init.method];
    assert.ok(route, `${init.method} ${url.pathname} is not documented`);
    assert.deepEqual([...url.searchParams.keys()].filter((k) => !route.query.includes(k)), []);
    if (init.method === "POST") {
      const body = Object.fromEntries(Object.entries(JSON.parse(init.body)).filter(([k]) => !UNDOCUMENTED.has(`${path} ${k}`)));
      assert.deepEqual(faults(body, route.body), []);
    }
  });
}

test("every method is called above", () => {
  const several = ["verifyFacts"]; // sends factBytes, once a fact
  const inner = ["constructor", "request", "exchange", "send", "post", "get", "boring"];
  const all = Object.getOwnPropertyNames(Client.prototype).filter((m) => !inner.includes(m) && !several.includes(m));
  assert.deepEqual(all.filter((m) => !CALLS.some(([c]) => c === m)), []);
});

test("the checker finds the old faults, and each repeated POST is a documented route", () => {
  const post = (p) => SPEC.paths[p].POST.body;
  assert.ok(faults({ polygon_bbox: LIST }, post("/v1/field_boundaries")).length > 0);
  assert.ok(faults({ q: "how green is it?" }, post("/v1/intent")).length > 0);
  assert.deepEqual([...READ_POSTS].filter((p) => !SPEC.paths[p]?.POST), []);
});

test("a box that cannot be is refused before it is sent", async () => {
  const c = new Client({ baseUrl: "https://test.invalid", apiKey: "", fetch: () => assert.fail("it was sent") });
  const cases = [
    [[30.8, 75.805, 30.805, 75.8], /min_lat 75.805 is not below max_lat 75.8/], [[75.805, 30.8, 75.8, 30.805], /min_lng 75.805 is not below/],
    [[12.9, 100.2, 13, 100.3], /min_lat is 100.2/], [[75.8, 30.8, 75.805], /got 3 numbers/], [[NaN, 30.8, 75.9, 30.9], /min_lng is NaN/],
    [["75.8", 30.8, 75.9, 30.9], /min_lng is 75.8, which is not a number/], [{ min_lat: 1 }, /longitude first/], [{ ...BOX, zoom: 3 }, /longitude first/], ["75.8,30.8", /longitude first/],
  ];
  for (const [box, says] of cases) {
    for (const call of [() => c.fieldBoundaries({ polygon_bbox: box }), () => c.recallPolygon({ polygon_bbox: box }), () => c.fieldSeries({ ...days, bbox: box }), () => c.queryRegion({ bbox: box })]) {
      await assert.rejects(call(), (e) => e instanceof EmemError && says.test(e.message));
    }
  }
});
