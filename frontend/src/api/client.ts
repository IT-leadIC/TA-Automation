/**
 * Minimal API client for /api/v1.
 *
 * - Cookies carry the session (HttpOnly) — the SPA never sees or stores a token.
 * - State-changing requests echo the CSRF cookie in X-CSRF-Token (double-submit).
 * - Errors arrive as RFC 9457 problem+json and are raised as ApiError.
 */
import type { components } from "./schema";

export type Schemas = components["schemas"];

const BASE = "/api/v1";
const CSRF_COOKIE = "lr_csrf";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly title: string;
  readonly detail?: string;
  readonly correlationId?: string;
  /** Password-policy problems, when code === "weak_password". */
  readonly problems: string[];
  /** Field errors, when code === "validation_error". */
  readonly fieldErrors: { loc: string[]; msg: string }[];
  /** The full problem body, for error-specific details (e.g. duplicate matches). */
  readonly body: Record<string, unknown>;

  constructor(status: number, body: Record<string, unknown> | null) {
    const title = (body?.title as string) ?? "Request failed";
    super((body?.detail as string) ?? title);
    this.status = status;
    this.code = (body?.code as string) ?? `http_${status}`;
    this.title = title;
    this.detail = body?.detail as string | undefined;
    this.correlationId = body?.correlation_id as string | undefined;
    this.problems = Array.isArray(body?.problems) ? (body.problems as string[]) : [];
    this.fieldErrors = Array.isArray(body?.errors) ? (body.errors as ApiError["fieldErrors"]) : [];
    this.body = body ?? {};
  }

  /** One sentence suitable for showing to the user. */
  get userMessage(): string {
    if (this.code === "network_error") return "Cannot reach the server. Check your connection and try again.";
    return this.detail && this.detail !== this.title ? this.detail : this.title;
  }
}

export function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

async function ensureCsrf(): Promise<string> {
  let token = readCookie(CSRF_COOKIE);
  if (!token) {
    await fetch(`${BASE}/auth/csrf`, { credentials: "same-origin" });
    token = readCookie(CSRF_COOKIE);
  }
  return token ?? "";
}

type Method = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

export async function api<T = void>(method: Method, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = await ensureCsrf();

  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, { code: "network_error", title: "Network error" });
  }

  if (res.status === 204 || res.status === 202) return undefined as T;
  const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}

/** Multipart file upload (the browser sets the boundary header itself). */
export async function apiUpload<T>(path: string, file: File, field = "file"): Promise<T> {
  const form = new FormData();
  form.append(field, file);
  return apiForm<T>(path, form);
}

/** POST multipart form data (several files, or files with other fields). */
export async function apiForm<T>(path: string, form: FormData): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json", "X-CSRF-Token": await ensureCsrf() },
      body: form,
    });
  } catch {
    throw new ApiError(0, { code: "network_error", title: "Network error" });
  }
  const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}

/** URL for a file download; the session cookie authorises it. */
export const downloadUrl = (path: string) => `${BASE}${path}`;
