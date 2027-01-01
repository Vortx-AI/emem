/**
 * Check a receipt, and the facts printed beside it, in this process.
 *
 * Two checks, and they are not the same:
 *
 * - `verifyReceiptOffline(receipt)` checks the SIGNATURE, by the key you
 *   trust (emem.dev's by default). The signature covers the request id, the
 *   time served, the primitive, the cells and the fact ids. It does not
 *   cover the values printed beside the receipt.
 * - `verifyFacts(response, signedBytes)` checks the VALUES. A fact id is the
 *   blake3 hash of the fact's signed bytes. It hashes the bytes you give and
 *   compares the id, value, unit, band, cell and time with what the response
 *   prints. `Client.verifyFacts(response)` gets the bytes for you.
 *
 * Neither function uses the network or throws: each returns a verdict that
 * says what was checked and what was not. The Python client carries the same
 * checks, and both run the cases in sdks/emem-py/tests/vectors/verify/.
 */

import { blake3, ed25519 } from "./vendor/noble.js";

/**
 * emem.dev's responder key, as https://emem.dev/.well-known/emem.json
 * publishes it (`responder.pubkey_b32`). A receipt names its own signer, and
 * anybody can sign with a fresh key and name it, so a check needs a key that
 * does not come from the receipt.
 */
export const EMEM_DEV_KEY = "777er3yihgifqmv5hmc2wwmyszgddzderzhsx6rex4yoakwomvka";

/** The result of checking a receipt. `ok` is about the signature only. */
export interface Verdict {
  ok: boolean;
  state: string;
  why: string;
  digestHex?: string;
  signerB32?: string;
  preimageVersion?: number;
  checked: readonly string[];
  notChecked: readonly string[];
  /** Always false here: `verifyFacts` checks the printed values. */
  valuesChecked: boolean;
}

/** One printed fact against its signed bytes. */
export interface FactCheck {
  ok: boolean;
  state: string;
  why: string;
  /** Where the response prints it, such as `facts[0]`. */
  where: string;
  factCid?: string;
  compared: readonly string[];
  /** Each field that differs: what is printed, and what was signed. */
  differs?: Record<string, { printed: unknown; signed: unknown }>;
  /** The signed cell, band, tslot, value, unit and signed_at. Use these when a check fails. */
  signed?: Record<string, unknown>;
}

/** The result of checking a whole response: its receipts and its facts. */
export interface FactsVerdict {
  ok: boolean;
  state: string;
  why: string;
  receipts: readonly Verdict[];
  facts: readonly FactCheck[];
  checked: readonly string[];
  notChecked: readonly string[];
  valuesChecked: boolean;
}

export interface VerifyOptions {
  /** The base32 key the receipt must be signed by. Defaults to {@link EMEM_DEV_KEY}. */
  expectedKey?: string | undefined;
}

/** Signed bytes by fact id, or a function that returns them (undefined when it has none). */
export type SignedBytes =
  | ReadonlyMap<string, Uint8Array>
  | Readonly<Record<string, Uint8Array>>
  | ((factCid: string) => Uint8Array | null | undefined);

type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const own = (o: Obj, k: string): unknown => (Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined);
const has = (o: Obj, k: string): boolean => Object.prototype.hasOwnProperty.call(o, k);
const message = (e: unknown): string => (e instanceof Error ? e.message : String(e));

// ── Bytes and base32 ──────────────────────────────────────────────────
const B32 = "abcdefghijklmnopqrstuvwxyz234567";

function b32decode(text: string): Uint8Array {
  const s = text.trim().replace(/=+$/, "").toLowerCase();
  const out: number[] = [];
  let bits = 0;
  let value = 0;
  for (const c of s) {
    const i = B32.indexOf(c);
    if (i < 0) throw new Error("not base32");
    value = ((value << 5) | i) & 0xfff;
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      out.push((value >>> bits) & 0xff);
    }
  }
  return Uint8Array.from(out);
}

function b32(bytes: Uint8Array): string {
  let out = "";
  let bits = 0;
  let value = 0;
  for (const b of bytes) {
    value = ((value << 8) | b) & 0xffff;
    bits += 8;
    while (bits >= 5) {
      bits -= 5;
      out += B32[(value >>> bits) & 31];
    }
  }
  return bits > 0 ? out + B32[(value << (5 - bits)) & 31] : out;
}

const hex = (bytes: Uint8Array): string => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

const sameBytes = (a: ArrayLike<unknown>, b: ArrayLike<unknown>): boolean => {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
};

const isOctet = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 255;

function bytesOf(v: unknown): Uint8Array {
  if (v instanceof Uint8Array) return v;
  if (Array.isArray(v)) {
    // Uint8Array.from would wrap 256 to 0, so a printed octet could differ
    // from the signed one and still pass.
    if (!v.every(isOctet)) throw new Error("a byte array holds something that is not an octet");
    return Uint8Array.from(v);
  }
  if (typeof v === "string") {
    if (v.length % 2 === 0 && /^[0-9a-fA-F]+$/.test(v)) {
      return Uint8Array.from(v.match(/../g) ?? [], (h) => parseInt(h, 16));
    }
    return b32decode(v);
  }
  return new Uint8Array(0);
}

