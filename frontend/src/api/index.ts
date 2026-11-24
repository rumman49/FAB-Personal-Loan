import { httpApi, ApiError } from "./http";
import { snapshotApi } from "./snapshot";
import type { Api, DataSource, HealthResponse, Sourced } from "./types";

export type Mode = "auto" | "api" | "snapshot";
export const MODE: Mode = (import.meta.env.VITE_DATA_MODE as Mode) || "auto";

type Fn<K extends keyof Api> = Api[K] extends (...a: infer A) => Promise<infer R> ? (...a: A) => Promise<Sourced<R>> : never;
export type SourcedApi = { [K in keyof Api]: Fn<K> };

const wrap = <T,>(data: T, source: DataSource): Sourced<T> => ({ data, source });

/**
 * Uses the real backend first. Falls back to the labelled snapshot only when the endpoint is missing
 * (404 / not JSON) or the backend is unreachable. Real errors (500, timeout) are NOT hidden: they surface to the UI.
 */
function build(): SourcedApi {
  const out = {} as Record<string, unknown>;
  (Object.keys(httpApi) as (keyof Api)[]).forEach((key) => {
    out[key] = async (...args: unknown[]) => {
      const real = httpApi[key] as (...a: unknown[]) => Promise<unknown>;
      const snap = snapshotApi[key] as (...a: unknown[]) => Promise<unknown>;
      if (MODE === "snapshot") return wrap(await snap(...args), "snapshot");
      try {
        return wrap(await real(...args), "api");
      } catch (e) {
        // 0 = network error; 502/503/504 = dev proxy or gateway with nothing behind it.
        // A structured error (e.code, e.g. not_found / duplicate_document) is a real backend answer, never "endpoint missing".
        const missing = e instanceof ApiError && !e.code && [0, 404, 405, 502, 503, 504].includes(e.status);
        if (MODE === "auto" && missing && key !== "health") return wrap(await snap(...args), "snapshot");
        throw e;
      }
    };
  });
  return out as unknown as SourcedApi;
}

export const api = build();

/** Health is special: "unreachable" is a valid answer, not an error. */
export async function checkHealth(): Promise<Sourced<HealthResponse>> {
  if (MODE === "snapshot") return wrap(await snapshotApi.health(), "snapshot");
  try {
    // A bad/empty health reply counts as "not connected" too.
    const h = await httpApi.health();
    if (!h || typeof h.status !== "string") throw new Error("bad health reply");
    return wrap(h, "api");
  } catch {
    return wrap(await snapshotApi.health(), "snapshot");
  }
}
