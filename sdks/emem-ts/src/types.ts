/** Recursive JSON value type returned by every emem responder. */
export type Json = string | number | boolean | null | Json[] | { [k: string]: Json };

export interface ClientOptions {
  /** Responder base URL. Defaults to `EMEM_BASE_URL` env or `https://emem.dev`. */
  baseUrl?: string;
  /**
   * The longest one try may take, in milliseconds, with the whole reply read.
   * Defaults to 180_000 (matches the responder's gateway timeout). A longer
   * one throws `EmemTimeoutError`.
   */
  timeoutMs?: number;
  /**
   * How often a read is sent again after a 429, 502, 503 or a failed
   * connection. Defaults to 2; 0 turns it off. A write is never repeated.
   */
  maxRetries?: number;
  /** Optional fetch implementation, e.g. for testing. Defaults to globalThis.fetch. */
  fetch?: typeof fetch;
  /** Extra HTTP headers to merge into every request. An Authorization header here wins over `apiKey`. */
  headers?: Record<string, string>;
  /**
   * An emem API key, made at https://emem.dev/account/connect#keys. emem.dev
   * needs one for most reads. Defaults to the `EMEM_API_KEY` env var where
   * `process.env` exists; an empty string sends none. It is sent as
   * `Authorization: Bearer` to `baseUrl` only.
   */
  apiKey?: string;
}

/**
 * A box: its corners by name, or four numbers in the order
 * `[west, south, east, north]` (longitude first, as in GeoJSON).
 */
export type BBox =
  | { min_lat: number; min_lng: number; max_lat: number; max_lng: number }
  | readonly [west: number, south: number, east: number, north: number];

export interface LocateRequest {
  /** Free-text place name. REQUIRED unless `lat`+`lng` are provided. */
  place?: string;
  /** WGS-84 latitude. REQUIRED with `lng` unless `place` is provided. */
  lat?: number;
  /** WGS-84 longitude. REQUIRED with `lat` unless `place` is provided. */
  lng?: number;
}

export interface RecallRequest {
  cell: string;
  bands?: string[];
  tslot?: number;
}

export interface RecallManyRequest {
  cells: string[];
  bands?: string[];
}

export interface RecallPolygonRequest {
  place?: string;
  polygon_bbox?: BBox;
  polygon_geojson?: Json;
  bands?: string[];
  max_cells?: number;
  cells_per_sqkm?: number;
  drill_on_water?: boolean;
}

export interface FindSimilarRequest {
  /** cell64 string OR `inline:[x,y,...]` literal vector. */
  key: string;
  k?: number;
  band?: string;
  mode?: "cosine" | "hamming" | "hamming_then_rerank";
}

export interface CompareRequest {
  a: string;
  b: string;
  family?: string;
}

export type ConsistencyPredicate =
  | { kind: "abs_diff_le"; threshold: number }
  | { kind: "abs_diff_lt"; threshold: number }
  | { kind: "cosine_ge"; threshold: number }
  | { kind: "cosine_gt"; threshold: number }
  | { kind: "l2_distance_le"; threshold: number };

export interface CompareBandsRequest {
  cell: string;
  a: string;
  b: string;
  tslot_a?: number;
  tslot_b?: number;
  predicate?: ConsistencyPredicate;
}

export interface TrajectoryRequest {
  cell: string;
  band: string;
  window: [number, number];
}

export interface DiffRequest {
  cell: string;
  band: string;
  tslot_a: number;
  tslot_b: number;
}

export interface QueryRegionRequest {
  geometry?: string;
  bbox?: BBox;
  max_cells?: number;
  bands?: string[];
  agg?: "mean" | "median" | "p90" | "vector_centroid";
}

export interface VerifyRequest {
  cell: string;
  claim: Json;
  mode?: "fast" | "resolve";
}

export interface AskRequest {
  q: string;
  place?: string;
  cell?: string;
  lat?: number;
  lng?: number;
  include_image?: boolean;
  verbose?: boolean;
}

export interface FetchRequest {
  cid?: string;
  cell?: string;
  band?: string;
  tslot?: number;
}

export interface BackfillRequest {
  cell: string;
  band: string;
  start_unix?: number;
  end_unix?: number;
  max_facts?: number;
}

export type IntentType =
  | "ask" | "where_is" | "what_is_here" | "is_like" | "did_change" | "find_like" | "confirm" | "area_over_time";

export interface IntentRequest {
  /** Defaults to `ask`. */
  type?: IntentType;
  /** The question in words. It goes out as `description`, which is the server's name for it. */
  q?: string;
  description?: string;
  place?: string;
  cell?: string;
  /** The other fields of the type, such as `band` and `window` for `did_change`. */
  [field: string]: unknown;
}

export interface FieldSeriesRequest {
  /** First day, `YYYY-MM-DD`. */
  start_date: string;
  /** Last day, `YYYY-MM-DD`. */
  end_date: string;
  /** Defaults to `ndvi`. */
  index?: string;
  /** A GeoJSON Polygon. Give this, `bbox` or `fields`. */
  geometry?: Json;
  bbox?: BBox;
  fields?: ReadonlyArray<{ id: string; geometry: Json }>;
  max_scenes?: number;
  min_support_px?: number;
  season?: boolean;
  /**
   * `short`, with `fields`: the newest `looks` of each field in a small signed
   * record, for a phone or a slow line. The full record is made too and named
   * in `full`. A node older than this form ignores it and sends the full
   * record; a short one has the schema `emem.field_series_short.v1`.
   */
  form?: "full" | "short";
  /** With `form: "short"`: the looks kept for each field, 1 to 96; default 12. */
  looks?: number;
}

export interface FieldBoundariesRequest {
  place?: string;
  polygon_bbox?: BBox;
  /** The most outlines to return. */
  max_features?: number;
  min_area_m2?: number;
  /** Settle outlines that overlap. */
  clean?: boolean;
  /** Draw the outlines with straighter edges. */
  regularize?: boolean;
}

export interface MemoryTokenRequest {
  cell: string;
  fact_cid: string;
}

export interface HeatSolveRequest {
  cell: string;
  hours_ahead?: number;
  diffusivity_m2_per_s?: number;
}

export interface WaveSolveRequest {
  coastal_cell: string;
  offshore_height_m: number;
  period_s: number;
  n_offshore_cells?: number;
}

export interface JepaPredictRequest {
  cell: string;
  band?: string;
  lookback_months?: number;
  forecast_horizon_months?: number;
}

export interface BoringQuery {
  lat?: number;
  lng?: number;
  place?: string;
}