const encoder = new TextEncoder();
function utf8(s: string): Uint8Array {
  // TextEncoder turns a lone surrogate into U+FFFD, so two different texts
  // would hash the same.
  if (/\p{Surrogate}/u.test(s)) throw new Error("text that is not valid Unicode");
  return encoder.encode(s);
}

// ── The preimage ──────────────────────────────────────────────────────
// The rules of emem-attest: CBOR for the digests of small maps and lists,
// and tagged, length-prefixed segments for the whole.
class Out {
  private readonly parts: number[] = [];
  push(...b: number[]): void {
    this.parts.push(...b);
  }
  bytes(b: Uint8Array): void {
    for (const x of b) this.parts.push(x);
  }
  u32le(n: number): void {
    this.push(n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255);
  }
  cborHead(major: number, n: number): void {
    const m = major << 5;
    if (n < 24) this.push(m | n);
    else if (n < 0x100) this.push(m | 24, n);
    else if (n < 0x10000) this.push(m | 25, n >>> 8, n & 255);
    else if (n < 0x100000000) this.push(m | 26, (n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255);
    else {
      this.push(m | 27);
      for (let s = 56n; s >= 0n; s -= 8n) this.push(Number((BigInt(n) >> s) & 255n));
    }
  }
  cborText(s: string): void {
    const b = utf8(s);
    this.cborHead(3, b.length);
    this.bytes(b);
  }
  seg(tag: number, data: Uint8Array | string): void {
    const b = typeof data === "string" ? utf8(data) : data;
    this.push(tag);
    this.u32le(b.length);
    this.bytes(b);
  }
  segList(tag: number, items: readonly string[]): void {
    this.push(tag);
    this.u32le(items.length);
    for (const s of items) {
      const b = utf8(s);
      this.u32le(b.length);
      this.bytes(b);
    }
  }
  done(): Uint8Array {
    return Uint8Array.from(this.parts);
  }
  hash(): string {
    return hex(blake3(this.done()));
  }
}

function start(domain: string): Out {
  const o = new Out();
  o.bytes(encoder.encode("emem.preimage.v1\0"));
  const d = encoder.encode(domain);
  o.u32le(d.length);
  o.bytes(d);
  return o;
}

/** The order of Rust's BTreeMap: by UTF-8 bytes, which is by code point. */
function byBytes(a: string, b: string): number {
  const x = utf8(a);
  const y = utf8(b);
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    if (x[i] !== y[i]) return (x[i] as number) - (y[i] as number);
  }
  return x.length - y.length;
}

function mapHash(pairs: ReadonlyArray<readonly [string, string]>): string | undefined {
  if (pairs.length === 0) return undefined;
  const o = new Out();
  o.cborHead(5, pairs.length);
  for (const [k, v] of pairs) {
    o.cborText(k);
    o.cborText(v);
  }
  return o.hash();
}

const texts = (r: Obj, k: string): string[] => (r[k] ?? []) as string[];
const text = (r: Obj, k: string): string => (r[k] ?? "") as string;

function manifestHash(r: Obj): string | undefined {
  const sv = (r["source_versions"] ?? {}) as Record<string, string>;
  return mapHash(Object.keys(sv).sort(byBytes).map((k) => [k, sv[k] as string] as const));
}

function edgesHash(r: Obj): string | undefined {
  const edges = [...texts(r, "edge_cids")].sort(byBytes);
  if (edges.length === 0) return undefined;
  const o = new Out();
  o.cborHead(4, edges.length);
  for (const e of edges) o.cborText(e);
  return o.hash();
}

function scopeHash(r: Obj): string | undefined {
  const sc = (r["scope"] ?? {}) as Obj;
  return mapHash(
    ["user_id", "agent_id", "run_id", "org_id"].filter((k) => sc[k] != null).map((k) => [k, sc[k] as string] as const),
  );
}

function asOfHash(r: Obj): string | undefined {
  const a = (r["as_of"] ?? {}) as Obj;
  const valid = a["valid_time"] as number | null | undefined;
  const known = a["transaction_time"] as string | null | undefined;
  const n = (valid != null ? 1 : 0) + (known != null ? 1 : 0);
  if (n === 0) return undefined;
  const o = new Out();
  o.cborHead(5, n);
  if (valid != null) {
    o.cborText("valid_time");
    o.cborHead(0, valid);
  }
  if (known != null) {
    o.cborText("transaction_time");
    o.cborText(known);
  }
  return o.hash();
}

