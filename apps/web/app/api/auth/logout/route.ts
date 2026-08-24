import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  authenticationProblem,
  clearAccessTokenCookie,
  cognitoWebConfig,
  configuredWebOrigin,
} from "@/lib/auth/cognito";

/** Clear the local token and continue through Cognito managed logout. */
export function POST(request: NextRequest): NextResponse {
  let webOrigin: URL;
  try {
    webOrigin = configuredWebOrigin();
  } catch {
    return authenticationProblem(503, "authentication_unavailable", "Authentication is unavailable");
  }
  if (request.headers.get("origin") !== webOrigin.origin) {
    return authenticationProblem(403, "csrf_check_failed", "Request origin is not allowed");
  }

  try {
    const config = cognitoWebConfig();
    const logoutUrl = new URL("/logout", config.domain);
    logoutUrl.search = new URLSearchParams({
      client_id: config.clientId,
      logout_uri: config.webOrigin.toString(),
    }).toString();
    const response = NextResponse.redirect(logoutUrl, { status: 303 });
    response.headers.set("Cache-Control", "no-store");
    clearAccessTokenCookie(response, config.secureCookies);
    return response;
  } catch {
    const response = authenticationProblem(503, "authentication_unavailable", "Authentication is unavailable");
    clearAccessTokenCookie(response, webOrigin.protocol === "https:");
    return response;
  }
}
