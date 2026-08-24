"""Integration tests for the sanitized RFC 9457 HTTP error boundary."""

import io
import json

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from pydantic import BaseModel, field_validator

from travel_planner.api.errors import PROBLEM_MEDIA_TYPE
from travel_planner.core.config import Settings
from travel_planner.core.errors import ApplicationError
from travel_planner.main import create_app
from travel_planner.observability.logging import configure_logging
from travel_planner.observability.runtime import ObservabilityState


class SensitiveValidationPayload(BaseModel):
    """Probe that deliberately places rejected input in a validator message."""

    special_requirements: str

    @field_validator("special_requirements")
    @classmethod
    def reject_value(cls, value: str) -> str:
        raise ValueError(f"rejected secret: {value}")


class DynamicKeyPayload(BaseModel):
    """Probe whose validation location contains a user-controlled mapping key."""

    values: dict[str, int]


def test_framework_and_validation_errors_use_problem_details() -> None:
    """404 and 422 responses are correlated and never echo rejected input values."""
    settings = Settings(environment="test")
    app = _error_app(settings)
    try:
        with TestClient(app) as client:
            not_found = client.get("/not-here", headers={"x-request-id": "request-404"})
            method_not_allowed = client.post("/_test/validate?count=1")
            invalid = client.get(
                "/_test/validate?count=never-return-this-value",
                headers={"x-request-id": "request-422"},
            )

        not_found_body = not_found.json()
        invalid_body = invalid.json()
        assert not_found.status_code == 404
        assert not_found.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert not_found_body["code"] == "http_404"
        assert not_found_body["request_id"] == "request-404"
        assert not_found_body["trace_id"] == not_found.headers["x-trace-id"]
        assert method_not_allowed.status_code == 405
        assert method_not_allowed.headers["allow"] == "GET"

        assert invalid.status_code == 422
        assert invalid.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert invalid_body["type"] == ("urn:ai-travel-planner:problem:request_validation_error")
        assert invalid_body["code"] == "request_validation_error"
        assert invalid_body["request_id"] == "request-422"
        assert invalid_body["errors"][0]["location"] == ["query"]
        assert "never-return-this-value" not in invalid.text
        assert "input" not in invalid_body["errors"][0]
        validation_contract = app.openapi()["paths"]["/_test/validate"]["get"]["responses"]["422"]
        generic_client_error = app.openapi()["paths"]["/_test/validate"]["get"]["responses"]["4XX"]
        assert "application/problem+json" in validation_contract["content"]
        assert "application/json" not in validation_contract["content"]
        assert "#/$defs/" not in json.dumps(validation_contract)
        assert "application/problem+json" in generic_client_error["content"]
    finally:
        _observability(app).tracer_provider.shutdown()


def test_controlled_application_error_preserves_safe_contract() -> None:
    """Known application failures retain a stable status, code, and public detail."""
    settings = Settings(environment="test")
    app = _error_app(settings)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/_test/controlled-error",
                headers={"x-request-id": "request-controlled"},
            )

        assert response.status_code == 409
        assert response.json() == {
            "type": "urn:ai-travel-planner:problem:planning_conflict",
            "title": "Planning conflict",
            "status": 409,
            "detail": "The requested planning revision is no longer current.",
            "instance": "/_test/controlled-error",
            "code": "planning_conflict",
            "request_id": "request-controlled",
            "trace_id": response.headers["x-trace-id"],
        }
        metrics = generate_latest(_observability(app).registry).decode()
        assert (
            'travel_planner_application_errors_total{component="api",kind="application"} 1.0'
            in metrics
        )
    finally:
        _observability(app).tracer_provider.shutdown()