function fieldHash(r: Obj): string | undefined {
  const f = r["field"] as Obj | null | undefined;
  if (!f || Object.keys(f).length === 0) return undefined;
  const o = start("field");
  o.seg(1, text(f, "aoi_cid"));
  o.seg(2, text(f, "derivation_cid"));
  return o.hash();
}

function merkleHash(r: Obj): string {
  const o = start("merkle");
  const p = r["merkle_proof"] as Obj | null | undefined;
  if (!p || Object.keys(p).length === 0) {
    // A marker, not a skipped segment: without it, a proof that somebody
    // removed would hash as one that never was.
    o.seg(5, new Uint8Array(0));
    return o.hash();
  }
  o.seg(1, bytesOf(p["root"]));
  const leaf = new Out();
  leaf.u32le((p["leaf_index"] ?? 0) as number);
  o.seg(2, leaf.done());
  const path = new Out();
  for (const h of (p["path"] ?? []) as unknown[]) path.bytes(bytesOf(h));
  o.seg(3, path.done());
  o.seg(4, Uint8Array.of((p["version"] ?? 0) as number));
  return o.hash();
}

function preimage(r: Obj, version: number): Uint8Array {
  const parts: Array<readonly [number, string | undefined]> = [
    [3, scopeHash(r)], [4, asOfHash(r)], [5, edgesHash(r)], [6, manifestHash(r)],
  ];
  if (version === 0) {
    const old = [text(r, "request_id"), text(r, "served_at"), ...parts.flatMap(([, h]) => (h ? [h] : [])), text(r, "primitive")];
    const list = (k: string): string => texts(r, k).map((s) => `${s},`).join("");
    return utf8([...old, list("cells"), list("fact_cids")].join("|"));
  }
  const o = start("receipt");
  o.seg(1, text(r, "request_id"));
  o.seg(2, text(r, "served_at"));
  for (const [tag, h] of parts) if (h) o.seg(tag, h);
  o.seg(7, text(r, "primitive"));
  o.segList(8, texts(r, "cells"));
  o.segList(9, texts(r, "fact_cids"));
  const field = fieldHash(r);
  if (field) o.seg(10, field);
  if (version >= 2) o.seg(11, merkleHash(r));
  return o.done();
}

/** Do these encoders still agree with the vectors the Rust signer emitted? */
export function selfTest(): boolean {
  try {
    return (
      manifestHash({ source_versions: { bands_cid: "bbb", registry_cid: "rrr", schema_cid: "sss", sources_cid: "ooo" } }) ===
        "de14467c03ed214d08ad536ba2923fed93dfd1d2af63c74d1b08131b00ea3915" &&
      edgesHash({ edge_cids: ["e2", "e1"] }) === "5a27c406ddc3b90b10c07edd1c0902a4901ede4c0efc48d6d792c92f85d8cca6" &&
      scopeHash({ scope: { user_id: "u1", run_id: "r9" } }) ===
        "6306e69a1f2e0df252a01f76785440c4f3d0704b3872a01bda85446256e8d45c" &&
      asOfHash({ as_of: { valid_time: 1767225600, transaction_time: "2026-05-29T00:00:00Z" } }) ===
        "89593e75f23de38f21e520b65c8b86a032cd83f48335bbf95cb7b2b7debbc994"
    );
  } catch {
    return false;
  }
}

/**
 * The preimage is built from the receipt's JSON. A list where a string
 * belongs, or null in a list of ids, must not be coerced into something
 * that hashes.
 */
function shapeError(r: Obj): string | undefined {
  const isText = (v: unknown): boolean => v == null || typeof v === "string";
  const whole = (v: unknown, top: number): boolean =>
    v == null || (typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= top);
  for (const k of ["request_id", "served_at", "primitive", "responder_pubkey_b32"]) {
    if (!isText(r[k])) return `${k} is not text`;
  }
  for (const k of ["cells", "fact_cids", "edge_cids"]) {
    const v = r[k];
    if (v != null && !(Array.isArray(v) && v.every((x) => typeof x === "string"))) return `${k} is not a list of text`;
  }
  if (!whole(r["preimage_version"], 0xffff)) return "preimage_version is not a number";
  for (const k of ["source_versions", "scope", "as_of", "field", "merkle_proof"]) {
    if (r[k] != null && !isObj(r[k])) return `${k} is not an object`;
  }
  for (const k of ["source_versions", "scope", "field"]) {
    if (!Object.values((r[k] ?? {}) as Obj).every(isText)) return `${k} holds something that is not text`;
  }
  if (Object.values((r["source_versions"] ?? {}) as Obj).some((v) => v == null)) {
    return "source_versions holds something that is not text";
  }
  const a = (r["as_of"] ?? {}) as Obj;
  if (!whole(a["valid_time"], Number.MAX_SAFE_INTEGER) || !isText(a["transaction_time"])) return "as_of is not a time";
  const p = (r["merkle_proof"] ?? {}) as Obj;
  if (!whole(p["leaf_index"], 2 ** 32 - 1) || !whole(p["version"], 255)) return "merkle_proof has a number out of range";
  if (p["path"] != null && !Array.isArray(p["path"])) return "merkle_proof.path is not a list";
  if (((r["preimage_version"] ?? 0) as number) === 0) {
    // The old rule joins its parts with "|" and ",", so a part that holds
    // one of them could be read as two.
    const parts = [text(r, "request_id"), text(r, "served_at"), text(r, "primitive"), ...texts(r, "cells"), ...texts(r, "fact_cids")];
    if (parts.some((s) => /[|,]/.test(s))) return "a field holds a separator of the old preimage rule";
  }
  return undefined;
}

