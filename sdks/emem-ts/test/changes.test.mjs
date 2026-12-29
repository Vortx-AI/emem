// The offline check against changes nobody chose. The changes and the stored
// verdicts are those of sdks/emem-py/tests/test_verify_changes.py, which says
// how they are made: the two clients must agree on every one.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { verifyFacts } from "../dist/index.js";

const read = (f) => JSON.parse(readFileSync(new URL(`../../emem-py/tests/vectors/verify/${f}`, import.meta.url), "utf8"));
const V = read("cases.json");
const STORED = read("changes.json");
const BYTES = Object.fromEntries(Object.entries(V.signed_bytes).map(([k, b]) => [k, new Uint8Array(Buffer.from(b, "base64"))]));
const ANSWERS = ["recall", "node_recall", "node_polygon", "node_absence", "node_token", "node_ask"];
const SAYS = ["value", "unit", "band", "cell", "tslot", "signed_at", "fact_cid", "observed_at", "memory_token"];
const LETTERS = { facts_verified: "v", mismatch: "m", not_in_receipt: "n", malformed: "x", signature_rejected: "s", foreign_key: "f" };

const leaves = (node, path = []) =>
  typeof node === "object" && node !== null
    ? Object.entries(node).flatMap(([k, v]) => leaves(v, [...path, Array.isArray(node) ? Number(k) : k]))
    : [[path, node]];
const other = (old) =>
  typeof old === "boolean" ? !old : typeof old === "string" ? [...old].slice(0, -1).join("") : old === null ? null : old + 1;

test("the stored verdicts of 400 changed answers, and no changed fact passes", () => {
  let state = STORED.seed;
  const pick = (n) => (state = (state * 48271) % 2147483647) % n;
  const key = V.responses.node_recall.receipt.responder_pubkey_b32;
  let letters = "";
  while (letters.length < STORED.states.length) {
    const name = ANSWERS[pick(ANSWERS.length)];
    const r = structuredClone(V.responses[name]);
    const all = leaves(r);
    const said = all.filter(([p]) => SAYS.includes(p.at(-1)));
    const among = pick(10) < 7 ? said : all;
    const [path, old] = among[pick(among.length)];
    const now = [null, 9999, true, "", "x", [], {}, "2026-01-01", other(old), other(old)][pick(10)];
    if (now === old) continue;
    path.slice(0, -1).reduce((n, s) => n[s], r)[path.at(-1)] = now;
    const v = verifyFacts(r, BYTES, { expectedKey: name === "recall" ? undefined : key });
    const inAFact = ["facts", "merged_facts"].includes(path.at(-3)) && typeof path.at(-2) === "number";
    if (inAFact && SAYS.slice(0, 6).includes(path.at(-1)) && (now !== null || path.at(-1) === "value")) {
      assert.equal(v.ok, false, `${path.join(".")}: ${old} became ${JSON.stringify(now)} and passed`);
    }
    letters += LETTERS[v.state] ?? "e";
  }
  assert.equal(letters, STORED.states);
});
