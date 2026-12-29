/**
 * Thin HTTP client for emem.dev — wraps the public REST surface.
 *
 * Coverage map (REST → method):
 *
 *   POST /v1/locate            → Client.locate
 *   POST /v1/recall            → Client.recall
 *   POST /v1/recall_many       → Client.recallMany
 *   POST /v1/recall_polygon    → Client.recallPolygon
 *   POST /v1/find_similar      → Client.findSimilar
 *   POST /v1/compare           → Client.compare
 *   POST /v1/compare_bands     → Client.compareBands
 *   POST /v1/trajectory        → Client.trajectory
 *   POST /v1/diff              → Client.diff
 *   POST /v1/query_region      → Client.queryRegion
 *   POST /v1/verify            → Client.verify
 *   POST /v1/ask               → Client.ask
 *   POST /v1/fetch             → Client.fetch
 *   POST /v1/backfill          → Client.backfill
 *   POST /v1/intent            → Client.intent
 *   POST /v1/field_series      → Client.fieldSeries
 *   POST /v1/field_boundaries  → Client.fieldBoundaries
 *   POST /v1/memory_token      → Client.memoryToken
 *   POST /v1/memory_token/resolve → Client.resolve
 *   GET  /v1/facts/{cid}       → Client.factByCid, Client.factBytes
 *   POST /v1/heat_solve        → Client.heatSolve
 *   POST /v1/wave_solve        → Client.waveSolve
 *   POST /v1/jepa_predict      → Client.jepaPredict
 *   GET  /v1/bands             → Client.bands
 *   GET  /v1/algorithms        → Client.algorithms
 *   GET  /v1/sources           → Client.sources
 *   GET  /v1/schema            → Client.schema
 *   GET  /v1/manifests         → Client.manifests
 *   GET  /v1/topics            → Client.topics
 *   GET  /v1/grid_info         → Client.gridInfo
 *   GET  /v1/coverage_matrix   → Client.coverageMatrix
 *   GET  /v1/agent_card        → Client.agentCard
 *   GET  /v1/discover          → Client.discover
 *   GET  /openapi.json         → Client.openapi
 *   GET  /health               → Client.health
 *
 * Boring lat/lng shortcuts (skip locate→recall): ndvi, elevation, air,
 * lst, soil, water, forest, weather.
 *
 * Since 1 December 2026, emem.dev needs an emem account for most REST
 * routes. Pass `apiKey` or set `EMEM_API_KEY` to a key made at
 * https://emem.dev/account/connect#keys. The client sends it as
 * `Authorization: Bearer <key>` to its own base URL only, and not on the
 * routes that answer without an account (see `auth.ts`). A refused
 * credential throws `EmemAuthError`, which names where keys are made.
 *
 * A reply that takes too long throws `EmemTimeoutError`. A 429 throws
 * `EmemRateLimitError`, and `retryAfter` holds the seconds to wait. A read
 * (see `READ_POSTS`) that meets a 429, 502 or 503, or no connection, is sent
 * again at most `maxRetries` times (2 by default), and only when the wait is
 * `MAX_RETRY_WAIT_S` or less. A write is never sent twice.
 */

import type {
  AskRequest,
  BackfillRequest,
  BBox,
  BoringQuery,
  ClientOptions,
  CompareBandsRequest,
  CompareRequest,
  DiffRequest,
  FetchRequest,
  FieldBoundariesRequest,
  FieldSeriesRequest,
  FindSimilarRequest,
  HeatSolveRequest,
  IntentRequest,
  JepaPredictRequest,
  Json,
  LocateRequest,
  MemoryTokenRequest,
  QueryRegionRequest,
  RecallManyRequest,
  RecallPolygonRequest,
  RecallRequest,
  TrajectoryRequest,
  VerifyRequest,
  WaveSolveRequest,
} from "./types.js";
import { isAuthRefusal, refusalMessage, resolveKey, routeOf, wantsKey } from "./auth.js";
import { factIds, verifyFacts, type FactsVerdict, type VerifyOptions } from "./verify.js";
import { VERSION } from "./version.js";

