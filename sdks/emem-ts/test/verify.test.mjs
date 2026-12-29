// The offline check: the cases of the Python client, from the same file, and
// what only this package can get wrong (its bundle, its key, its fetches).
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { Client, EMEM_DEV_KEY, factIds, selfTest, verifyFacts, verifyReceiptOffline } from "../dist/index.js";
import * as alone from "../dist/verify.js";

const at = (p) => new URL(`../../${p}`, import.meta.url);
const V = JSON.parse(readFileSync(at("emem-py/tests/vectors/verify/cases.json"), "utf8"));
const BYTES = Object.fromEntries(Object.entries(V.signed_bytes).map(([k, b]) => [k, new Uint8Array(Buffer.from(b, "base64"))]));

function responseOf(c) {
  const r = structuredClone(V.responses[c.response]);
  const parent = (path) => path.slice(0, -1).reduce((node, step) => node[step], r);
  for (const path of c.delete ?? []) delete parent(path)[path.at(-1)];
  for (const [path, value] of c.set ?? []) parent(path)[path.at(-1)] = value;
  return r;
}

function bytesOf(c) {
  if (c.bytes === "none") return undefined;
  const b = { ...BYTES };
  for (const cid of c.bytes?.drop ?? []) delete b[cid];
  for (const cid of c.bytes?.flip ?? []) {
    b[cid] = Uint8Array.from(b[cid]);
    b[cid][b[cid].length - 1] ^= 1;
  }
  if (c.bytes?.swap) b[c.bytes.swap[0]] = BYTES[c.bytes.swap[1]];
  return b;
}

for (const c of V.cases) {
  test(`case: ${c.name}`, () => {
    const r = responseOf(c);
    const options = { expectedKey: c.expected_key };
    const v = verifyFacts(r, bytesOf(c), options);
    assert.equal(v.state, c.facts_state, v.why);
    assert.equal(v.ok, c.facts_state === "facts_verified");
    assert.equal(v.valuesChecked, v.ok && c.response !== "node_absence");
    if (c.receipt_state) {
      const w = verifyReceiptOffline(r.receipt, options);
      assert.equal(w.state, c.receipt_state, w.why);
      assert.equal(w.ok, w.state === "verified");
      assert.equal(w.valuesChecked, false);
    }
  });
}

test("a changed value names both numbers; a Map and a function give bytes too", () => {
  const r = structuredClone(V.responses.recall);
  const i = r.facts.findIndex((f) => f.current && f.band === "indices.ndvi");
  const was = r.facts[i].value;
  assert.ok(verifyFacts(r, new Map(Object.entries(BYTES))).ok);
  assert.ok(verifyFacts(r, (cid) => BYTES[cid]).ok);
  assert.equal(verifyFacts(r, () => { throw new Error("no disk"); }).state, "missing_bytes");
  r.facts[i].value = 9999;
  const bad = verifyFacts(r, BYTES).facts.filter((f) => !f.ok);
  assert.deepEqual(bad.map((f) => [f.where, f.differs]), [[`facts[${i}]`, { value: { printed: 9999, signed: was } }]]);
  assert.equal(bad[0].signed.value, was);
});

test("a receipt check does not read as a value check", () => {
  const v = verifyReceiptOffline(V.responses.recall.receipt);
  assert.ok(v.ok && v.why.includes("NOT checked") && v.notChecked.some((x) => x.includes("values")));
});

test("a foreign key is refused with the way on", () => {
  const r = V.responses.node_recall;
  for (const { why } of [verifyReceiptOffline(r.receipt), verifyFacts(r, BYTES)]) {
    assert.ok(why.includes(`expectedKey: "${r.receipt.responder_pubkey_b32}"`) && why.includes("responder.pubkey_b32") && why.includes("/.well-known/emem.json"), why);
  }
});

test("nonsense is refused and does not throw", () => {
  let deep = { value: 1, fact_cid: "x" };
  for (let i = 0; i < 50_000; i++) deep = { a: deep };
  for (const bad of [null, undefined, 5, "x", [], {}, { receipt: {} }, { receipt: null, facts: [1] }, { receipt: V.responses.recall.receipt, b: deep }]) {
    assert.equal(verifyFacts(bad, BYTES).ok, false);
    assert.equal(verifyReceiptOffline(bad).ok, false);
  }
  assert.deepEqual(factIds(null), []);
});

test("a field named __proto__ cannot hide a value", () => {
  const r = JSON.parse(JSON.stringify(V.responses.recall).replace(/"value":0\.0689[0-9]*/, '"value":0.9,"__proto__":{"value":0.06899841017488076}'));
  assert.equal(verifyFacts(r, BYTES).state, "mismatch");
});

test("the client gets the bytes itself, from the open route, without the key", async () => {
  const seen = [];
  const node = (held) => async (url, init) => {
    seen.push([new URL(url).pathname, init.headers.accept, init.headers.authorization]);
    const b = held[new URL(url).pathname.split("/").at(-1)];
    return b ? new Response(b, { headers: { "content-type": "application/cbor" } }) : new Response("{}", { status: 404 });
  };
  const r = structuredClone(V.responses.recall);
  const em = new Client({ baseUrl: "https://emem.dev", apiKey: "emk" + "_t", fetch: node(BYTES) });
  assert.ok((await em.verifyFacts(r)).ok);
  assert.equal(seen.length, new Set(r.facts.map((f) => f.fact_cid)).size);
  assert.ok(seen.every(([, accept, auth]) => accept === "application/cbor" && auth === undefined));
  r.facts[0].value = 9999;
  assert.equal((await em.verifyFacts(r)).state, "mismatch");
  const empty = new Client({ baseUrl: "https://emem.dev", apiKey: "", fetch: node({}) });
  assert.equal((await empty.verifyFacts(V.responses.recall)).state, "missing_bytes");
});

test("the check imports alone, and its self-test holds", () => {
  assert.ok(selfTest() && alone.verifyFacts === verifyFacts);
});

test("the key and the bundle are the ones used elsewhere in the repository", { skip: !existsSync(at("../web/emem-verify-core.js")) }, () => {
  assert.ok(readFileSync(at("emem-py/src/ememdev/verify.py"), "utf8").includes(`EMEM_DEV_KEY = "${EMEM_DEV_KEY}"`));
  const web = readFileSync(at("../web/emem-verify-core.js"), "utf8");
  const body = web.slice(web.indexOf("(()=>{"), web.indexOf("globalThis.ememCrypto={"));
  assert.ok(body.length > 20_000 && readFileSync(new URL("../src/vendor/noble.ts", import.meta.url), "utf8").includes(body));
});
