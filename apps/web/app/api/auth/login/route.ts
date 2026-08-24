import { NextResponse } from "next/server";

import {
  authenticationProblem,
  AUTH_STATE_COOKIE,
  callbackUrl,
  cognitoWebConfig,
  generateOAuthSecret,
  PKCE_VERIFIER_COOKIE,
  pkceChallenge,
  setTransientCookie,
} from "@/lib/auth/cognito";

/** Start Cognito managed login with Authorization Code + PKCE. */
export function GET(): NextResponse {
  try {
    const config = cognitoWebConfig();
    const state = generateOAuthSecret();
    const verifier = generateOAuthSecret(64);
    const authorizeUrl = new URL("/oauth2/authorize", config.domain);
    authorizeUrl.search = new URLSearchParams({
      client_id: config.clientId,
      code_challenge: pkceChallenge(verifier),
      code_challenge_method: "S256",
      redirect_uri: callbackUrl(config).toString(),
      response_type: "code",
      scope: "openid",
      state,
    }).toString();

    const response = NextResponse.redirect(authorizeUrl);
    response.headers.set("Cache-Control", "no-store");
    setTransientCookie(response, config, AUTH_STATE_COOKIE, state);
    setTransientCookie(response, config, PKCE_VERIFIER_COOKIE, verifier);
    return response;
  } catch {
    return authenticationProblem(503, "authentication_unavailable", "Authentication is unavailable");
  }
}
