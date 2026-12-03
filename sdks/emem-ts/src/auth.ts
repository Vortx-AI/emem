/**
 * Which requests carry the account key, and what a refused one says.
 *
 * Since 1 December 2026, emem.dev needs an emem account for every MCP
 * endpoint and for most REST routes. A program sends an API key, made at
 * https://emem.dev/account/connect#keys, as `Authorization: Bearer <key>`.
 *
 * The key goes only to the emem node the client was made for: the scheme,
 * host and port of its base URL. On that node it goes with every request
 * except one to a route that answers without an account. `OPEN` lists those
 * routes, as `scripts/emem_auth.py` and the Python client do. When a listed
 * route asks for an account all the same, the client sends the request once
 * more with the key, so a route that moves behind the gate keeps working.
 */

export const KEYS_URL = "https://emem.dev/account/connect#keys";

type Methods = "ANY" | "GET" | "POST";

// A pattern that ends in "*" covers every path that starts with the text
// before it; a ":name" segment matches one segment and a "*name" segment the
// rest of the path. "GET" covers HEAD. The website's pages and assets are
// left out: this package does not request them, and a request to a route
// outside this list only carries the key.
const OPEN: ReadonlyArray<readonly [Methods, readonly string[]]> = [
  // Discovery.
  ["ANY", ["/.well-known/*"]],
  ["GET", ["/openapi.json", "/openapi.action.json", "/v1/openapi.action.json"]],
  ["GET", ["/v1/discover"]],
  ["GET", ["/v1/agent_card", "/v1/a2a/skills", "/extendedAgentCard", "/a2a/tasks/.well-known/*",
    "/agent.json", "/server.json", "/agents.json", "/agents.txt", "/mcp.json", "/gemini-extension.json"]],
  ["GET", ["/llms.txt", "/llms-full.txt", "/robots.txt", "/sitemap.xml"]],
  ["GET", ["/v1/health", "/health", "/live", "/ping", "/a2a/tasks/health", "/metrics"]],
  ["GET", ["/v1/errors", "/v1/deprecations", "/v1/schema", "/v1/schemas", "/v1/schemas/:name",
    "/v1/schemas/eudr_dds.json"]],
  ["ANY", ["/v1/models", "/v1/chat/completions"]],
  // What the node offers and how it is doing.
  ["GET", ["/v1/tools", "/v1/bands", "/v1/algorithms", "/v1/intents"]],
  ["GET", ["/v1/agents"]],
  ["GET", ["/v1/worlds", "/v1/worlds/:preset/:file"]],
  ["GET", ["/v1/scoreboard"]],
  // Verification.
  ["GET", ["/v1/verifier_spec"]],
  ["GET", ["/v1/log/*"]],
  ["POST", ["/v1/log/witness"]],
  ["GET", ["/v1/rlvr/decks", "/v1/rlvr/tasks", "/v1/rlvr/result/:task_cid/:pk8", "/v1/rlvr/trace/:pk8",
    "/v1/rlvr/transcripts/:handle"]],
  ["POST", ["/v1/rlvr/reveal"]],
  ["GET", ["/v1/facts/:cid", "/v1/state/:cid", "/v1/tree/:file_cid", "/v1/memory_bundle/:token",
    "/v1/artifacts/:cid"]],
  ["POST", ["/v1/memory_token/resolve", "/v1/memory_token/resolve_many", "/v1/raster/resolve",
    "/v1/cube/resolve", "/v1/raster_bundle/resolve", "/v1/trace_resolve"]],
  ["POST", ["/v1/verify_receipt", "/v1/trace_verify", "/v1/enroll_verify"]],
  ["GET", ["/v1/cells/:cell64/info", "/v1/entity/:id"]],
  ["POST", ["/v1/tree/path"]],
  // Pack and share links.
  ["GET", ["/p/:token", "/s/:token"]],
  // An RLVR episode's own MCP address. Its unguessable path opens that
  // episode's tools, so a sandbox that runs them holds no account key.
  ["POST", ["/rlvr/e/:id/mcp"]],
];

