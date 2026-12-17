// Thin client for the API gateway (/api/<service>/...). Every call carries the access token; an expired
// token is refreshed once with the refresh token, then the call is retried.
export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: any) {
    super(message);
  }
}

type Session = { access_token: string; refresh_token: string; user: any };
const KEY = "citycare.session";

export function loadSession(): Session | null {
  try { return JSON.parse(sessionStorage.getItem(KEY) || "null"); } catch { return null; }
}
export function saveSession(s: Session | null) {
  if (s) sessionStorage.setItem(KEY, JSON.stringify(s)); else sessionStorage.removeItem(KEY);
}

let onSignedOut: () => void = () => {};
export function setSignedOutHandler(fn: () => void) { onSignedOut = fn; }

async function refresh(): Promise<boolean> {
  const s = loadSession();
  if (!s?.refresh_token) return false;
  const r = await fetch("/api/identity/v1/auth/refresh", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ refresh_token: s.refresh_token }),
  });
  if (!r.ok) return false;
  const body = await r.json();
  saveSession({ ...s, access_token: body.access_token, refresh_token: body.refresh_token, user: body.user ?? s.user });
  return true;
}

export async function api<T = any>(path: string, opts: { method?: string; body?: any; query?: Record<string, any>;
  raw?: boolean; form?: FormData } = {}, retried = false): Promise<T> {
  const s = loadSession();
  const qs = opts.query ? "?" + new URLSearchParams(Object.entries(opts.query)
    .filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => [k, String(v)])) : "";
  const headers: Record<string, string> = {};
  if (s) headers.authorization = `Bearer ${s.access_token}`;
  if (opts.body !== undefined) headers["content-type"] = "application/json";
  const r = await fetch(`/api${path}${qs}`, {
    method: opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET"), headers,
    body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
  });
  if (r.status === 401 && s && !retried && !path.startsWith("/identity/v1/auth")) {
    if (await refresh()) return api(path, opts, true);
    saveSession(null);
    onSignedOut();
  }
  if (!r.ok) {
    let err: any = {};
    try { err = (await r.json()).error ?? {}; } catch { /* not JSON */ }
    throw new ApiError(r.status, err.code ?? "HTTP_ERROR", err.message ?? r.statusText, err.details);
  }
  if (opts.raw) return r as any;
  return (r.status === 204 ? null : await r.json()) as T;
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const hint: Record<string, string> = {
      SLOT_TAKEN: "Someone booked this slot a moment ago. Choose another time.",
      DUPLICATE_PATIENT: "A patient with the same name, date of birth and phone is already registered.",
      AUTH_FORBIDDEN: "Your role can't do this.",
      DEP_UNAVAILABLE: "A hospital system is temporarily unavailable. Try again shortly.",
      VALIDATION_ERROR: "Some fields need attention.",
    };
    const fields = Array.isArray(e.details) ? " " + e.details.map((d: any) => d.loc?.slice(-1)[0]).filter(Boolean).join(", ") : "";
    return (hint[e.code] ?? e.message) + (e.code === "VALIDATION_ERROR" ? fields : "");
  }
  return "Something went wrong. Check your connection and try again.";
}
