// The account key: sent to the client's own node, never to another origin,
// and a refusal that says where keys are made. Runs on the built dist/
// with node's own test runner: `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { inspect } from "node:util";

import { Client, EmemAuthError, EmemHTTPError, KEYS_URL } from "../dist/index.js";
import { isOpen, wantsKey } from "../dist/auth.js";

// Fixtures, built from parts so that no key-shaped literal sits in the tree.
const GOOD = "emk" + "_test_good_0123456789";
const BAD = "emk" + "_test_revoked_0123456789";
const SIGN_IN = {
  error: "sign_in_required",
  code: "sign_in_required",
  message: "This call reads emem's memory, and on this node that needs an emem account.",
  api_keys: "https://emem.dev/account/connect#keys",
};

// A fake node: /v1/recall and /v1/bands need the good key, the rest answer.
function fakeFetch() {
  const seen = [];
  const fetch = async (url, init) => {
    const u = new URL(url);
    const auth = init.headers.authorization ?? init.headers.Authorization ?? null;
    seen.push([init.method, `${u.host}${u.pathname}`, auth]);
    const gated = ["/v1/recall", "/v1/bands"].includes(u.pathname);
    const ok = !gated || auth === `Bearer ${GOOD}`;
    return new Response(JSON.stringify(ok ? { ok: true } : SIGN_IN), {
      status: ok ? 200 : 401,
      headers: { "content-type": "application/json" },
    });
  };
  return { fetch, seen };
}

test("the key goes to the base host", async () => {
  const f = fakeFetch();
  const c = new Client({ baseUrl: "https://emem.dev", apiKey: GOOD, fetch: f.fetch });
  assert.deepEqual(await c.recall({ cell: "defi.zb592.nUkO.zEzE" }), { ok: true });
  assert.deepEqual(f.seen, [["POST", "emem.dev/v1/recall", `Bearer ${GOOD}`]]);
});

test("the key comes from EMEM_API_KEY, and an empty apiKey sends none", async () => {
  const before = process.env.EMEM_API_KEY;
  process.env.EMEM_API_KEY = ` ${GOOD} `;
  try {
    const f = fakeFetch();
    await new Client({ fetch: f.fetch, baseUrl: "https://emem.dev" }).recall({ cell: "x" });
    await assert.rejects(new Client({ fetch: f.fetch, baseUrl: "https://emem.dev", apiKey: "" }).recall({ cell: "x" }), EmemAuthError);
    assert.deepEqual(f.seen.map((s) => s[2]), [`Bearer ${GOOD}`, null]);
  } finally {
    if (before === undefined) delete process.env.EMEM_API_KEY;
    else process.env.EMEM_API_KEY = before;
  }
});

test("an open route gets no key; one that asks anyway is sent again with it", async () => {
  const f = fakeFetch();
  const c = new Client({ baseUrl: "https://emem.dev", apiKey: GOOD, fetch: f.fetch });
  await c.discover();
  assert.deepEqual(await c.bands(), { ok: true });
  assert.deepEqual(f.seen, [
    ["GET", "emem.dev/v1/discover", null],
    ["GET", "emem.dev/v1/bands", null],
    ["GET", "emem.dev/v1/bands", `Bearer ${GOOD}`],
  ]);
});

test("the key never goes to another host", async () => {
  const f = fakeFetch();
  const c = new Client({ baseUrl: "https://emem.dev", apiKey: GOOD, fetch: f.fetch });
  // A path that looks like a host stays a path of the base host.
  await c["request"]("POST", "//other.example/v1/recall", { body: {} });
  assert.deepEqual(f.seen.map((s) => s[1]), ["emem.dev//other.example/v1/recall"]);
  assert.equal(wantsKey("https://other.example/v1/recall", "https://emem.dev", "POST"), false);
});

test("a missing key throws EmemAuthError naming where keys are made", async () => {
  const f = fakeFetch();
  const c = new Client({ baseUrl: "https://emem.dev", apiKey: "", fetch: f.fetch });
  const err = await c.recall({ cell: "x" }).then(() => null, (e) => e);
  assert.ok(err instanceof EmemAuthError && err instanceof EmemHTTPError);
  assert.equal(err.status, 401);
  assert.equal(err.keySent, false);
  assert.match(err.message, /https:\/\/emem\.dev\/account\/connect#keys/);
  assert.match(err.message, /EMEM_API_KEY/);
});

test("a refused key throws without printing it", async () => {
  const f = fakeFetch();
  const c = new Client({ baseUrl: "https://emem.dev", apiKey: BAD, fetch: f.fetch });
  const err = await c.recall({ cell: "x" }).then(() => null, (e) => e);
  assert.ok(err instanceof EmemAuthError);
  assert.equal(err.keySent, true);
  assert.ok(err.message.includes(KEYS_URL));
  assert.ok(!err.message.includes(BAD) && !JSON.stringify(err).includes(BAD));
  assert.ok(!JSON.stringify(c).includes(BAD) && !inspect(c, { showHidden: true }).includes(BAD));
});

test("another error stays an EmemHTTPError", async () => {
  const fetch = async () => new Response(JSON.stringify({ code: "not_found" }), { status: 404, headers: { "content-type": "application/json" } });
  const err = await new Client({ baseUrl: "https://emem.dev", apiKey: GOOD, fetch }).recall({ cell: "x" }).then(() => null, (e) => e);
  assert.ok(err instanceof EmemHTTPError && !(err instanceof EmemAuthError));
});

test("wantsKey", () => {
  const cases = [
    ["https://emem.dev/v1/recall", "https://emem.dev", "POST", true],
    ["https://emem.dev:443/v1/recall", "https://emem.dev/", "POST", true],
    ["https://emem.dev/mcp", "https://emem.dev", "POST", true],
    ["https://emem.dev/v1/log/sth", "https://emem.dev", "GET", false],
    ["https://emem.dev/v1/facts/abc", "https://emem.dev", "GET", false],
    ["https://emem.dev/v1/verify_receipt", "https://emem.dev", "POST", false],
    ["https://emem.dev/rlvr/e/ep1/mcp", "https://emem.dev", "POST", false],
    ["https://example.com/v1/recall", "https://emem.dev", "POST", false],
    ["https://www.emem.dev/v1/recall", "https://emem.dev", "POST", false],
    ["http://emem.dev/v1/recall", "https://emem.dev", "POST", false],
    ["https://emem.dev:8443/v1/recall", "https://emem.dev", "POST", false],
    ["https://node.example/emem/v1/recall", "https://node.example/emem", "POST", true],
    ["https://node.example/other/v1/recall", "https://node.example/emem", "POST", false],
  ];
  for (const [url, base, method, want] of cases) {
    assert.equal(wantsKey(url, base, method), want, `${method} ${url} from ${base}`);
  }
  assert.equal(isOpen("/v1/facts", "GET"), false);
  assert.equal(isOpen("/v1/schemas/Fact", "HEAD"), true);
});