def test_unhandled_error_is_sanitized_in_response_and_logs() -> None:
    """Unexpected exceptions become correlated 500s without their sensitive text."""
    settings = Settings(environment="test")
    app = _error_app(settings)
    observability = _observability(app)
    output = io.StringIO()
    try:
        configure_logging(settings, stream=output)
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get(
                "/_test/unhandled-error",
                headers={"x-request-id": "request-500"},
            )

        body = response.json()
        assert response.status_code == 500
        assert response.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert body["code"] == "internal_error"
        assert body["detail"] == "The server could not complete the request."
        assert body["request_id"] == "request-500"
        assert body["trace_id"] == response.headers["x-trace-id"]
        assert "never-log-this-database-password" not in response.text
        assert "never-log-this-database-password" not in output.getvalue()
        assert '"event":"http.error.unhandled"' in output.getvalue()
        assert '"error_type":"RuntimeError"' in output.getvalue()
    finally:
        observability.tracer_provider.shutdown()
        configure_logging(settings)


def test_validation_and_http_error_text_cannot_echo_secrets() -> None:
    """Untrusted validator and HTTPException messages never become public detail."""
    settings = Settings(environment="test")
    app = _error_app(settings)
    try:
        with TestClient(app) as client:
            validation = client.post(
                "/_test/sensitive-validation",
                json={"special_requirements": "never-return-this-validator-secret"},
            )
            http_error = client.get("/_test/http-error")
            dynamic_key = client.post(
                "/_test/dynamic-key-validation",
                json={
                    "values": {
                        f"never-return-this-dynamic-key-secret-{index}": "not-an-integer"
                        for index in range(25)
                    }
                },
            )

        assert validation.status_code == 422
        assert validation.json()["errors"][0]["message"] == "Invalid value."
        assert validation.json()["errors"][0]["error_type"] == "invalid_value"
        assert "never-return-this-validator-secret" not in validation.text
        assert dynamic_key.status_code == 422
        assert dynamic_key.json()["errors"][0]["location"] == ["body"]
        assert len(dynamic_key.json()["errors"]) == 20
        assert "never-return-this-dynamic-key-secret" not in dynamic_key.text
        assert http_error.status_code == 418
        assert http_error.json()["detail"] == "I'm a Teapot"
        assert "never-return-this-http-detail-secret" not in http_error.text
        assert http_error.headers["retry-after"] == "30"
        assert "x-internal-secret" not in http_error.headers
        assert "allow" not in http_error.headers
        assert "www-authenticate" not in http_error.headers
    finally:
        _observability(app).tracer_provider.shutdown()


def _error_app(settings: Settings) -> FastAPI:
    app = create_app(settings)

    @app.get("/_test/validate")
    async def validate_count(count: int) -> dict[str, int]:
        return {"count": count}

    @app.get("/_test/controlled-error")
    async def controlled_error() -> None:
        raise ApplicationError(
            status_code=409,
            code="planning_conflict",
            title="Planning conflict",
            detail="The requested planning revision is no longer current.",
        )

    @app.get("/_test/unhandled-error")
    async def unhandled_error() -> None:
        raise RuntimeError("never-log-this-database-password")

    @app.post("/_test/sensitive-validation")
    async def sensitive_validation(payload: SensitiveValidationPayload) -> None:
        del payload

    @app.get("/_test/http-error")
    async def http_error() -> None:
        raise HTTPException(
            status_code=418,
            detail="never-return-this-http-detail-secret",
            headers={
                "Retry-After": "30",
                "X-Internal-Secret": "never-return-this-http-header-secret",
                "Allow": "GET, NEVER-RETURN-THIS-HEADER-SECRET",
                "WWW-Authenticate": (
                    'Bearer error_description="never-return-this-auth-header-secret"'
                ),
            },
        )

    @app.post("/_test/dynamic-key-validation")
    async def dynamic_key_validation(payload: DynamicKeyPayload) -> None:
        del payload

    return app


def _observability(app: FastAPI) -> ObservabilityState:
    state = getattr(app.state, "observability", None)
    assert isinstance(state, ObservabilityState)
    return state
