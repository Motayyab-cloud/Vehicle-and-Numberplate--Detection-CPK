/* Typed API client. All types come from src/api/types.ts, generated from the backend's
   OpenAPI schema (npm run gen:api). Do not hand-write API types. */
import createClient from "openapi-fetch";
import type { components, paths } from "./types";

export type S = components["schemas"];
export type RunOut = S["RunOut"];
export type RunStats = S["RunStats"];
export type RunSummary = S["RunSummary"];
export type ZoneRow = S["ZoneRow"];
export type SourcesOut = S["SourcesOut"];
export type SourceType = S["SourceSpec"]["type"];
export type SightingOut = S["SightingOut"];
export type SightingPage = S["SightingPage"];
export type PhotoOut = S["PhotoOut"];
export type SystemOut = S["SystemOut"];
export type HealthOut = S["HealthOut"];
export type UploadOut = S["UploadOut"];
export type WsMessage = S["WsStats"] | S["WsZoneRows"] | S["WsFinished"];

export const api = createClient<paths>({ baseUrl: "" });

/** {error, detail} from the backend, as an Error. */
export class ApiError extends Error {
  constructor(public status: number, public code: string, public detail: unknown) {
    super(ApiError.message(code, detail));
  }
  static message(code: string, detail: unknown): string {
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail
        .map((d) => (d && typeof d === "object" && "msg" in d ? `${(d as { loc?: unknown[] }).loc?.slice(1).join(".") ?? ""} ${(d as { msg: string }).msg}`.trim() : String(d)))
        .join("; ");
    }
    return code.replace(/_/g, " ");
  }
}

function toError(status: number, body: unknown): ApiError {
  const b = (body ?? {}) as { error?: string; detail?: unknown };
  return new ApiError(status, b.error ?? `http_${status}`, b.detail ?? null);
}

/** Unwrap an openapi-fetch result: data, or throw ApiError. */
export async function unwrap<T>(
  p: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await p;
  if (error !== undefined || !response.ok) throw toError(response.status, error);
  return data as T;
}

/** multipart/form-data POST (uploads, photo). */
export async function postForm<T>(url: string, form: FormData): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { method: "POST", body: form });
  } catch {
    throw new ApiError(0, "network", "The backend is not reachable.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) throw toError(res.status, body);
  return body as T;
}

export const runVideoUrl = (id: string) => `/api/runs/${id}/video.mjpg`;
export const runEventsUrl = (id: string) => {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}/api/runs/${id}/events`;
};
