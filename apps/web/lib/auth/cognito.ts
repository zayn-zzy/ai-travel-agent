import { createHash, randomBytes, timingSafeEqual } from "node:crypto";

import { NextResponse } from "next/server";

export const ACCESS_TOKEN_COOKIE = "travel_planner_access_token";
export const AUTH_STATE_COOKIE = "travel_planner_auth_state";
export const PKCE_VERIFIER_COOKIE = "travel_planner_pkce_verifier";
export const AUTH_CALLBACK_PATH = "/api/auth/callback";
export const AFTER_LOGIN_PATH = "/trips/new";

const MAX_ACCESS_TOKEN_SECONDS = 3600;
const TRANSIENT_COOKIE_SECONDS = 10 * 60;
const CLIENT_ID_PATTERN = /^[A-Za-z0-9]{1,128}$/;
const ACCESS_TOKEN_PATTERN = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;

export type CognitoWebConfig = Readonly<{
  clientId: string;
  domain: URL;
  secureCookies: boolean;
  webOrigin: URL;
}>;

export function cognitoWebConfig(): CognitoWebConfig {
  const clientId = (
    process.env.TRAVEL_PLANNER_COGNITO_CLIENT_ID ??
    process.env.TRAVEL_PLANNER_COGNITO_AUDIENCE ??
    ""
  ).trim();
  if (!CLIENT_ID_PATTERN.test(clientId)) {
    throw new Error("Cognito public app client is not configured");
  }

  const domain = parseOrigin(process.env.TRAVEL_PLANNER_COGNITO_DOMAIN, {
    allowLocalHttp: false,
    allowPort: false,
    name: "Cognito domain",
  });
  const webOrigin = configuredWebOrigin();
  return {
    clientId,
    domain,
    secureCookies: webOrigin.protocol === "https:",
    webOrigin,
  };
}

export function configuredWebOrigin(): URL {
  return parseOrigin(
    process.env.TRAVEL_PLANNER_WEB_ORIGIN ??
      (process.env.NODE_ENV === "production" ? undefined : "http://127.0.0.1:3000"),
    { allowLocalHttp: true, allowPort: true, name: "web origin" },
  );
}

export function callbackUrl(config: CognitoWebConfig): URL {
  return new URL(AUTH_CALLBACK_PATH, config.webOrigin);
}

export function generateOAuthSecret(bytes = 32): string {
  return randomBytes(bytes).toString("base64url");
}

export function pkceChallenge(verifier: string): string {
  return createHash("sha256").update(verifier, "ascii").digest("base64url");
}

export function safeOAuthStateMatches(actual: string | null, expected: string | undefined): boolean {
  if (actual === null || expected === undefined || actual.length !== expected.length) {
    return false;
  }
  const actualBytes = Buffer.from(actual, "utf8");
  const expectedBytes = Buffer.from(expected, "utf8");
  return actualBytes.length === expectedBytes.length && timingSafeEqual(actualBytes, expectedBytes);
}

export function validAccessTokenResponse(value: unknown): value is Readonly<{
  access_token: string;
  expires_in: number;
  token_type: "Bearer";
}> {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.access_token === "string" &&
    value.access_token.length <= 4096 &&
    ACCESS_TOKEN_PATTERN.test(value.access_token) &&
    value.token_type === "Bearer" &&
    Number.isInteger(value.expires_in) &&
    typeof value.expires_in === "number" &&
    value.expires_in > 0 &&
    value.expires_in <= MAX_ACCESS_TOKEN_SECONDS
  );
}

export function setTransientCookie(
  response: NextResponse,
  config: CognitoWebConfig,
  name: typeof AUTH_STATE_COOKIE | typeof PKCE_VERIFIER_COOKIE,
  value: string,
): void {
  response.cookies.set({
    httpOnly: true,
    maxAge: TRANSIENT_COOKIE_SECONDS,
    name,
    path: AUTH_CALLBACK_PATH,
    sameSite: "lax",
    secure: config.secureCookies,
    value,
  });
}

export function clearTransientCookies(
  response: NextResponse,
  config: CognitoWebConfig,
): void {
  for (const name of [AUTH_STATE_COOKIE, PKCE_VERIFIER_COOKIE] as const) {
    response.cookies.set({
      httpOnly: true,
      maxAge: 0,
      name,
      path: AUTH_CALLBACK_PATH,
      sameSite: "lax",
      secure: config.secureCookies,
      value: "",
    });
  }
}

export function setAccessTokenCookie(
  response: NextResponse,
  config: CognitoWebConfig,
  token: string,
  expiresIn: number,
): void {
  response.cookies.set({
    httpOnly: true,
    maxAge: Math.min(expiresIn, MAX_ACCESS_TOKEN_SECONDS),
    name: ACCESS_TOKEN_COOKIE,
    path: "/",
    sameSite: "lax",
    secure: config.secureCookies,
    value: token,
  });
}

export function clearAccessTokenCookie(response: NextResponse, secure: boolean): void {
  response.cookies.set({
    httpOnly: true,
    maxAge: 0,
    name: ACCESS_TOKEN_COOKIE,
    path: "/",
    sameSite: "lax",
    secure,
    value: "",
  });
}

export function authenticationProblem(status: number, code: string, title: string): NextResponse {
  return NextResponse.json(
    {
      code,
      detail: title,
      instance: AUTH_CALLBACK_PATH,
      request_id: "unavailable",
      status,
      title,
      trace_id: "unavailable",
      type: `urn:ai-travel-planner:problem:${code}`,
    },
    {
      headers: {
        "Cache-Control": "no-store",
        "Content-Type": "application/problem+json",
      },
      status,
    },
  );
}

function parseOrigin(
  value: string | undefined,
  options: Readonly<{ allowLocalHttp: boolean; allowPort: boolean; name: string }>,
): URL {
  if (value === undefined || value.trim() === "") {
    throw new Error(`${options.name} is not configured`);
  }
  const url = new URL(value.trim());
  const isLocal = url.hostname === "localhost" || url.hostname === "127.0.0.1" || url.hostname === "[::1]";
  if (
    (url.protocol !== "https:" && !(options.allowLocalHttp && url.protocol === "http:" && isLocal)) ||
    url.username ||
    url.password ||
    (!options.allowPort && url.port !== "") ||
    (url.pathname !== "/" && url.pathname !== "") ||
    url.search ||
    url.hash
  ) {
    throw new Error(`${options.name} must be a trusted HTTPS origin`);
  }
  return url;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}
