import type {
  CreateMusicJobRequest,
  CreateMusicJobResponse,
  ErrorResponse,
  HealthResponse,
  JobStatusResponse,
  MusicManifest,
  ReadyResponse,
} from "../types/api";

const STORAGE_BASE_URL_KEY = "moodsync_api_base_url";
const STORAGE_AUTH_TOKEN_KEY = "moodsync_api_auth_token";
const ENV_BACKEND_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim() || "";
const FALLBACK_DISPLAY_BACKEND_URL = "http://127.0.0.1:8090";

export class ApiClientError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly retryable: boolean;
  public readonly details?: unknown;

  constructor(
    message: string,
    {
      status,
      code = "API_ERROR",
      retryable = false,
      details,
    }: { status: number; code?: string; retryable?: boolean; details?: unknown }
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.details = details;
  }
}

export function isUsingDevProxy(): boolean {
  if (typeof window === "undefined") return false;
  const saved = getSavedBaseUrl();
  if (saved) return false;
  if (ENV_BACKEND_URL) return false;
  const host = window.location.hostname;
  return host === "127.0.0.1" || host === "localhost";
}

function getSavedBaseUrl(): string {
  try {
    return (localStorage.getItem(STORAGE_BASE_URL_KEY) || "").trim().replace(/\/+$/, "");
  } catch {
    return "";
  }
}