// Read env vars without depending on @types/node — works in Node/Bun/Deno
// where `process.env` exists, and silently falls back in browsers/edge
// runtimes where it does not.
const _env: Record<string, string | undefined> =
  (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env ?? {};

const DEFAULT_BASE_URL = _env["EMEM_BASE_URL"] ?? "https://emem.dev";

const DEFAULT_TIMEOUT_MS = (() => {
  const raw = _env["EMEM_TIMEOUT_SECS"];
  const n = raw ? Number(raw) : NaN;
  return Number.isFinite(n) && n > 0 ? n * 1000 : 180_000;
})();

const DEFAULT_MAX_RETRIES = 2;
/** A longer wait than this is the caller's to decide, so the error is thrown. */
export const MAX_RETRY_WAIT_S = 20;

/** The POST routes that only read, so sending one again changes nothing. */
export const READ_POSTS: ReadonlySet<string> = new Set(
  (
    "locate recall recall_many recall_polygon find_similar compare compare_bands trajectory diff query_region " +
    "verify ask fetch intent heat_solve wave_solve jepa_predict field_boundaries field_series memory_token " +
    "memory_token/resolve"
  )
    .split(" ")
    .map((name) => `/v1/${name}`),
);

const USER_AGENT = `emem-ts/${VERSION} (+https://emem.dev)`;

// `name` is annotated `string` rather than left to infer the literal
// "EmemError". An inferred literal type makes the property invariant, so
// EmemHTTPError could not narrow it to its own name and tsc rejected the
// subclass outright.
export class EmemError extends Error {
  override readonly name: string = "EmemError";
}

export class EmemHTTPError extends EmemError {
  override readonly name: string = "EmemHTTPError";
  constructor(
    readonly status: number,
    readonly url: string,
    readonly body: unknown,
    message?: string,
    /** Seconds the responder asks you to wait, when it names any. */
    readonly retryAfter?: number,
  ) {
    super(message ?? `emem responder returned ${status} for ${url}: ${stringify(body)}`);
  }
}

/**
 * The responder refused the credential: a 401 such as `sign_in_required`
 * (no key, or one it did not accept), or a 403 `insufficient_scope`. The
 * message names where keys are made; `keySent` says whether this request
 * carried one.
 */
export class EmemAuthError extends EmemHTTPError {
  override readonly name: string = "EmemAuthError";
  constructor(status: number, url: string, body: unknown, readonly keySent: boolean) {
    super(status, url, body, refusalMessage(status, url, body, keySent));
  }
}

/** A 429: too many calls for now, or the plan's calls are used up. See `retryAfter`. */
export class EmemRateLimitError extends EmemHTTPError {
  override readonly name: string = "EmemRateLimitError";
}

/** A reply took longer than `timeoutMs`, whether it never began or stopped half way. */
export class EmemTimeoutError extends EmemError {
  override readonly name: string = "EmemTimeoutError";
  constructor(readonly url: string, readonly timeoutMs: number) {
    super(
      `no complete answer from ${url} in ${timeoutMs / 1000} s. A first read of a place can take tens of seconds: give the client a longer timeoutMs, or ask for less.`,
    );
  }
}

/** Seconds from the Retry-After header (a number or a date), else from the body. */
function retryAfterOf(headers: Headers, body: unknown): number | undefined {
  const seconds = (v: number): number | undefined => (Number.isFinite(v) ? Math.max(0, v) : undefined);
  const raw = headers.get("retry-after")?.trim();
  if (raw) {
    const n = Number(raw);
    const got = seconds(Number.isNaN(n) ? (Date.parse(raw) - Date.now()) / 1000 : n);
    if (got !== undefined) return got;
  }
  const o = body as { retry_after_s?: unknown; details?: { retry_after_s?: unknown } | null } | null;
  if (o && typeof o === "object") {
    for (const v of [o.retry_after_s, o.details?.retry_after_s]) if (typeof v === "number") return seconds(v);
  }
  return undefined;
}

const CORNERS = ["min_lng", "min_lat", "max_lng", "max_lat"] as const;
type NamedBox = Record<(typeof CORNERS)[number], number>;

/**
 * The box with its corners named, which is the only form the server takes.
 * Throws for a box that cannot be.
 */
function namedBox(box: BBox | undefined, name: string): NamedBox | undefined {
  if (box === undefined || box === null) return undefined;
  const bad = (what: string): EmemError =>
    new EmemError(
      `${name} is {min_lat, min_lng, max_lat, max_lng}, or four numbers [west, south, east, north] (longitude first, as in GeoJSON); ${what}`,
    );
  const given = box as unknown;
  let out: NamedBox;
  if (Array.isArray(given)) {
    if (given.length !== 4) throw bad(`got ${given.length} numbers`);
    out = Object.fromEntries(CORNERS.map((k, i) => [k, given[i]])) as NamedBox;
  } else {
    const keys = typeof given === "object" ? Object.keys(given as object) : [];
    if (keys.length !== 4 || !CORNERS.every((k) => keys.includes(k))) throw bad(`got ${stringify(given)}`);
    out = given as NamedBox;
  }
  for (const k of CORNERS) {
    const top = k.endsWith("lat") ? 90 : 180;
    if (typeof out[k] !== "number" || !(Math.abs(out[k]) <= top)) {
      throw bad(`${k} is ${String(out[k])}, which is not a number within -${top} and ${top}`);
    }
  }
  if (out.min_lat >= out.max_lat) throw bad(`min_lat ${out.min_lat} is not below max_lat ${out.max_lat}`);
  if (out.min_lng >= out.max_lng) throw bad(`min_lng ${out.min_lng} is not below max_lng ${out.max_lng}`);
  return out;
}

/** What a recall prints for one reading. */
export interface PrintedFact {
  band: string;
  value: Json;
  unit?: string;
  cell?: string;
  tslot?: number;
  fact_cid?: string;
  signed_at?: string;
  observed_at?: string;
  memory_token?: string;
  current?: boolean;
  [field: string]: Json | undefined;
}

/**
 * The reading of `band` that a recall holds as current, or undefined.
 *
 * A recall lists its facts oldest first, so `facts[0]` is the oldest reading
 * and not the answer. This follows the server's own mark (`answer_by_band`
 * when the server sends it, `current_by_band`, or a fact's `current`). A
 * band with no date, such as an elevation, has no mark: then it is the
 * reading with the latest time slot, and of those the one signed last.
 *
 * Current means the newest that emem holds. Read the fact's `observed_at`
 * to see how old it is.
 */
export function currentFact(response: unknown, band: string): PrintedFact | undefined {
  const r = (response ?? {}) as Record<string, unknown>;
  const facts = (Array.isArray(r["facts"]) ? (r["facts"] as Array<PrintedFact | null>) : []).filter(
    (f): f is PrintedFact => typeof f === "object" && f !== null && f.band === band,
  );
  for (const index of ["answer_by_band", "current_by_band"]) {
    const named = (r[index] as Record<string, unknown> | null | undefined)?.[band];
    const cid = typeof named === "object" && named !== null ? (named as { fact_cid?: unknown }).fact_cid : named;
    const found = typeof cid === "string" ? facts.find((f) => f.fact_cid === cid) : undefined;
    if (found) return found;
  }
  const marked = facts.find((f) => f.current === true);
  if (marked) return marked;
  const later = (a: PrintedFact, b: PrintedFact): boolean =>
    (a.tslot ?? 0) !== (b.tslot ?? 0) ? (a.tslot ?? 0) > (b.tslot ?? 0) : (a.signed_at ?? "") > (b.signed_at ?? "");
  return facts.reduce<PrintedFact | undefined>((best, f) => (best === undefined || later(f, best) ? f : best), undefined);
}

function stringify(v: unknown): string {
  try {
    return typeof v === "string" ? v : JSON.stringify(v);
  } catch {
    return String(v);
  }
}

function stripUndefined<T extends Record<string, unknown>>(o: T): Partial<T> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(o)) {
    if (v !== undefined) out[k] = v;
  }
  return out as Partial<T>;
}

