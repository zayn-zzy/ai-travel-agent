import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  AFTER_LOGIN_PATH,
  authenticationProblem,
  AUTH_STATE_COOKIE,
  callbackUrl,
  clearTransientCookies,
  cognitoWebConfig,
  PKCE_VERIFIER_COOKIE,
  safeOAuthStateMatches,
  setAccessTokenCookie,
  validAccessTokenResponse,
} from "@/lib/auth/cognito";

const TOKEN_TIMEOUT_MS = 10_000;
const MAX_TOKEN_RESPONSE_BYTES = 64 * 1024;

/** Redeem one Cognito code after state and PKCE binding checks. */
export async function GET(request: NextRequest): Promise<NextResponse> {
  let config;
  try {
    config = cognitoWebConfig();
  } catch {
    return authenticationProblem(503, "authentication_unavailable", "Authentication is unavailable");
  }

  const state = request.nextUrl.searchParams.get("state");
  const code = request.nextUrl.searchParams.get("code");
  const expectedState = request.cookies.get(AUTH_STATE_COOKIE)?.value;
  const verifier = request.cookies.get(PKCE_VERIFIER_COOKIE)?.value;
  if (
    request.nextUrl.searchParams.has("error") ||
    !safeOAuthStateMatches(state, expectedState) ||
    code === null ||
    !/^[A-Za-z0-9._~-]{1,2048}$/.test(code) ||
    verifier === undefined ||
    !/^[A-Za-z0-9_-]{43,128}$/.test(verifier)
  ) {
    const response = authenticationProblem(400, "authentication_failed", "Authentication failed");
    clearTransientCookies(response, config);
    return response;
  }

  let tokenPayload: unknown;
  try {
    const tokenUrl = new URL("/oauth2/token", config.domain);
    const tokenResponse = await fetch(tokenUrl, {
      body: new URLSearchParams({
        client_id: config.clientId,
        code,
        code_verifier: verifier,
        grant_type: "authorization_code",
        redirect_uri: callbackUrl(config).toString(),
      }),
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
      },
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(TOKEN_TIMEOUT_MS),
    });
    const contentLength = tokenResponse.headers.get("content-length");
    const contentType = tokenResponse.headers.get("content-type")?.toLowerCase() ?? "";
    if (
      !tokenResponse.ok ||
      !contentType.startsWith("application/json") ||
      (contentLength !== null && Number(contentLength) > MAX_TOKEN_RESPONSE_BYTES)
    ) {
      throw new Error("invalid token response");
    }
    const text = await tokenResponse.text();
    if (Buffer.byteLength(text, "utf8") > MAX_TOKEN_RESPONSE_BYTES) {
      throw new Error("token response is too large");
    }
    tokenPayload = JSON.parse(text) as unknown;
  } catch {
    const response = authenticationProblem(503, "authentication_unavailable", "Authentication is unavailable");
    clearTransientCookies(response, config);
    return response;
  }

  if (!validAccessTokenResponse(tokenPayload)) {
    const response = authenticationProblem(502, "authentication_failed", "Authentication failed");
    clearTransientCookies(response, config);
    return response;
  }

  const response = NextResponse.redirect(new URL(AFTER_LOGIN_PATH, config.webOrigin), {
    status: 303,
  });
  response.headers.set("Cache-Control", "no-store");
  clearTransientCookies(response, config);
  setAccessTokenCookie(
    response,
    config,
    tokenPayload.access_token,
    tokenPayload.expires_in,
  );
  return response;
}