/** The key the receipt names. It is written twice, and both must agree. */
function namedKey(r: Obj): Uint8Array | undefined {
  const keys: Uint8Array[] = [];
  if (r["responder_pubkey_b32"]) keys.push(b32decode(r["responder_pubkey_b32"] as string));
  const raw = r["responder"];
  if (raw && !(Array.isArray(raw) && raw.length === 0)) keys.push(bytesOf(raw));
  const first = keys[0];
  if (first && keys.some((k) => !sameBytes(k, first))) throw new Error("the responder key of the receipt is not consistent");
  return first;
}

function signatureOf(r: Obj): Uint8Array | undefined {
  for (const k of ["signature", "sig_b32", "signature_b32"]) {
    if (r[k] == null) continue;
    const b = bytesOf(r[k]);
    if (b.length > 0) return b;
  }
  return undefined;
}

const RECEIPT_CHECKED = [
  "the signature, by the key you trust",
  "the request id, the time served, the primitive, the cells and the fact ids",
] as const;
const LIMITS = ["that the log holds the facts", "that a reading is right: a signature says who, not that it is true"] as const;
const RECEIPT_NOT_CHECKED = [
  "the values, units, dates and other text printed beside the receipt: use verifyFacts",
  ...LIMITS,
] as const;
const FACTS_NOT_CHECKED = [
  "which reading is marked current, ages, band descriptions, answers in prose, and other text beside the facts",
  "that the facts answer the question you asked",
  ...LIMITS,
] as const;

const refused = (state: string, why: string, seen: Partial<Verdict> = {}): Verdict => ({
  ok: false, state, why, ...seen, checked: [], notChecked: ["anything"], valuesChecked: false,
});

const SELF_TEST_FAILED =
  "these encoders disagree with the vectors the Rust signer emitted, so any digest computed here would be wrong. Nothing was checked.";

/**
 * Check a receipt's signature in this process. Never throws; no network.
 *
 * `ok` is true only when this code rebuilt the digest and ed25519 accepted
 * the signature over it by `expectedKey` (emem.dev's key by default). It
 * does NOT cover the values printed beside the receipt: `verifyFacts` checks
 * those. Every other outcome names itself in `state`.
 */
export function verifyReceiptOffline(receipt: unknown, options: VerifyOptions = {}): Verdict {
  if (!selfTest()) return refused("self_test_failed", SELF_TEST_FAILED);
  if (!isObj(receipt)) return refused("no_receipt", "no receipt to check");
  let want: Uint8Array;
  try {
    want = b32decode(options.expectedKey ?? EMEM_DEV_KEY);
    if (want.length !== 32) throw new Error("wrong length");
  } catch {
    return refused("bad_expected_key", "expectedKey is not a base32 ed25519 public key. Nothing was checked.");
  }
  try {
    const wrong = shapeError(receipt);
    if (wrong) return refused("malformed", `this is not a receipt emem signs: ${wrong}`);
    const version = (receipt["preimage_version"] ?? 0) as number;
    if (version > 2) {
      return refused(
        "unsupported_version",
        `the receipt uses preimage rule ${version}, which this version of @vortxai/emem does not know. Upgrade it. Nothing was checked.`,
        { preimageVersion: version },
      );
    }
    const signature = signatureOf(receipt);
    const named = namedKey(receipt);
    if (!signature || !named) return refused("incomplete", "the receipt carries no signature or no responder key");
    const digest = blake3(preimage(receipt, version));
    const seen = { digestHex: hex(digest), signerB32: b32(named), preimageVersion: version };
    if (!sameBytes(named, want)) {
      return refused(
        "foreign_key",
        `the receipt says ${b32(named)} signed it, and the key you trust is ${b32(want)}. Anybody can sign with a key of their own. If you asked a node you trust, pass { expectedKey: "${b32(named)}" } once you see that same key as responder.pubkey_b32 at that node's own /.well-known/emem.json.`,
        seen,
      );
    }
    let good = false;
    try {
      good = ed25519.verify(signature, digest, want, { zip215: false });
    } catch {
      good = false; // a signature of the wrong length
    }
    if (!good) {
      return refused("signature_rejected", "the signature does not match the digest computed from the receipt's own fields", seen);
    }
    return {
      ok: true,
      state: "verified",
      why:
        "the signature is good, by the key you trust. It covers the request id, the time served, the primitive, the cells and the fact ids. The values printed beside the receipt were NOT checked: use verifyFacts for them",
      ...seen,
      checked: RECEIPT_CHECKED,
      notChecked: RECEIPT_NOT_CHECKED,
      valuesChecked: false,
    };
  } catch (e) {
    return refused("error", message(e));
  }
}