interface Reply {
  status: number;
  headers: Headers;
  bytes: Uint8Array;
}

function parsed(headers: Headers, bytes: Uint8Array): unknown {
  const text = new TextDecoder().decode(bytes);
  return (headers.get("content-type") ?? "").startsWith("application/json") ? (JSON.parse(text) as unknown) : text;
}

/** A refusal's body: a proxy can label a page as JSON, and the status must still reach the caller. */
function lenient(reply: Reply): unknown {
  try {
    return parsed(reply.headers, reply.bytes);
  } catch {
    return new TextDecoder().decode(reply.bytes);
  }
}

const sleep = (seconds: number): Promise<void> => new Promise((done) => setTimeout(done, seconds * 1000));

export class Client {
  readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly fetchImpl: typeof fetch;
  private readonly extraHeaders: Record<string, string>;
  // Not a property: a key on the instance would print with console.log(client).
  readonly #apiKey: string | undefined;

  constructor(options: ClientOptions = {}) {
    this.baseUrl = (options.baseUrl ?? DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    this.maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES;
    const fImpl = options.fetch ?? globalThis.fetch;
    if (!fImpl) {
      throw new EmemError(
        "No fetch implementation found. Pass `options.fetch` or run on Node 18+.",
      );
    }
    this.fetchImpl = fImpl.bind(globalThis);
    this.extraHeaders = options.headers ?? {};
    this.#apiKey = resolveKey(options.apiKey, _env);
  }

  private async request<T = Json>(
    method: "GET" | "POST",
    path: string,
    // `| undefined` is explicit on `query` because exactOptionalPropertyTypes
    // distinguishes an absent key from one present and set to undefined, and
    // `get` below passes the latter.
    init: { body?: unknown; query?: Record<string, unknown> | undefined } = {},
  ): Promise<T> {
    const { headers, bytes } = await this.exchange(method, path, init);
    return parsed(headers, bytes) as T;
  }

  /** One request, sent again where that is safe. Returns a 2xx reply, or throws. */
  private async exchange(
    method: "GET" | "POST",
    path: string,
    init: { body?: unknown; query?: Record<string, unknown> | undefined; accept?: string },
  ): Promise<Reply> {
    const url = new URL(`${this.baseUrl}${path.startsWith("/") ? path : `/${path}`}`);
    if (init.query) {
      for (const [k, v] of Object.entries(init.query)) {
        if (v !== undefined && v !== null) url.searchParams.set(k, String(v));
      }
    }

    const headers: Record<string, string> = {
      accept: init.accept ?? "application/json",
      "user-agent": USER_AGENT,
      ...this.extraHeaders,
    };
    if (init.accept !== undefined) headers["accept"] = init.accept;
    let body: BodyInit | undefined;
    if (init.body !== undefined) {
      headers["content-type"] = "application/json";
      body = JSON.stringify(init.body);
    }

    const href = url.toString();
    const key = this.#apiKey;
    const own = routeOf(href, this.baseUrl) !== undefined;
    const callerAuth = Object.keys(headers).some((k) => k.toLowerCase() === "authorization");
    let keySent = callerAuth;
    if (key && !callerAuth && wantsKey(href, this.baseUrl, method)) {
      headers["authorization"] = `Bearer ${key}`;
      keySent = true;
    }

    const read = method === "GET" || READ_POSTS.has(path);
    for (let attempt = 0; ; attempt++) {
      const again = read && attempt < this.maxRetries;
      const backoff = 0.5 * 2 ** attempt + Math.random() / 4;
      let reply: Reply;
      try {
        reply = await this.send(href, method, headers, body);
        // An open route that asks for an account all the same: once more, with the key.
        if (reply.status === 401 && key && !keySent && own) {
          headers["authorization"] = `Bearer ${key}`;
          keySent = true;
          reply = await this.send(href, method, headers, body);
        }
      } catch (e) {
        // fetch reports a connection that failed as a TypeError.
        if (!again || !(e instanceof TypeError)) throw e;
        await sleep(backoff);
        continue;
      }
      if (reply.status >= 200 && reply.status < 300) return reply;

      const answer = lenient(reply);
      if (own && isAuthRefusal(reply.status, answer)) {
        throw new EmemAuthError(reply.status, href, answer, keySent);
      }
      const retryAfter = retryAfterOf(reply.headers, answer);
      const wait = retryAfter ?? backoff;
      if (again && [429, 502, 503].includes(reply.status) && wait <= MAX_RETRY_WAIT_S) {
        await sleep(wait);
        continue;
      }
      const Kind = reply.status === 429 ? EmemRateLimitError : EmemHTTPError;
      throw new Kind(reply.status, href, answer, undefined, retryAfter);
    }
  }

  /** One try: the request and the whole reply, within `timeoutMs`. */
  private async send(
    href: string,
    method: string,
    headers: Record<string, string>,
    body: BodyInit | undefined,
  ): Promise<Reply> {
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => {
        reject(new EmemTimeoutError(href, this.timeoutMs));
        ctrl.abort();
      }, this.timeoutMs);
    });
    const work = (async (): Promise<Reply> => {
      // A redirect to another origin drops Authorization (Fetch standard,
      // and Node 18+), so the key does not follow one off this node.
      const resp = await this.fetchImpl(href, {
        method,
        headers: { ...headers },
        // `null`, not `undefined`: RequestInit.body is declared
        // `BodyInit | null`, and exactOptionalPropertyTypes refuses an
        // explicit undefined for it. Both mean "send no body".
        body: body ?? null,
        signal: ctrl.signal,
      });
      return { status: resp.status, headers: resp.headers, bytes: new Uint8Array(await resp.arrayBuffer()) };
    })();
    try {
      // The timer runs until the body is read: a server that sends headers
      // and then stalls would otherwise be waited for without end.
      return await Promise.race([work, late]);
    } finally {
      clearTimeout(timer);
      work.catch(() => {}); // an abort that arrives after the timeout
    }
  }

  private post<T = Json>(path: string, body: Record<string, unknown>): Promise<T> {
    return this.request<T>("POST", path, { body: stripUndefined(body) });
  }

  private get<T = Json>(path: string, query?: Record<string, unknown>): Promise<T> {
    return this.request<T>("GET", path, { query: query ? stripUndefined(query) : undefined });
  }

  // ── Geocoder ──────────────────────────────────────────────────────────
  locate(req: LocateRequest): Promise<Json> {
    return this.post("/v1/locate", { ...req });
  }

  // ── Read primitives ──────────────────────────────────────────────────
  recall(req: RecallRequest): Promise<Json> {
    return this.post("/v1/recall", { ...req });
  }

  recallMany(req: RecallManyRequest): Promise<Json> {
    return this.post("/v1/recall_many", { ...req });
  }

  async recallPolygon(req: RecallPolygonRequest): Promise<Json> {
    return this.post("/v1/recall_polygon", { ...req, polygon_bbox: namedBox(req.polygon_bbox, "polygon_bbox") });
  }

  findSimilar(req: FindSimilarRequest): Promise<Json> {
    return this.post("/v1/find_similar", { ...req });
  }

  compare(req: CompareRequest): Promise<Json> {
    return this.post("/v1/compare", { ...req });
  }

  compareBands(req: CompareBandsRequest): Promise<Json> {
    return this.post("/v1/compare_bands", { ...req });
  }

  trajectory(req: TrajectoryRequest): Promise<Json> {
    return this.post("/v1/trajectory", { ...req });
  }

  diff(req: DiffRequest): Promise<Json> {
    return this.post("/v1/diff", { ...req });
  }

  async queryRegion(req: QueryRegionRequest): Promise<Json> {
    // This route alone takes the four numbers, in the same order.
    const box = namedBox(req.bbox, "bbox");
    return this.post("/v1/query_region", { ...req, bbox: box && CORNERS.map((k) => box[k]) });
  }

  verify(req: VerifyRequest): Promise<Json> {
    return this.post("/v1/verify", { ...req });
  }

  ask(req: AskRequest): Promise<Json> {
    return this.post("/v1/ask", { ...req });
  }

  fetch(req: FetchRequest): Promise<Json> {
    return this.post("/v1/fetch", { ...req });
  }

  backfill(req: BackfillRequest): Promise<Json> {
    return this.post("/v1/backfill", { ...req });
  }

  async intent(req: IntentRequest): Promise<Json> {
    const { q, ...fields } = req;
    return this.post("/v1/intent", {
      ...fields,
      type: req.type ?? "ask",
      description: req.description ?? q,
      bbox: namedBox(req["bbox"] as BBox | undefined, "bbox"),
    });
  }

  // ── Fields ────────────────────────────────────────────────────────────
  /** An index over an area through time. The signed record is public. */
  async fieldSeries(req: FieldSeriesRequest): Promise<Json> {
    return this.post("/v1/field_series", { index: "ndvi", ...req, bbox: namedBox(req.bbox, "bbox") });
  }

  /** The outlines of the farm fields in a place or a box, as GeoJSON. */
  async fieldBoundaries(req: FieldBoundariesRequest): Promise<Json> {
    return this.post("/v1/field_boundaries", { ...req, polygon_bbox: namedBox(req.polygon_bbox, "polygon_bbox") });
  }

  // ── Tokens and signed facts ───────────────────────────────────────────
  /** The `emem:fact:` token of a fact, for another agent to read the same bytes. */
  memoryToken(req: MemoryTokenRequest): Promise<Json> {
    return this.post("/v1/memory_token", { ...req });
  }

  /** The fact that an `emem:fact:` token names. */
  resolve(token: string): Promise<Json> {
    return this.post("/v1/memory_token/resolve", { token });
  }

  /** The same as `resolve`, under the Python client's longer name. */
  memoryTokenResolve(token: string): Promise<Json> {
    return this.resolve(token);
  }

  factByCid(cid: string): Promise<Json> {
    return this.get(`/v1/facts/${encodeURIComponent(cid)}`);
  }

  /** The signed bytes of a fact, whose blake3 hash is its id. Undefined when the node does not hold them. */
  async factBytes(cid: string): Promise<Uint8Array | undefined> {
    try {
      return (await this.exchange("GET", `/v1/facts/${encodeURIComponent(cid)}`, { accept: "application/cbor" })).bytes;
    } catch (e) {
      if (e instanceof EmemHTTPError && e.status === 404) return undefined;
      throw e;
    }
  }

  /**
   * Check every fact a response prints: gets the signed bytes of each,
   * hashes them here, and compares the id, value, unit, band, cell and time.
   * Call the function `verifyFacts` to give the bytes yourself.
   */
  async verifyFacts(response: unknown, options: VerifyOptions = {}): Promise<FactsVerdict> {
    const held = new Map<string, Uint8Array>();
    for (const cid of factIds(response)) {
      const bytes = await this.factBytes(cid);
      if (bytes) held.set(cid, bytes);
    }
    return verifyFacts(response, held, options);
  }

  // ── Physics solvers ─────────────────────────────────────────────────
  heatSolve(req: HeatSolveRequest): Promise<Json> {
    return this.post("/v1/heat_solve", { ...req });
  }

  waveSolve(req: WaveSolveRequest): Promise<Json> {
    return this.post("/v1/wave_solve", { ...req });
  }

  jepaPredict(req: JepaPredictRequest): Promise<Json> {
    return this.post("/v1/jepa_predict", { ...req });
  }

  // ── Boring lat/lng shortcuts ───────────────────────────────────────
  private boring(path: string, q: BoringQuery): Promise<Json> {
    return this.get(path, { lat: q.lat, lon: q.lng, place: q.place });
  }
  ndvi(q: BoringQuery): Promise<Json> { return this.boring("/v1/ndvi", q); }
  elevation(q: BoringQuery): Promise<Json> { return this.boring("/v1/elevation", q); }
  air(q: BoringQuery): Promise<Json> { return this.boring("/v1/air", q); }
  lst(q: BoringQuery): Promise<Json> { return this.boring("/v1/lst", q); }
  soil(q: BoringQuery): Promise<Json> { return this.boring("/v1/soil", q); }
  water(q: BoringQuery): Promise<Json> { return this.boring("/v1/water", q); }
  forest(q: BoringQuery): Promise<Json> { return this.boring("/v1/forest", q); }
  weather(q: BoringQuery): Promise<Json> { return this.boring("/v1/weather", q); }

  // ── Introspection ─────────────────────────────────────────────────
  bands(): Promise<Json> { return this.get("/v1/bands"); }
  algorithms(key?: string): Promise<Json> {
    return this.get(key ? `/v1/algorithms/${encodeURIComponent(key)}` : "/v1/algorithms");
  }
  sources(): Promise<Json> { return this.get("/v1/sources"); }
  schema(): Promise<Json> { return this.get("/v1/schema"); }
  manifests(): Promise<Json> { return this.get("/v1/manifests"); }
  topics(): Promise<Json> { return this.get("/v1/topics"); }
  gridInfo(): Promise<Json> { return this.get("/v1/grid_info"); }
  coverageMatrix(): Promise<Json> { return this.get("/v1/coverage_matrix"); }
  agentCard(): Promise<Json> { return this.get("/v1/agent_card"); }
  discover(): Promise<Json> { return this.get("/v1/discover"); }
  openapi(): Promise<Json> { return this.get("/openapi.json"); }
  health(): Promise<Json> { return this.get("/health"); }
}
