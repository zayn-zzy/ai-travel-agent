import { createHash } from "node:crypto";

import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { GET as completeLogin } from "@/app/api/auth/callback/route";
import { GET as startLogin } from "@/app/api/auth/login/route";
import { POST as logout } from "@/app/api/auth/logout/route";
import {
  ACCESS_TOKEN_COOKIE,
  AUTH_STATE_COOKIE,
  PKCE_VERIFIER_COOKIE,
} from "@/lib/auth/cognito";

const cognitoDomain = "https://travel-test.auth.ap-northeast-1.amazoncognito.com";
const webOrigin = "https://web.example";

beforeEach(() => {
  vi.stubEnv("TRAVEL_PLANNER_COGNITO_DOMAIN", cognitoDomain);
  vi.stubEnv("TRAVEL_PLANNER_COGNITO_CLIENT_ID", "publicclient123");
  vi.stubEnv("TRAVEL_PLANNER_WEB_ORIGIN", webOrigin);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("Cognito Authorization Code + PKCE routes", () => {
  it("starts managed login with state, S256 PKCE, and HttpOnly transient cookies", () => {
    const response = startLogin();
    const location = new URL(response.headers.get("location") ?? "");
    const state = response.cookies.get(AUTH_STATE_COOKIE)?.value;
    const verifier = response.cookies.get(PKCE_VERIFIER_COOKIE)?.value;

    expect(response.status).toBe(307);
    expect(location.origin).toBe(cognitoDomain);
    expect(location.pathname).toBe("/oauth2/authorize");
    expect(location.searchParams.get("response_type")).toBe("code");
    expect(location.searchParams.get("redirect_uri")).toBe(
      `${webOrigin}/api/auth/callback`,
    );
    expect(location.searchParams.get("state")).toBe(state);
    expect(location.searchParams.get("code_challenge_method")).toBe("S256");
    expect(location.searchParams.get("code_challenge")).toBe(
      createHash("sha256").update(verifier ?? "", "ascii").digest("base64url"),
    );
    expect(response.headers.getSetCookie().join(";")).toContain("HttpOnly");
    expect(response.headers.getSetCookie().join(";")).toContain("Secure");
    expect(response.headers.getSetCookie().join(";")).toContain("SameSite=lax");
  });

  it("accepts the documented loopback Web origin with its development port", () => {
    vi.stubEnv("TRAVEL_PLANNER_WEB_ORIGIN", "http://127.0.0.1:3000");

    const response = startLogin();

    expect(response.status).toBe(307);
    expect(new URL(response.headers.get("location") ?? "").searchParams.get("redirect_uri")).toBe(
      "http://127.0.0.1:3000/api/auth/callback",
    );
    expect(response.headers.getSetCookie().join(";")).not.toContain("Secure");
  });

  it("redeems a bound code and stores only the short-lived access token", async () => {
    const loginResponse = startLogin();
    const state = loginResponse.cookies.get(AUTH_STATE_COOKIE)?.value ?? "";
    const verifier = loginResponse.cookies.get(PKCE_VERIFIER_COOKIE)?.value ?? "";
    const fetchMock = vi.fn<typeof fetch>(async () =>
      Response.json({
        access_token: "header.payload.signature",
        expires_in: 3600,
        id_token: "must-not-be-stored",
        refresh_token: "must-not-be-stored",
        token_type: "Bearer",
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest(
      `${webOrigin}/api/auth/callback?code=authorization-code&state=${state}`,
      {
        headers: {
          Cookie: `${AUTH_STATE_COOKIE}=${state}; ${PKCE_VERIFIER_COOKIE}=${verifier}`,
        },
      },
    );

    const response = await completeLogin(request);

    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe(`${webOrigin}/trips/new`);
    expect(response.cookies.get(ACCESS_TOKEN_COOKIE)?.value).toBe("header.payload.signature");
    const setCookies = response.headers.getSetCookie().join(";");
    expect(setCookies).toContain("HttpOnly");
    expect(setCookies).toContain("SameSite=lax");
    expect(setCookies).not.toContain("must-not-be-stored");
    const [, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe(`${cognitoDomain}/oauth2/token`);
    const body = init?.body as URLSearchParams;
    expect(body.get("grant_type")).toBe("authorization_code");
    expect(body.get("code_verifier")).toBe(verifier);
  });

  it("rejects a mismatched state before contacting Cognito and consumes transient cookies", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const request = new NextRequest(
      `${webOrigin}/api/auth/callback?code=authorization-code&state=attacker-state`,
      {
        headers: {
          Cookie: `${AUTH_STATE_COOKIE}=expected-state; ${PKCE_VERIFIER_COOKIE}=${"a".repeat(64)}`,
        },
      },
    );

    const response = await completeLogin(request);

    expect(response.status).toBe(400);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(response.cookies.get(AUTH_STATE_COOKIE)?.value).toBe("");
    expect(response.cookies.get(PKCE_VERIFIER_COOKIE)?.value).toBe("");
  });

  it("clears the local token before redirecting through Cognito logout", () => {
    const request = new NextRequest(`${webOrigin}/api/auth/logout`, {
      headers: { Origin: webOrigin },
      method: "POST",
    });
    const response = logout(request);
    const location = new URL(response.headers.get("location") ?? "");

    expect(response.status).toBe(303);
    expect(location.origin).toBe(cognitoDomain);
    expect(location.pathname).toBe("/logout");
    expect(location.searchParams.get("logout_uri")).toBe(`${webOrigin}/`);
    expect(response.cookies.get(ACCESS_TOKEN_COOKIE)?.value).toBe("");
  });

  it("rejects cross-origin logout without clearing the session", () => {
    const request = new NextRequest(`${webOrigin}/api/auth/logout`, {
      headers: { Origin: "https://attacker.example" },
      method: "POST",
    });

    const response = logout(request);

    expect(response.status).toBe(403);
    expect(response.cookies.get(ACCESS_TOKEN_COOKIE)).toBeUndefined();
  });
});