// ── Signed bytes ──────────────────────────────────────────────────────

/** A strict reader for a fact's canonical CBOR: definite lengths only, no repeated key, nothing left over. */
function readCbor(b: Uint8Array): unknown {
  const view = new DataView(b.buffer, b.byteOffset, b.byteLength);
  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
  let i = 0;
  const take = (n: number): number => {
    if (n > b.length - i) throw new Error("the bytes stop early");
    const at = i;
    i += n;
    return at;
  };
  const item = (depth: number): unknown => {
    if (depth > 32) throw new Error("nested too deeply");
    const head = b[take(1)] as number;
    const major = head >> 5;
    const low = head & 31;
    if (low > 27) throw new Error("a length is not definite");
    const size = low < 24 ? 0 : 1 << (low - 24);
    const at = take(size);
    if (major === 7) {
      if (size === 2) return half(view.getUint16(at));
      if (size === 4) return view.getFloat32(at);
      if (size === 8) return view.getFloat64(at);
      if (low === 20 || low === 21) return low === 21;
      if (low === 22) return null;
      throw new Error("a CBOR type that no fact uses");
    }
    const n =
      size === 0 ? low
      : size === 1 ? view.getUint8(at)
      : size === 2 ? view.getUint16(at)
      : size === 4 ? view.getUint32(at)
      : Number(view.getBigUint64(at));
    if (major === 0) return n;
    if (major === 1) return -1 - n;
    if (major === 2 || major === 3) {
      const from = take(n);
      const raw = b.subarray(from, from + n);
      return major === 2 ? raw : decoder.decode(raw);
    }
    if (n > b.length - i) throw new Error("the bytes stop early");
    if (major === 4) {
      const out: unknown[] = [];
      for (let k = 0; k < n; k++) out.push(item(depth + 1));
      return out;
    }
    if (major === 5) {
      const out: Obj = Object.create(null) as Obj;
      for (let k = 0; k < n; k++) {
        const key = item(depth + 1);
        if (typeof key !== "string" || key in out) throw new Error("a key is repeated or is not text");
        out[key] = item(depth + 1);
      }
      return out;
    }
    throw new Error("a CBOR type that no fact uses");
  };
  const value = item(0);
  if (i !== b.length) throw new Error("bytes are left over");
  return value;
}

function half(h: number): number {
  const sign = h & 0x8000 ? -1 : 1;
  const exp = (h >> 10) & 31;
  const frac = h & 1023;
  if (exp === 0) return sign * frac * 2 ** -24;
  if (exp === 31) return frac ? NaN : sign * Infinity;
  return sign * (1 + frac / 1024) * 2 ** (exp - 15);
}

// ── Printed facts ─────────────────────────────────────────────────────
const FACT_ID = /^[a-z2-7]{52}$/;
const FACT_LISTS = ["facts", "merged_facts"];

interface Printed {
  where: string;
  fact: Obj;
  /** An entry of `current_by_band`, which names a fact and prints no value. */
  pointer: boolean;
}

/**
 * Every receipt and every printed fact of a response, wherever it is.
 *
 * A printed fact is an object that names a fact id beside a value, an object
 * with a cell, a band and a value, or any entry of a list called `facts`. An
 * answer repeats a value in several places (`facts`, `direct_answer`,
 * `answer_by_band`), and a person reads one of them, so each is checked.
 */
function walk(response: unknown): { receipts: Obj[]; facts: Printed[] } {
  const receipts: Obj[] = [];
  const facts: Printed[] = [];
  const stack: Array<[string, unknown, boolean]> = [["", response, false]];
  for (let top = stack.pop(); top; top = stack.pop()) {
    const [path, node, listed] = top;
    if (Array.isArray(node)) {
      for (let i = node.length - 1; i >= 0; i--) stack.push([`${path}[${i}]`, node[i], false]);
    } else if (isObj(node)) {
      if (
        listed ||
        (has(node, "value") &&
          (has(node, "fact_cid") || has(node, "cid") || (has(node, "band") && (has(node, "cell") || has(node, "cell64")))))
      ) {
        facts.push({ where: path || "the response", fact: node, pointer: false });
      }
      const below: Array<[string, unknown, boolean]> = [];
      for (const [k, v] of Object.entries(node)) {
        const here = path ? `${path}.${k}` : k;
        if (k === "receipt") {
          if (isObj(v)) receipts.push(v); // elsewhere the word is a line of advice
        } else if (FACT_LISTS.includes(k) && Array.isArray(v)) {
          v.forEach((x, i) => below.push([`${here}[${i}]`, x, true]));
        } else if (k === "current_by_band" && isObj(v)) {
          for (const [band, cid] of Object.entries(v)) {
            facts.push({ where: `${here}.${band}`, fact: { fact_cid: cid, band }, pointer: true });
          }
        } else if (k === "answer_by_band" && isObj(v)) {
          for (const [band, x] of Object.entries(v)) {
            below.push([`${here}.${band}`, isObj(x) ? { band_key: band, ...x } : x, false]);
          }
        } else {
          below.push([here, v, false]);
        }
      }
      for (let i = below.length - 1; i >= 0; i--) stack.push(below[i] as [string, unknown, boolean]);
    } else if (listed) {
      facts.push({ where: path, fact: {}, pointer: false });
    }
  }
  return { receipts, facts };
}

