import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/api";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function mockFetch(apiStatus: number, apiBody: unknown = { detail: "x" }) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.startsWith("/api/")) return json(apiBody, apiStatus);
      const file = url.split("/snapshot/")[1];
      return json(JSON.parse(readFileSync(resolve(__dirname, "../../public/snapshot", file), "utf-8")));
    }),
  );
}
afterEach(() => vi.unstubAllGlobals());

describe("api layer fallback", () => {
  it("uses the real backend when it answers", async () => {
    mockFetch(200, []);
    const r = await api.facts();
    expect(r.source).toBe("api");
  });
  it.each([404, 502])("falls back to the labelled snapshot on HTTP %i", async (status) => {
    mockFetch(status);
    const r = await api.facts();
    expect(r.source).toBe("snapshot");
    expect(r.data).toHaveLength(95);
  });
  it("does NOT hide a real backend error (500)", async () => {
    mockFetch(500, { detail: "model crashed" });
    await expect(api.chat("hello")).rejects.toThrow("model crashed");
  });
});
