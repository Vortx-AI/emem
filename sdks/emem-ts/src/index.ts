/**
 * ememdev — TypeScript client for the emem.dev Earth memory protocol.
 *
 * This package wraps the REST surface of the hosted instance at
 * https://emem.dev in a single {@link Client} class. Every call returns
 * the parsed JSON the server emitted. Nothing is reshaped, so the
 * ed25519-signed receipts and content-addressed CIDs are preserved
 * verbatim for citation and offline verification.
 *
 * The responder enumerates its own surface: `GET /openapi.json` lists
 * every documented path and `POST /mcp` `tools/list` every MCP tool.
 * Those are the counts to quote, since a number written down here goes
 * stale the next time a route lands.
 *
 * Quick start:
 *
 * ```ts
 * import { Client, currentFact } from "@vortxai/emem";
 *
 * const em = new Client(); // key from EMEM_API_KEY, or pass { apiKey }
 * const { cell64 } = (await em.locate({ place: "Mount Fuji" })) as { cell64: string };
 * const facts = await em.recall({ cell: cell64, bands: ["copdem30m.elevation_mean"] });
 * console.log(currentFact(facts, "copdem30m.elevation_mean")?.value);
 * ```
 */

export {
  Client,
  currentFact,
  EmemAuthError,
  EmemError,
  EmemHTTPError,
  EmemRateLimitError,
  EmemTimeoutError,
  MAX_RETRY_WAIT_S,
  READ_POSTS,
} from "./client.js";
export type { PrintedFact } from "./client.js";
export { EMEM_DEV_KEY, factIds, selfTest, verifyFacts, verifyReceiptOffline } from "./verify.js";
export type { FactCheck, FactsVerdict, SignedBytes, Verdict, VerifyOptions } from "./verify.js";
export { KEYS_URL } from "./auth.js";
export type {
  AskRequest,
  BackfillRequest,
  BBox,
  ClientOptions,
  CompareBandsRequest,
  CompareRequest,
  ConsistencyPredicate,
  DiffRequest,
  FetchRequest,
  FieldBoundariesRequest,
  FieldSeriesRequest,
  FindSimilarRequest,
  HeatSolveRequest,
  IntentRequest,
  IntentType,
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

export { VERSION } from "./version.js";