const printedId = (f: Obj): unknown => own(f, "fact_cid") ?? own(f, "cid");

/** The ids whose signed bytes `verifyFacts` needs for this response. */
export function factIds(response: unknown): string[] {
  const { receipts, facts } = walk(response);
  const ids = facts.map((f) => printedId(f.fact));
  if (ids.some((i) => i == null)) {
    // Found by its contents, so all are needed.
    for (const r of receipts) if (Array.isArray(r["fact_cids"])) ids.push(...(r["fact_cids"] as unknown[]));
  }
  return [...new Set(ids.filter((i): i is string => typeof i === "string" && FACT_ID.test(i)))];
}

/**
 * The shortest decimal that names this 32-bit number, or undefined when the
 * number needs 64 bits. The open record route prints it: 3539.0422 for the
 * signed 3539.042236328125.
 */
function short32(signed: number): number | undefined {
  if (Math.fround(signed) !== signed) return undefined;
  for (let k = 1; k < 10; k++) {
    let text = signed.toExponential(k - 1);
    // Half way between two decimals, JavaScript takes the upper one and the node the even one.
    const next = signed.toExponential(k);
    if (Number(next) === signed && /5e/.test(next)) {
      const below = next.replace(/\.?\de/, "e");
      if (/[02468]e/.test(below)) text = below;
    }
    if (Math.fround(Number(text)) === signed) return Number(text);
  }
  return undefined;
}

function same(printed: unknown, signed: unknown): boolean {
  // JSON has no NaN; the node prints null.
  if (typeof signed === "number" && !Number.isFinite(signed)) return printed === null;
  if (signed instanceof Uint8Array) return Array.isArray(printed) && sameBytes(printed, signed);
  if (Array.isArray(signed)) {
    return Array.isArray(printed) && printed.length === signed.length && signed.every((s, i) => same(printed[i], s));
  }
  if (isObj(signed)) {
    if (!isObj(printed)) return false;
    const keys = Object.keys(signed);
    return Object.keys(printed).length === keys.length && keys.every((k) => has(printed, k) && same(printed[k], signed[k]));
  }
  // Equal, or that one short form. A number that is only near is another number.
  if (typeof signed === "number" && typeof printed === "number") return printed === signed || printed === short32(signed);
  return printed === (signed ?? null);
}

/** Equal, or the same instant cut to the second or to the day. */
function sameTime(printed: unknown, signed: unknown): boolean {
  if (typeof printed !== "string" || typeof signed !== "string") return false;
  const short = printed.replace(/Z$/, "");
  return printed === signed || ((short.length === 10 || short.length === 19) && signed.startsWith(short));
}

function sameVerbatim(printed: unknown, signed: unknown): boolean {
  if (typeof signed === "string") return printed === signed;
  if (typeof printed !== "string") return false;
  try {
    return same(JSON.parse(printed), signed);
  } catch {
    return false;
  }
}

type Differs = Record<string, { printed: unknown; signed: unknown }>;

const FIELDS: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["unit", ["unit"]], ["band", ["band", "band_key"]], ["cell", ["cell", "cell64"]], ["tslot", ["tslot"]],
  ["tslot_window", ["tslot_window"]], ["signed_at", ["signed_at"]], ["kind", ["kind"]], ["confidence", ["confidence"]],
  ["reason_cid", ["reason_cid"]], ["signer", ["signer"]], ["op", ["op"]], ["parents", ["parents"]],
];

