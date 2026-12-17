export interface RateLimitInfo {
  tier: string | null;
  limit: number | null;
  remaining: number | null;
  burstLimit: number | null;
  burstRemaining: number | null;
  retryAfter: number | null;
}

export interface ApiErrorPayload {
  code?: string;
  message?: string;
  detail?: unknown;
}

export interface QueryEnvelope<T = unknown> {
  outcome: string | null;
  reason: string | null;
  data: T | null;
  error: ApiErrorPayload | null;
  statusCode: number;
  rateLimit: RateLimitInfo;
  raw: Record<string, unknown>;
}

export interface PinOptions {
  corpusVersion?: string | null;
  snapshotId?: string | null;
}

export interface KmLexiconClientOptions extends PinOptions {
  baseUrl?: string;
  apiKey?: string | null;
  clientTier?: string | null;
  headers?: Record<string, string>;
  fetchImpl?: typeof fetch;
}

export interface RequestOptions extends PinOptions {
  params?: Record<string, string | number | boolean | null | undefined> | null;
  body?: unknown;
  headers?: Record<string, string>;
}

export interface NormalizeQueryOptions {
  lang?: "km" | "th" | "lo" | "vi" | "en" | string;
  toneSensitive?: boolean;
  preserveZw?: boolean;
}

export interface SafeTruncateOptions {
  ellipsis?: string;
  locale?: string;
}

export function extractRateLimitInfo(headers?: Headers | null): RateLimitInfo;

export function buildPinHeaders(options?: PinOptions): Record<string, string>;

export declare function normalizeQuery(text: string, options?: NormalizeQueryOptions): string;

export declare function safeTruncate(
  text: string,
  maxGraphemes: number,
  options?: SafeTruncateOptions
): string;

export class KmLexiconError extends Error {
  readonly statusCode: number | null;
  readonly envelope: QueryEnvelope | null;
  readonly rateLimit: RateLimitInfo;

  constructor(
    message: string,
    options?: {
      statusCode?: number | null;
      envelope?: QueryEnvelope | null;
      rateLimit?: RateLimitInfo | null;
    }
  );
}

export class KmLexiconClient {
  readonly baseUrl: string;
  readonly corpusVersion: string | null;
  readonly snapshotId: string | null;
  readonly fetchImpl: typeof fetch;
  readonly defaultHeaders: Record<string, string>;

  constructor(options?: KmLexiconClientOptions);

  request<T = unknown>(method: string, path: string, options?: RequestOptions): Promise<QueryEnvelope<T>>;
  search<T = unknown>(q: string, params?: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  getEntry<T = unknown>(term: string, params?: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  createEntry<T = unknown>(payload: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  searchCognates<T = unknown>(q: string, params?: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  getEtymologyLineage<T = unknown>(
    targetId: number | string,
    params?: Record<string, unknown>
  ): Promise<QueryEnvelope<T>>;
  createEtymologyRoot<T = unknown>(payload: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  createEtymologyEdge<T = unknown>(payload: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  multilingual<T = unknown>(payload: Record<string, unknown>): Promise<QueryEnvelope<T>>;
  translate<T = unknown>(
    q: string,
    targetLang: string,
    params?: Record<string, unknown>
  ): Promise<QueryEnvelope<T>>;
}
