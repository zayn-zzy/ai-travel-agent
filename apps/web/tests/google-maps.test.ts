import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => {
  document.getElementById("travel-planner-google-maps")?.remove();
  delete window.google;
  delete window.__travelPlannerGoogleMapsReady;
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("Google Maps browser loader", () => {
  it("uses only the restricted public key, marker library, map ID, and async loading", async () => {
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_API_KEY", "public_browser_key_123456789");
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID", "public-map-id");
    vi.stubEnv("GOOGLE_MAPS_API_KEY", "server-secret-must-not-leak");
    const { loadGoogleMaps } = await import("@/features/plans/google-maps");

    const pending = loadGoogleMaps();
    const script = document.getElementById("travel-planner-google-maps") as HTMLScriptElement;
    const url = new URL(script.src);

    expect(url.origin).toBe("https://maps.googleapis.com");
    expect(url.searchParams.get("key")).toBe("public_browser_key_123456789");
    expect(url.searchParams.get("map_ids")).toBe("public-map-id");
    expect(url.searchParams.get("libraries")).toBe("marker");
    expect(url.searchParams.get("loading")).toBe("async");
    expect(url.searchParams.get("auth_referrer_policy")).toBe("origin");
    expect(script.src).not.toContain("server-secret-must-not-leak");

    script.onerror?.(new Event("error"));
    await expect(pending).rejects.toThrow("failed to load");
  });

  it("fails closed without a map ID before inserting a script", async () => {
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_API_KEY", "public_browser_key_123456789");
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID", "");
    const { loadGoogleMaps } = await import("@/features/plans/google-maps");

    await expect(loadGoogleMaps()).rejects.toThrow("map ID is unavailable");
    expect(document.getElementById("travel-planner-google-maps")).toBeNull();
  });

  it("rejects a stalled script after the bounded load timeout", async () => {
    vi.useFakeTimers();
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_API_KEY", "public_browser_key_123456789");
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_MAPS_MAP_ID", "public-map-id");
    const { loadGoogleMaps } = await import("@/features/plans/google-maps");

    const pending = loadGoogleMaps();
    const expectation = expect(pending).rejects.toThrow("did not finish loading");
    await vi.advanceTimersByTimeAsync(10_001);

    await expectation;
  });
});
