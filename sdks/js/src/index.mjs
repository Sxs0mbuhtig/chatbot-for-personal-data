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
  constructor({ baseUrl = "http://127.0.0.1:8000", apiKey = null, clientTier = null, headers = {}, fetchImpl = null } = {}) {
    this.baseUrl = baseUrl;
    this.fetchImpl = fetchImpl ?? globalThis.fetch;
    if (typeof this.fetchImpl !== "function") {
      throw new TypeError("A fetch implementation is required");
    }
    this.defaultHeaders = {
      Accept: "application/json",
      ...headers,
    };
    if (apiKey) {
      this.defaultHeaders["X-API-Key"] = apiKey;
    }
    if (clientTier) {
      this.defaultHeaders["X-Client-Tier"] = clientTier;
    }
  }

  async request(method, path, { params = null, body = null, headers = {} } = {}) {
    const url = buildUrl(this.baseUrl, path, params);
    const reqHeaders = { ...this.defaultHeaders, ...headers };
    const init = { method, headers: reqHeaders };
    if (body !== null && body !== undefined) {
      reqHeaders["Content-Type"] = reqHeaders["Content-Type"] || "application/json";
      init.body = typeof body === "string" ? body : JSON.stringify(body);
    }

    const response = await this.fetchImpl(url, init);
    const rateLimit = extractRateLimitInfo(response.headers);
    let payload = {};
    try {
      payload = await response.json();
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
