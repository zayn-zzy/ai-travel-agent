"""Security tests for the Cognito current-principal HTTP dependency."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from fastapi.testclient import TestClient

from travel_planner.api.dependencies.auth import (
    CurrentPrincipalDependency,
    get_access_token_verifier,
)
from travel_planner.api.errors import PROBLEM_MEDIA_TYPE
from travel_planner.auth.security import (
    AuthenticationUnavailable,
    CurrentPrincipal,
    InvalidAccessToken,
)
from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.observability.logging import configure_logging

if TYPE_CHECKING:
    from fastapi import FastAPI

ISSUER = "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_TESTPOOL"


class AcceptingVerifier:
    """Fake verifier that exposes no token material through its principal."""

    async def verify(self, token: str) -> CurrentPrincipal:
        assert token == "signed-test-access-token"
        return CurrentPrincipal(
            sub="cognito-subject",
            username="traveler",
            scopes=frozenset({"trips:read"}),
        )


class RejectingVerifier:
    """Fake invalid-token result used to test the public error boundary."""

    async def verify(self, token: str) -> CurrentPrincipal:
        assert token
        raise InvalidAccessToken


class UnavailableVerifier:
    """Fake JWKS outage used without any external request."""

    async def verify(self, token: str) -> CurrentPrincipal:
        assert token
        raise AuthenticationUnavailable


def test_current_principal_requires_bearer_and_exposes_openapi_scheme() -> None:
    """Protected endpoints advertise Bearer JWT and return only the verified principal."""
    app = _protected_app(AcceptingVerifier())

    with TestClient(app) as client:
        missing = client.get("/_test/principal")
        accepted = client.get(
            "/_test/principal",
            headers={"Authorization": "Bearer signed-test-access-token"},
        )

    assert missing.status_code == 401
    assert missing.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert missing.headers["www-authenticate"] == "Bearer"
    assert missing.json()["code"] == "http_401"
    assert accepted.status_code == 200
    assert accepted.json() == {
        "scopes": ["trips:read"],
        "sub": "cognito-subject",
        "username": "traveler",
    }
    operation = app.openapi()["paths"]["/_test/principal"]["get"]
    assert operation["security"] == [{"CognitoBearer": []}]
    scheme = app.openapi()["components"]["securitySchemes"]["CognitoBearer"]
    assert scheme == {
        "type": "http",
        "description": "Amazon Cognito access token",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }


def test_invalid_token_is_absent_from_problem_response_and_structured_logs() -> None:
    """An invalid bearer value never reaches RFC 9457 detail or logs."""
    settings = _settings()
    app = _protected_app(RejectingVerifier(), settings=settings)
    output = io.StringIO()
    secret_token = "never-log-or-return-this-access-token"
    configure_logging(settings, stream=output)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/_test/principal",
                headers={"Authorization": f"Bearer {secret_token}"},
            )
    finally:
        configure_logging(settings)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Unauthorized"
    assert secret_token not in response.text
    assert secret_token not in output.getvalue()


def test_jwks_outage_is_sanitized_and_unconfigured_auth_never_bypasses() -> None:
    """Key-service failure is a generic 503, including unconfigured test applications."""
    unavailable = _protected_app(UnavailableVerifier())
    unconfigured = create_app(Settings(environment="test"))
    _add_protected_route(unconfigured)

    with TestClient(unavailable) as client:
        outage = client.get(
            "/_test/principal",
            headers={"Authorization": "Bearer never-return-jwks-outage-token"},
        )
    with TestClient(unconfigured) as client:
        no_configuration = client.get(
            "/_test/principal",
            headers={"Authorization": "Bearer cannot-be-bypassed-in-tests"},
        )

    for response in (outage, no_configuration):
        assert response.status_code == 503
        assert response.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert response.json()["code"] == "authentication_unavailable"
        assert response.json()["detail"] == "Authentication is temporarily unavailable."
        assert "token" not in response.text


def _settings() -> Settings:
    return Settings(
        environment="test",
        cognito_issuer=ISSUER,
        cognito_audience="testpublicclientid",
    )


def _protected_app(
    verifier: AcceptingVerifier | RejectingVerifier | UnavailableVerifier,
    *,
    settings: Settings | None = None,
) -> FastAPI:
    app = create_app(settings if settings is not None else _settings())
    app.dependency_overrides[get_access_token_verifier] = lambda: verifier
    _add_protected_route(app)
    return app


def _add_protected_route(app: FastAPI) -> None:
    @app.get("/_test/principal")
    async def current_principal(principal: CurrentPrincipalDependency) -> dict[str, object]:
        return {
            "scopes": sorted(principal.scopes),
            "sub": principal.sub,
            "username": principal.username,
        }