function compare(printed: Obj, signed: Obj, cid: string): { compared: string[]; differs: Differs } {
  const compared: string[] = [];
  const differs: Differs = {};
  const put = (name: string, shown: unknown, meant: unknown, ok: boolean): void => {
    compared.push(name);
    if (!ok) differs[name] = { printed: shown, signed: meant ?? null };
  };
  if (has(printed, "value")) put("value", printed["value"], signed["value"], same(printed["value"], signed["value"]));
  for (const [name, keys] of FIELDS) {
    for (const key of keys) {
      const v = own(printed, key);
      if (v != null) put(name, v, signed[name], same(v, signed[name])); // null says nothing, so nothing false
    }
  }
  const verbatim = own(printed, "value_verbatim");
  if (verbatim != null) put("value_verbatim", verbatim, signed["value"], sameVerbatim(verbatim, signed["value"]));
  const signer = own(printed, "signer_pubkey_b32");
  if (signer != null) {
    const key = b32(bytesOf(signed["signer"]));
    put("signer_pubkey_b32", signer, key, signer === key);
  }
  const sources = (Array.isArray(signed["sources"]) ? signed["sources"] : []).filter(isObj);
  for (const key of ["observed_at", "captured_at"]) {
    const v = own(printed, key);
    if (v == null) continue;
    const times = sources.map((s) => s["captured_at"]).filter(Boolean);
    put("observed_at", v, times[0], times.some((t) => sameTime(v, t)));
  }
  const shown = own(printed, "sources");
  if (Array.isArray(shown)) {
    const agrees = (p: Obj, s: Obj): boolean =>
      ["scheme", "id", "cid", "hash", "captured_at", "url"].every((k) => own(p, k) == null || same(p[k], s[k]));
    put("sources", shown, sources, shown.length <= sources.length && shown.every((p) => isObj(p) && sources.some((s) => agrees(p, s))));
  }
  const how = own(printed, "derivation");
  if (isObj(how)) {
    const meant = isObj(signed["derivation"]) ? signed["derivation"] : {};
    put("derivation", how, meant, ["fn_key", "args"].every((k) => own(how, k) == null || same(how[k], meant[k])));
  }
  const token = own(printed, "memory_token");
  if (token != null) {
    const t = `emem:fact:${String(signed["cell"])}:${cid}`;
    put("memory_token", token, t, token === t);
  }
  const v1 = own(printed, "cid_v1");
  if (v1 != null) {
    const c = `b${b32(Uint8Array.of(0x01, 0x55, 0x1e, 0x20, ...b32decode(cid)))}`;
    put("cid_v1", v1, c, v1 === c);
  }
  return { compared, differs };
}

const differing = (f: FactCheck): number => Object.keys(f.differs ?? {}).length;

type Opened = { fact: Obj } | { state: string; why: string };

function open(cid: string, signedBytes: SignedBytes | undefined): Opened {
  let body: unknown;
  try {
    if (typeof signedBytes === "function") body = signedBytes(cid);
    else if (signedBytes instanceof Map) body = signedBytes.get(cid);
    else if (signedBytes) body = own(signedBytes as Obj, cid);
  } catch (e) {
    return { state: "missing_bytes", why: `the signed bytes of ${cid} could not be read: ${message(e)}` };
  }
  if (body == null) {
    return { state: "missing_bytes", why: `the signed bytes of ${cid} were not given, so its value was not checked` };
  }
  if (!(body instanceof Uint8Array)) return { state: "bad_bytes", why: `what was given for ${cid} is not bytes` };
  if (b32(blake3(body)) !== cid) return { state: "bad_bytes", why: `the bytes given for ${cid} do not hash to that id` };
  try {
    const fact = readCbor(body);
    if (!isObj(fact) || typeof fact["cell"] !== "string") throw new Error("it is not a fact");
    return { fact };
  } catch (e) {
    return { state: "bad_bytes", why: `the signed bytes of ${cid} cannot be read: ${message(e)}` };
  }
}

function shorten(v: unknown): string {
  const s = JSON.stringify(v) ?? "nothing";
  return s.length <= 80 ? s : `${s.slice(0, 77)}...`;
}

function judge(p: Printed, cid: string, fact: Obj): FactCheck {
  const { compared, differs } = compare(p.fact, fact, cid);
  const signed: Obj = {};
  for (const k of ["cell", "band", "tslot", "value", "unit", "signed_at"]) signed[k] = fact[k] ?? null;
  const base = { where: p.where, factCid: cid, compared, signed };
  if (Object.keys(differs).length > 0) {
    const why = Object.entries(differs)
      .map(([k, d]) => `${k}: printed ${shorten(d.printed)}, signed ${shorten(d.signed)}`)
      .join("; ");
    return { ok: false, state: "mismatch", why, ...base, differs };
  }
  if (!compared.includes("value") && !p.pointer && fact["kind"] !== "absence") {
    return { ok: false, state: "malformed", why: "it prints no value to compare", ...base };
  }
  return { ok: true, state: "match", why: "every printed field is the signed one", ...base };
}

