const ZERO_WIDTH_RE = /[\u200b\u200c\u200d]/g;
const VI_TONE_MARKS_RE = /[\u0300\u0301\u0303\u0309\u0323]/g;

function parseIntHeader(headers, name) {
  if (!headers || typeof headers.get !== "function") return null;
  const raw = headers.get(name);
  if (raw === null || raw === undefined || String(raw).trim() === "") return null;
  const parsed = Number.parseInt(String(raw).trim(), 10);
  return Number.isNaN(parsed) ? null : parsed;
}

export function extractRateLimitInfo(headers) {
  const tierRaw = headers && typeof headers.get === "function" ? headers.get("X-RateLimit-Tier") : null;
  return {
    tier: tierRaw && String(tierRaw).trim() ? String(tierRaw).trim() : null,
    limit: parseIntHeader(headers, "X-RateLimit-Limit"),
    remaining: parseIntHeader(headers, "X-RateLimit-Remaining"),
    burstLimit: parseIntHeader(headers, "X-RateLimit-Burst-Limit"),
    burstRemaining: parseIntHeader(headers, "X-RateLimit-Burst-Remaining"),
    retryAfter: parseIntHeader(headers, "Retry-After"),
  };
}

export function buildPinHeaders({ corpusVersion = null, snapshotId = null } = {}) {
  const pinHeaders = {};
  if (corpusVersion) {
    pinHeaders["X-Corpus-Version"] = String(corpusVersion);
  }
  if (snapshotId) {
    pinHeaders["X-Snapshot-Id"] = String(snapshotId);
  }
  return pinHeaders;
}

/**
 * Normalize query text across km, th, lo, vi, and en without breaking ZWSP or Vietnamese tone rules.
 * @param {string} text
 * @param {{ lang?: string, toneSensitive?: boolean, preserveZw?: boolean }} [options]
 * @returns {string}
 */
export function normalizeQuery(text, options = {}) {
  if (!text) return "";
  const {
    lang = "km",
    toneSensitive = true,
    preserveZw = true,
  } = options;

  let normalized = String(text).normalize("NFC");
  if (!preserveZw) {
    normalized = normalized.replace(ZERO_WIDTH_RE, "");
  }
  if (String(lang).toLowerCase().startsWith("vi") && !toneSensitive) {
    normalized = normalized
      .normalize("NFD")
      .replace(VI_TONE_MARKS_RE, "")
      .normalize("NFC");
  }
  return normalized.trim();
}

/**
 * Truncate text cleanly by grapheme clusters using Intl.Segmenter when available.
 * @param {string} text
 * @param {number} maxGraphemes
 * @param {{ ellipsis?: string, locale?: string }} [options]
 * @returns {string}
 */
export function safeTruncate(text, maxGraphemes, options = {}) {
  if (!text || maxGraphemes <= 0) return "";
  const { ellipsis = "…", locale = undefined } = options;
  const input = String(text);

  let clusters;
  if (typeof Intl !== "undefined" && typeof Intl.Segmenter === "function") {
    const segmenter = new Intl.Segmenter(locale, { granularity: "grapheme" });
    clusters = Array.from(segmenter.segment(input), (s) => s.segment);
  } else {
    clusters = Array.from(input);
  }

  if (clusters.length <= maxGraphemes) {
    return clusters.join("");
  }
  return `${clusters.slice(0, maxGraphemes).join("")}${ellipsis}`;
}

export class KmLexiconError extends Error {
  constructor(message, { statusCode = null, envelope = null, rateLimit = null } = {}) {
    super(message);
    this.name = "KmLexiconError";
    this.statusCode = statusCode;
    this.envelope = envelope;
    this.rateLimit = rateLimit ?? envelope?.rateLimit ?? extractRateLimitInfo(null);
  }
}

