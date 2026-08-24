"""FastAPI dependencies for authenticated Cognito principals."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from travel_planner.auth.security import (
    AccessTokenVerifier,
    AuthenticationUnavailable,
    CurrentPrincipal,
    InvalidAccessToken,
    build_cached_cognito_verifier,
)
from travel_planner.core.config import Settings
from travel_planner.core.errors import ApplicationError

_bearer_scheme = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="Amazon Cognito access token",
    scheme_name="CognitoBearer",
)


def get_access_token_verifier(request: Request) -> AccessTokenVerifier:
    """Return the bounded process-shared verifier for this application."""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, Settings):
        raise RuntimeError("Application settings are not configured")
    issuer = settings.cognito_issuer
    audience = settings.cognito_audience
    jwks_url = settings.cognito_jwks_url
    if issuer is None or audience is None or jwks_url is None:
        raise _authentication_unavailable()
    return build_cached_cognito_verifier(
        issuer=issuer,
        audience=audience,
        jwks_url=jwks_url,
        jwks_timeout_seconds=settings.cognito_jwks_timeout_seconds,
        jwks_cache_ttl_seconds=settings.cognito_jwks_cache_ttl_seconds,
        jwks_refresh_cooldown_seconds=settings.cognito_jwks_refresh_cooldown_seconds,
        jwks_max_keys=settings.cognito_jwks_max_keys,
        clock_skew_seconds=settings.cognito_clock_skew_seconds,
        max_token_lifetime_seconds=settings.cognito_max_token_lifetime_seconds,
    )


async def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    verifier: Annotated[AccessTokenVerifier, Depends(get_access_token_verifier)],
) -> CurrentPrincipal:
    """Authenticate one Cognito access token and expose only safe identity fields."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _authentication_required()
    try:
        return await verifier.verify(credentials.credentials)
    except InvalidAccessToken:
        raise _authentication_required() from None
    except AuthenticationUnavailable:
        raise _authentication_unavailable() from None


CurrentPrincipalDependency = Annotated[CurrentPrincipal, Depends(get_current_principal)]


def _authentication_required() -> HTTPException:
    return HTTPException(
        status_code=HTTPStatus.UNAUTHORIZED,
        detail="Unauthorized",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _authentication_unavailable() -> ApplicationError:
    return ApplicationError(
        status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        code="authentication_unavailable",
        title="Authentication unavailable",
        detail="Authentication is temporarily unavailable.",
    )