export function getApiBaseUrl(): string {
  const saved = getSavedBaseUrl();
  if (saved) return saved;
  if (ENV_BACKEND_URL) return ENV_BACKEND_URL.replace(/\/+$/, "");
  // Empty string routes cleanly through Vite's same-origin proxy in dev/preview,
  // avoiding cross-origin CORS blocks on health checks and Web Audio AnalyserNode.
  if (typeof window !== "undefined" && (window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost")) {
    return "";
  }
  return FALLBACK_DISPLAY_BACKEND_URL;
}

export function getDisplayBackendTarget(): string {
  const configured = getApiBaseUrl();
  return configured || `${FALLBACK_DISPLAY_BACKEND_URL} (via Studio Proxy)`;
}

export function setApiBaseUrl(url: string): void {
  const cleaned = url.trim().replace(/\/+$/, "");
  if (cleaned) {
    localStorage.setItem(STORAGE_BASE_URL_KEY, cleaned);
  } else {
    localStorage.removeItem(STORAGE_BASE_URL_KEY);
  }
}

export function getApiAuthToken(): string {
  try {
    return localStorage.getItem(STORAGE_AUTH_TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function setApiAuthToken(token: string): void {
  const cleaned = token.trim();
  if (cleaned) {
    localStorage.setItem(STORAGE_AUTH_TOKEN_KEY, cleaned);
  } else {
    localStorage.removeItem(STORAGE_AUTH_TOKEN_KEY);
  }
}

function createCorrelationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `ms-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function buildHeaders(extra?: Record<string, string>, includeCorrelation = true): HeadersInit {
  const headers: Record<string, string> = { ...extra };
  if (includeCorrelation) {
    headers["X-Correlation-Id"] = createCorrelationId();
  }
  const token = getApiAuthToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

async function parseErrorResponse(res: Response): Promise<ApiClientError> {
  try {
    const data = (await res.json()) as Partial<ErrorResponse>;
    if (data?.error) {
      return new ApiClientError(data.error.message || `HTTP ${res.status}`, {
        status: res.status,
        code: data.error.code || "API_ERROR",
        retryable: Boolean(data.error.retryable),
        details: data.error.details,
      });
    }
  } catch {
    // Fallback to HTTP status message
  }
  return new ApiClientError(`Request failed with HTTP ${res.status} (${res.statusText || "Error"})`, {
    status: res.status,
    code: `HTTP_${res.status}`,
    retryable: res.status >= 500 || res.status === 429,
  });
}

/**
 * Resolves relative paths or backend-generated `http://127.0.0.1:8090/api/...` URLs.
 * When using the same-origin Vite studio proxy (getApiBaseUrl() === ""), rewrites local
 * `/api/...` URLs to same-origin paths so audio streaming & Web Audio AnalyserNode
 * avoid CORS tainting.
 */
export function resolveBackendUrl(pathOrUrl: string): string {
  const base = getApiBaseUrl();
  if (/^https?:\/\//i.test(pathOrUrl)) {
    try {
      const parsed = new URL(pathOrUrl);
      if (
        base === "" &&
        (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost") &&
        (parsed.pathname.startsWith("/api/") || parsed.pathname === "/health" || parsed.pathname === "/ready")
      ) {
        return `${parsed.pathname}${parsed.search}`;
      }
    } catch {
      // Leave malformed URL unchanged
    }
    return pathOrUrl;
  }
  const normalizedPath = pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`;
  return base ? `${base}${normalizedPath}` : normalizedPath;
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs = 10000
): Promise<Response> {
  if (init.signal) {
    return fetch(url, init);
  }
  const controller = new AbortController();
  const id = globalThis.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } finally {
    globalThis.clearTimeout(id);
  }
}

export const moodSyncApi = {
  async getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    // Keep /health a simple GET without custom headers so direct cross-origin checks avoid unnecessary preflight
    const res = await fetchWithTimeout(
      resolveBackendUrl("/health"),
      { method: "GET", headers: buildHeaders(undefined, false), signal },
      5000
    );
    if (!res.ok) throw await parseErrorResponse(res);
    return (await res.json()) as HealthResponse;
  },

  async getReady(signal?: AbortSignal): Promise<ReadyResponse> {
    const res = await fetchWithTimeout(
      resolveBackendUrl("/ready"),
      { method: "GET", headers: buildHeaders(undefined, false), signal },
      5000
    );
    const payload = (await res.json()) as ReadyResponse;
    if (!res.ok && res.status !== 503) {
      throw await parseErrorResponse(res);
    }
    return payload;
  },

  async createMusicJob(
    body: CreateMusicJobRequest,
    idempotencyKey?: string,
    signal?: AbortSignal
  ): Promise<CreateMusicJobResponse> {
    const extra: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (idempotencyKey) {
      extra["Idempotency-Key"] = idempotencyKey;
    }
    const res = await fetchWithTimeout(
      resolveBackendUrl("/api/v1/music/jobs"),
      {
        method: "POST",
        headers: buildHeaders(extra, true),
        body: JSON.stringify(body),
        signal,
      },
      15000
    );
    if (!res.ok) throw await parseErrorResponse(res);
    return (await res.json()) as CreateMusicJobResponse;
  },

  async getJobStatus(jobId: string, signal?: AbortSignal): Promise<JobStatusResponse> {
    const res = await fetchWithTimeout(
      resolveBackendUrl(`/api/v1/jobs/${encodeURIComponent(jobId)}`),
      { method: "GET", headers: buildHeaders(undefined, true), signal },
      10000
    );
    if (!res.ok) throw await parseErrorResponse(res);
    return (await res.json()) as JobStatusResponse;
  },

  async retryJob(jobId: string, signal?: AbortSignal): Promise<CreateMusicJobResponse> {
    const res = await fetchWithTimeout(
      resolveBackendUrl(`/api/v1/jobs/${encodeURIComponent(jobId)}/retry`),
      { method: "POST", headers: buildHeaders(undefined, true), signal },
      15000
    );
    if (!res.ok) throw await parseErrorResponse(res);
    return (await res.json()) as CreateMusicJobResponse;
  },

  async getManifest(manifestUrl: string, signal?: AbortSignal): Promise<MusicManifest> {
    const res = await fetchWithTimeout(
      resolveBackendUrl(manifestUrl),
      { method: "GET", headers: buildHeaders(undefined, true), signal },
      10000
    );
    if (!res.ok) throw await parseErrorResponse(res);
    return (await res.json()) as MusicManifest;
  },

  async downloadArtifact(artifactUrl: string, filename: string): Promise<void> {
    const resolved = resolveBackendUrl(artifactUrl);
    const token = getApiAuthToken();
    const res = await fetch(resolved, {
      method: "GET",
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!res.ok) throw await parseErrorResponse(res);
    const blob = await res.blob();
    const blobUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 1500);
  },
};