function checkFact(p: Printed, listed: ReadonlySet<string>, opened: (cid: string) => Opened): FactCheck {
  const fail = (state: string, why: string, factCid?: string): FactCheck => ({
    ok: false, state, why, where: p.where, compared: [], ...(factCid === undefined ? {} : { factCid }),
  });
  const cid = printedId(p.fact);
  if (cid != null) {
    if (typeof cid !== "string" || !FACT_ID.test(cid)) return fail("malformed", "it names something that is not a fact id");
    if (!listed.has(cid)) return fail("not_in_receipt", `no receipt here lists the fact ${cid}`, cid);
    const got = opened(cid);
    return "fact" in got ? judge(p, cid, got.fact) : fail(got.state, got.why, cid);
  }
  // A fact printed without its id (`/v1/recall_polygon` does this): look for
  // the one signed fact that says the same.
  const cell = own(p.fact, "cell");
  const band = own(p.fact, "band");
  if (cell == null || band == null) {
    return fail("malformed", "it prints no fact id, and no cell and band to find one by");
  }
  let missing: FactCheck | undefined;
  let near: FactCheck | undefined;
  for (const id of listed) {
    const got = opened(id);
    if (!("fact" in got)) {
      missing ??= fail(got.state, got.why, id);
      continue;
    }
    if (got.fact["cell"] !== cell || got.fact["band"] !== band) continue;
    const judged = judge(p, id, got.fact);
    if (judged.ok) return judged;
    // The nearest one is what the printed fact most likely was.
    if (!near || differing(judged) < differing(near)) near = judged;
  }
  return missing ?? near ?? fail("not_in_receipt", "no receipt here lists a fact with this cell and band");
}

/**
 * Check the facts a response prints against their signed bytes. Never
 * throws for a bad response, and does not use the network.
 *
 * It checks each receipt as `verifyReceiptOffline` does. Then, for each fact
 * the response prints: its id is one a receipt lists, the bytes you give
 * hash to that id, and the printed value, unit, band, cell and time are the
 * ones in those bytes. `ok` is true only when all of that ran and held for
 * every printed fact. Bytes that are missing are never a pass: the state is
 * `missing_bytes`.
 */
export function verifyFacts(response: unknown, signedBytes?: SignedBytes, options: VerifyOptions = {}): FactsVerdict {
  const fail = (state: string, why: string, more: Partial<FactsVerdict> = {}): FactsVerdict => ({
    ok: false, state, why, receipts: [], facts: [], checked: [], notChecked: ["anything"], valuesChecked: false, ...more,
  });
  if (!selfTest()) return fail("self_test_failed", SELF_TEST_FAILED);
  try {
    const found = walk(response);
    if (found.receipts.length === 0) {
      return fail("no_receipt", "the response has no receipt, so nothing says who signed its facts");
    }
    const receipts = found.receipts.map((r) => verifyReceiptOffline(r, options));
    const refusedOne = receipts.find((v) => !v.ok);
    if (refusedOne) return fail(refusedOne.state, `a receipt was refused: ${refusedOne.why}`, { receipts });
    if (found.facts.every((f) => f.pointer)) {
      return fail("no_facts", "the receipt is good, and the response prints no fact that this check can read, so no value was checked", {
        receipts, checked: RECEIPT_CHECKED, notChecked: RECEIPT_NOT_CHECKED,
      });
    }
    const listed = new Set(found.receipts.flatMap((r) => texts(r, "fact_cids")));
    const cache = new Map<string, Opened>();
    const opened = (cid: string): Opened => {
      let got = cache.get(cid);
      if (!got) cache.set(cid, (got = open(cid, signedBytes)));
      return got;
    };
    const facts = found.facts
      // A pointer to a fact this response does not carry is not a printed value.
      .filter((f) => !f.pointer || listed.has(f.fact["fact_cid"] as string))
      .map((f) => checkFact(f, listed, opened));
    const bad = facts.filter((f) => !f.ok);
    if (bad.length > 0) {
      const order = ["mismatch", "bad_bytes", "not_in_receipt", "malformed", "missing_bytes"];
      const first = bad.reduce((a, b) => (order.indexOf(b.state) < order.indexOf(a.state) ? b : a));
      return fail(first.state, `${bad.length} of ${facts.length} printed facts did not pass. ${first.where}: ${first.why}`, {
        receipts, facts, checked: RECEIPT_CHECKED, notChecked: FACTS_NOT_CHECKED,
      });
    }
    const names = ["value", "unit", "band", "cell", "tslot", "signed_at", "observed_at"];
    const compared = names.filter((n) => facts.some((f) => f.compared.includes(n)));
    const absent = names.filter((n) => !compared.includes(n));
    return {
      ok: true,
      state: "facts_verified",
      why: `the signature is good, by the key you trust, and wherever the response prints a fact (${facts.length}), what it prints is what was signed. Compared where printed: ${compared.join(", ")}`,
      receipts,
      facts,
      checked: [...RECEIPT_CHECKED, `the printed facts against their signed bytes, where printed: ${compared.join(", ")}`],
      notChecked: [...(absent.length > 0 ? [`fields this response does not print: ${absent.join(", ")}`] : []), ...FACTS_NOT_CHECKED],
      valuesChecked: compared.includes("value"),
    };
  } catch (e) {
    return fail("error", message(e)); // hostile input is a refusal, not a crash
  }
}
