"use client";

/** Same-origin calls to the API, with the tenant header and CSRF token it requires. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    message: string,
    /** The parsed error body, for endpoints that return state with a refusal. */
    readonly data: unknown = null,
  ) {
    super(message);
  }
}

function csrfToken(): string | undefined {
  const match = document.cookie.match(/(?:^|;\s*)__Host-pn-csrf=([A-Za-z0-9_-]{43})/);
  return match?.[1];
}

/** Any 401 means the session ended mid-use; the session provider shows it everywhere. */
export const SIGNED_OUT_EVENT = "pn:signed-out";

export function reportStatus(status: number): void {
  if (status === 401 && typeof window !== "undefined") window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
}

export async function api<T>(
  path: string,
  org: string,
  options: { method?: "GET" | "POST"; body?: unknown; idempotencyKey?: string } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { "X-Organization-ID": org, Accept: "application/json" };
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    const token = csrfToken();
    if (token) headers["X-CSRF-Token"] = token;
  }
  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  return parse<T>(response);
}

async function parse<T>(response: Response): Promise<T> {
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    reportStatus(response.status);
    const detail = (data as { detail?: unknown } | null)?.detail;
    const code =
      typeof detail === "object" && detail !== null ? (detail as { code?: string }).code : undefined;
    const message =
      typeof detail === "string" ? detail : code ?? `request failed (${response.status})`;
    throw new ApiError(response.status, code, message, data);
  }
  return data as T;
}

/** Header values must be printable ASCII; anything else in a file name becomes "_". */
export function headerSafe(value: string): string {
  return value.replace(/[^\x20-\x7e]/g, "_").slice(0, 255);
}

/** Uploads the file's bytes as the request body; the server checks them against the type. */
export async function uploadArtifact<T>(
  engagement: string,
  org: string,
  file: Blob,
  options: { mediaType: string; name: string; classification: string },
): Promise<T> {
  const headers: Record<string, string> = {
    "X-Organization-ID": org,
    Accept: "application/json",
    "Content-Type": options.mediaType,
    "X-Artifact-Name": headerSafe(options.name),
    "X-Artifact-Classification": options.classification,
  };
  const token = csrfToken();
  if (token) headers["X-CSRF-Token"] = token;
  const response = await fetch(`/v1/engagements/${engagement}/artifacts`, {
    method: "POST",
    headers,
    credentials: "same-origin",
    cache: "no-store",
    body: file,
  });
  return parse<T>(response);
}

export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function useOrg(search: URLSearchParams): string | null {
  const org = search.get("org");
  return org && UUID.test(org) ? org : null;
}


/** Fetches a file the API returns as an attachment and saves it; never rendered. */
export async function downloadFile(path: string, org: string, filename: string): Promise<void> {
  const response = await fetch(path, {
    headers: { "X-Organization-ID": org },
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    reportStatus(response.status);
    throw new ApiError(response.status, undefined, `download failed (${response.status})`);
  }
  const url = URL.createObjectURL(await response.blob());
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
