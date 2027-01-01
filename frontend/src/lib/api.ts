/** Typed client for the gateway's own API (same origin). Types mirror app/schemas.py. */

export interface Page<T> {
  items: T[];
  limit: number;
  offset: number;
  next_offset: number | null;
}

export interface Quake {
  id: number;
  source: string;
  occurred_at: string;
  magnitude: number;
  magnitude_type: string;
  depth_km: number;
  latitude: number;
  longitude: number;
  location: string;
  province: string | null;
  district: string | null;
}

/** Rates are decimal strings: TRY per `unit` of the currency. */
export interface FxRate {
  currency_code: string;
  name_tr: string;
  name_en: string;
  unit: number;
  forex_buying: string | null;
  forex_selling: string | null;
  banknote_buying: string | null;
  banknote_selling: string | null;
}

export interface FxBulletin {
  source: string;
  bulletin_date: string;
  bulletin_no: string | null;
  rates: FxRate[];
}

export interface FxPoint {
  bulletin_date: string;
  forex_buying: string | null;
  forex_selling: string | null;
}

export interface FxHistory {
  source: string;
  currency_code: string;
  unit: number | null;
  items: FxPoint[];
}

export type AqiCategory =
  | "good"
  | "moderate"
  | "unhealthy_for_sensitive"
  | "unhealthy"
  | "very_unhealthy"
  | "hazardous";

export interface AirReading {
  measured_at: string;
  pm10: number | null;
  so2: number | null;
  o3: number | null;
  no2: number | null;
  co: number | null;
  aqi: number | null;
  dominant_pollutant: string | null;
  category: AqiCategory | null;
}

export interface AirStation {
  id: number;
  name: string;
  address: string | null;
  latitude: number;
  longitude: number;
  latest: AirReading | null;
}

export interface AirReadings {
  station: AirStation;
  items: AirReading[];
}

export type SourceHealth = "ok" | "degraded" | "stale" | "circuit_open" | "never_run";

export interface Source {
  name: string;
  title: string;
  attribution: string;
  homepage: string;
  interval_seconds: number;
  notes: string[];
  health: SourceHealth;
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_record_count: number | null;
}

export interface User {
  id: number;
  email: string;
  created_at: string;
  active_api_keys: number;
  max_api_keys: number;
  limits: Record<string, number>;
}

export interface Session {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
}

export interface ApiKey {
  id: number;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface CreatedApiKey extends ApiKey {
  key: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    readonly retryAfter: number | null,
  ) {
    super(detail);
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  token?: string | null;
  signal?: AbortSignal;
}

/** The API answers errors as RFC 9457 problem details; validation problems list fields. */
interface Problem {
  detail?: unknown;
  errors?: { msg?: unknown }[];
}

export function detailOf(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const problem = body as Problem;
  const first = problem.errors?.[0]?.msg;
  if (typeof first === "string") return first;
  return typeof problem.detail === "string" ? problem.detail : fallback;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.token) headers.Authorization = `Bearer ${options.token}`;

  const response = await fetch(path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal: options.signal,
    credentials: "omit",
  });

  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const retry = response.headers.get("Retry-After");
    throw new ApiError(
      response.status,
      detailOf(body, response.statusText || `HTTP ${response.status}`),
      retry ? Number(retry) : null,
    );
  }
  return body as T;
}

export function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}
