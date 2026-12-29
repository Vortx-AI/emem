// Time, waits and refusals, and the current reading.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { test } from "node:test";

import { Client, currentFact, EmemError, EmemHTTPError, EmemRateLimitError, EmemTimeoutError } from "../dist/index.js";

function client(answers, options = {}) {
  const seen = [];
  const fetch = async (url, init) => {
    seen.push([new URL(url).pathname, init]);
    const a = answers[Math.min(seen.length, answers.length) - 1];
    if (a instanceof Error) throw a;
    return a();
  };
  return { em: new Client({ baseUrl: "https://emem.dev", apiKey: "", fetch, ...options }), seen };
}
const reply = (status, headers = {}, body = "{}") => () => new Response(body, { status, headers: { "content-type": "application/json", ...headers } });
const thrown = (p) => p.then(() => assert.fail("it did not throw"), (e) => e);

test("a reply that stalls half way is a named error, over a real connection", async () => {
  const server = createServer((_, res) => {
    res.writeHead(200, { "content-type": "application/json", "content-length": "100" });
    res.write('{"a":');
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  try {
    const em = new Client({ baseUrl: `http://127.0.0.1:${server.address().port}`, apiKey: "", timeoutMs: 200 });
    const began = Date.now();
    const e = await thrown(em.recall({ cell: "c" }));
    assert.ok(e instanceof EmemTimeoutError && e instanceof EmemError);
    assert.equal(e.name, "EmemTimeoutError");
    assert.match(e.message, /v1\/recall in 0.2 s/);
    assert.ok(Date.now() - began < 2000);
  } finally {
    server.closeAllConnections();
    server.close();
  }
});

test("a fetch that ignores the signal still ends", async () => {
  const em = new Client({ baseUrl: "https://emem.dev", apiKey: "", timeoutMs: 50, fetch: () => new Promise(() => {}) });
  assert.ok((await thrown(em.recall({ cell: "c" }))) instanceof EmemTimeoutError);
});

test("a read is sent again after the wait the server names", async () => {
  const { em, seen } = client([reply(429, { "retry-after": "0.05" }), reply(503, {}, '{"retry_after_s":0.05}'), reply(200, {}, '{"ok":1}')]);
  const began = Date.now();
  assert.deepEqual(await em.recall({ cell: "c" }), { ok: 1 });
  assert.equal(seen.length, 3);
  assert.ok(Date.now() - began >= 90);
});

test("a read stops after two more tries and carries retryAfter", async () => {
  const { em, seen } = client([reply(429, { "retry-after": "0" }, '{"code":"rate_limited"}')]);
  const e = await thrown(em.recall({ cell: "c" }));
  assert.ok(e instanceof EmemRateLimitError && e instanceof EmemHTTPError);
  assert.deepEqual([seen.length, e.status, e.retryAfter, e.body], [3, 429, 0, { code: "rate_limited" }]);
});

test("a long wait is the caller's to decide, and retries can be off", async () => {
  const long = client([reply(429, { "retry-after": "3600" })]);
  assert.equal((await thrown(long.em.recall({ cell: "c" }))).retryAfter, 3600);
  const off = client([reply(429)], { maxRetries: 0 });
  assert.equal((await thrown(off.em.recall({ cell: "c" }))).retryAfter, undefined);
  assert.deepEqual([long.seen.length, off.seen.length], [1, 1]);
  const dated = client([reply(429, { "retry-after": new Date(Date.now() + 60_000).toUTCString() })]);
  const wait = (await thrown(dated.em.recall({ cell: "c" }))).retryAfter;
  assert.ok(wait > 50 && wait <= 60);
});

test("a write is never sent twice, and other refusals are not repeated", async () => {
  const write = client([reply(429, { "retry-after": "0" })]);
  assert.equal((await thrown(write.em.backfill({ cell: "c", band: "b" }))).retryAfter, 0);
  const cut = client([new TypeError("fetch failed")]);
  assert.ok((await thrown(cut.em.backfill({ cell: "c", band: "b" }))) instanceof TypeError);
  assert.deepEqual([write.seen.length, cut.seen.length], [1, 1]);
  for (const status of [400, 404, 500, 504]) {
    const { em, seen } = client([reply(status)]);
    assert.equal((await thrown(em.recall({ cell: "c" }))).status, status);
    assert.equal(seen.length, 1);
  }
});

test("a read is sent again when no connection was made", async () => {
  const { em, seen } = client([new TypeError("fetch failed"), reply(200, {}, "1")]);
  assert.equal(await em.health(), 1);
  assert.equal(seen.length, 2);
});

test("a refusal whose body is not the JSON it claims keeps its status", async () => {
  const e = await thrown(client([reply(500, {}, "<html>")]).em.recall({ cell: "c" }));
  assert.deepEqual([e.status, e.body], [500, "<html>"]);
});

test("intent is typed, and q goes out as description", async () => {
  const { em, seen } = client([reply(200)]);
  await em.intent({ q: "how green is it?", place: "Ludhiana" });
  assert.deepEqual(JSON.parse(seen[0][1].body), { type: "ask", description: "how green is it?", place: "Ludhiana" });
});

test("currentFact is not the first one", () => {
  const old = { band: "b", tslot: 1, value: 1, fact_cid: "o", signed_at: "2026-01-01T00:00:00Z" };
  const recent = { band: "b", tslot: 9, value: 9, fact_cid: "n", signed_at: "2026-02-01T00:00:00Z" };
  const facts = [old, recent, { band: "z", tslot: 99, value: 0, current: true }];
  assert.equal(currentFact({ facts }, "b"), recent);
  assert.equal(currentFact({ facts, current_by_band: { b: "o" } }, "b"), old);
  assert.equal(currentFact({ facts, current_by_band: { b: "n" }, answer_by_band: { b: { fact_cid: "o" } } }, "b"), old);
  assert.equal(currentFact({ facts, answer_by_band: { b: { text: "an unknown form" } } }, "b"), recent);
  assert.equal(currentFact({ facts: [{ ...old, current: true }, recent] }, "b").value, 1);
  assert.equal(currentFact({ facts: [{ ...recent, tslot: 0 }, { ...old, tslot: 0 }] }, "b").value, 9);
  assert.equal(currentFact({ facts }, "none"), undefined);
  assert.equal(currentFact(null, "b"), undefined);
});

test("a base URL with a path keeps it, and its key", async () => {
  const { em, seen } = client([reply(200)], { baseUrl: "https://gateway.example/emem/", apiKey: "k" });
  await em.recall({ cell: "c" });
  assert.equal(seen[0][0], "/emem/v1/recall");
  assert.equal(new Headers(seen[0][1].headers).get("authorization"), "Bearer k");
});