/** The key to use: `apiKey` when given (an empty string means none), else `EMEM_API_KEY`. */
export function resolveKey(apiKey: string | undefined, env: Record<string, string | undefined>): string | undefined {
  const raw = apiKey === undefined ? (env["EMEM_API_KEY"] ?? "") : apiKey;
  const key = String(raw).trim();
  return key === "" ? undefined : key;
}

function covers(pattern: string, path: string): boolean {
  if (pattern.endsWith("*")) return path.startsWith(pattern.slice(0, -1));
  const want = pattern.split("/");
  const have = path.split("/");
  for (let i = 0; i < want.length; i++) {
    const seg = want[i] ?? "";
    if (seg.startsWith("*")) return have.length > i && have[i] !== "";
    if (i >= have.length) return false;
    if (seg.startsWith(":")) {
      if (!have[i]) return false;
    } else if (seg !== have[i]) {
      return false;
    }
  }
  return have.length === want.length;
}

/** Whether `method path` answers without an account on emem.dev. */
export function isOpen(path: string, method = "GET"): boolean {
  const m = method.toUpperCase();
  for (const [methods, patterns] of OPEN) {
    if (methods === "GET" && m !== "GET" && m !== "HEAD") continue;
    if (methods === "POST" && m !== "POST") continue;
    if (patterns.some((p) => covers(p, path))) return true;
  }
  return false;
}

function origin(url: string): string | undefined {
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:") return undefined;
    // URL.origin lower-cases the host and drops a default port.
    return u.origin;
  } catch {
    return undefined;
  }
}

/**
 * The route `url` names on the node at `baseUrl`, or undefined when `url`
 * is on another origin (or outside the base URL's path).
 */
export function routeOf(url: string, baseUrl: string): string | undefined {
  const here = origin(url);
  if (here === undefined || here !== origin(baseUrl)) return undefined;
  let path = new URL(url).pathname || "/";
  const prefix = new URL(baseUrl).pathname.replace(/\/+$/, "");
  if (prefix) {
    if (path !== prefix && !path.startsWith(`${prefix}/`)) return undefined;
    path = path.slice(prefix.length) || "/";
  }
  return path;
}

/** Whether a request to `url` should carry the key of a client made for `baseUrl`. */
export function wantsKey(url: string, baseUrl: string, method = "GET"): boolean {
  const r = routeOf(url, baseUrl);
  return r !== undefined && !isOpen(r, method);
}

function codeOf(body: unknown): string {
  if (body && typeof body === "object") {
    const b = body as Record<string, unknown>;
    for (const k of ["code", "error"]) {
      const v = b[k];
      if (typeof v === "string" && v) return v;
    }
  }
  return "";
}

/** A refusal about the credential: any 401, or a 403 for a missing scope. */
export function isAuthRefusal(status: number, body: unknown): boolean {
  return status === 401 || (status === 403 && codeOf(body) === "insufficient_scope");
}

/** What to tell the caller about a refused credential. Never includes the key. */
export function refusalMessage(status: number, url: string, body: unknown, keySent: boolean): string {
  const given = body && typeof body === "object" ? (body as Record<string, unknown>)["api_keys"] : undefined;
  const keys = typeof given === "string" && /^https?:\/\//.test(given) ? given : KEYS_URL;
  const code = codeOf(body) || (status === 401 ? "sign_in_required" : "forbidden");
  if (status === 403) {
    return `${url} answered ${status} ${code}: the API key may not make this call. Make a key with the scope it needs at ${keys}.`;
  }
  if (keySent) {
    return `${url} answered ${status} ${code}: the API key was not accepted. It may be revoked, expired or mistyped. Make a new one at ${keys}.`;
  }
  return `${url} answered ${status} ${code}: this call needs an emem account. Make an API key at ${keys}, then set EMEM_API_KEY or pass the apiKey option.`;
}