function buildUrl(baseUrl, path, params) {
  const cleanBase = String(baseUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const url = new URL(`${cleanBase}${cleanPath}`);
  if (params && typeof params === "object") {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null) {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url.toString();
}

export class KmLexiconClient {
  constructor({
    baseUrl = "http://127.0.0.1:8000",
    apiKey = null,
    clientTier = null,
    corpusVersion = null,
    snapshotId = null,
    headers = {},
    fetchImpl = null,
  } = {}) {
    this.baseUrl = baseUrl;
    this.corpusVersion = corpusVersion ?? null;
    this.snapshotId = snapshotId ?? null;
    this.fetchImpl = fetchImpl ?? globalThis.fetch;
    if (typeof this.fetchImpl !== "function") {
      throw new TypeError("A fetch implementation is required");
    }
    this.defaultHeaders = {
      Accept: "application/json",
      ...buildPinHeaders({ corpusVersion: this.corpusVersion, snapshotId: this.snapshotId }),
      ...headers,
    };
    if (apiKey) {
      this.defaultHeaders["X-API-Key"] = apiKey;
    }
    if (clientTier) {
      this.defaultHeaders["X-Client-Tier"] = clientTier;
    }
  }

  async request(method, path, { params = null, body = null, headers = {}, corpusVersion = null, snapshotId = null } = {}) {
    const url = buildUrl(this.baseUrl, path, params);
    const reqHeaders = {
      ...this.defaultHeaders,
      ...buildPinHeaders({ corpusVersion, snapshotId }),
      ...headers,
    };
    const init = { method, headers: reqHeaders };
    if (body !== null && body !== undefined) {
      reqHeaders["Content-Type"] = reqHeaders["Content-Type"] || "application/json";
      init.body = typeof body === "string" ? body : JSON.stringify(body);
    }

    const response = await this.fetchImpl(url, init);
    const rateLimit = extractRateLimitInfo(response.headers);
    let payload = {};
    try {
      if (typeof response.json === "function") {
        payload = await response.json();
      } else if (typeof response.text === "function") {
        const rawText = await response.text();
        payload = rawText ? JSON.parse(rawText) : {};
      }
    } catch {
      payload = {};
    }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      payload = { data: payload };
    }

    const envelope = {
      outcome: payload.outcome ?? null,
      reason: payload.reason ?? null,
      data: payload.data ?? null,
      error: payload.error && typeof payload.error === "object" ? payload.error : null,
      statusCode: response.status,
      rateLimit,
      raw: payload,
    };

    if (response.status === 429 || envelope.outcome === "rate-limited") {
      const msg = envelope.error?.message || `Rate limit exceeded (HTTP ${response.status})`;
      throw new KmLexiconError(msg, { statusCode: response.status, envelope, rateLimit });
    }

    if (response.status >= 400 || envelope.error !== null) {
      const msg = envelope.error?.message || `API request failed (HTTP ${response.status})`;
      throw new KmLexiconError(msg, { statusCode: response.status, envelope, rateLimit });
    }

    return envelope;
  }

  search(q, params = {}) {
    return this.request("GET", "/api/v1/dictionary/search", { params: { q, ...params } });
  }

  getEntry(term, params = {}) {
    return this.request("GET", `/api/v1/dictionary/${encodeURIComponent(term)}`, { params });
  }

  createEntry(payload) {
    return this.request("POST", "/api/v1/dictionary", { body: payload });
  }

  searchCognates(q, params = {}) {
    return this.request("GET", "/api/cognates/search", { params: { q, ...params } });
  }

  getEtymologyLineage(targetId, params = {}) {
    return this.request("GET", `/api/v1/etymology/lineage/${encodeURIComponent(targetId)}`, { params });
  }

  createEtymologyRoot(payload) {
    return this.request("POST", "/api/v1/etymology/roots", { body: payload });
  }

  createEtymologyEdge(payload) {
    return this.request("POST", "/api/v1/etymology/edges", { body: payload });
  }

  multilingual(payload) {
    return this.request("POST", "/api/v1/multilingual", { body: payload });
  }

  translate(q, targetLang, params = {}) {
    return this.request("GET", "/api/v1/translate", {
      params: { q, target_lang: targetLang, ...params },
    });
  }
}
