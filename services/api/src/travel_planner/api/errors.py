"""Sanitized HTTP exception mapping and RFC 9457 responses."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from travel_planner.api.schemas.errors import ProblemDetails, ValidationIssue
from travel_planner.core.errors import ApplicationError
from travel_planner.observability.context import get_log_context, get_trace_identifiers
from travel_planner.observability.metrics import ErrorComponent, ErrorKind
from travel_planner.observability.runtime import ObservabilityState

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import FastAPI, Request

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
_SAFE_HTTP_ERROR_HEADERS = frozenset({"allow", "retry-after", "www-authenticate"})
_VALIDATION_SOURCES = frozenset({"body", "cookie", "header", "path", "query"})
_HTTP_METHODS = frozenset(
    {"CONNECT", "DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT", "TRACE"}
)
_MAX_VALIDATION_ISSUES = 20


def default_problem_responses() -> dict[int | str, dict[str, Any]]:
    """Return global OpenAPI responses matching the runtime error boundary."""
    schema = _inline_problem_schema()
    return {
        "4XX": {
            "description": "The request was rejected.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": schema}},
        },
        int(HTTPStatus.UNPROCESSABLE_ENTITY): {
            "description": "The request failed schema validation.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": schema}},
        },
        int(HTTPStatus.INTERNAL_SERVER_ERROR): {
            "description": "The server could not complete the request.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": schema}},
        },
    }


def register_exception_handlers(application: FastAPI) -> None:
    """Install all controlled error mappings on one FastAPI application."""
    application.add_exception_handler(ApplicationError, _dispatch_application_error)
    application.add_exception_handler(RequestValidationError, _dispatch_validation_error)
    application.add_exception_handler(StarletteHTTPException, _dispatch_http_error)


async def _dispatch_application_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, ApplicationError):
        raise TypeError("application error handler received an unexpected exception")
    return await handle_application_error(request, error)


async def _dispatch_validation_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, RequestValidationError):
        raise TypeError("validation error handler received an unexpected exception")
    return await handle_validation_error(request, error)


async def _dispatch_http_error(request: Request, error: Exception) -> JSONResponse:
    if not isinstance(error, StarletteHTTPException):
        raise TypeError("HTTP error handler received an unexpected exception")
    return await handle_http_error(request, error)


async def handle_application_error(request: Request, error: ApplicationError) -> JSONResponse:
    """Map a controlled domain/application error without changing its safe detail."""
    _record_boundary_error(request, kind=ErrorKind.APPLICATION)
    _log_boundary_error(
        event="http.error.application",
        status_code=error.status_code,
        error_code=error.code,
        error_type=type(error).__name__,
    )
    return _problem_response(
        status_code=error.status_code,
        problem_type=_problem_type(error.code),
        title=error.title,
        detail=error.detail,
        instance=request.url.path,
        code=error.code,
    )


async def handle_validation_error(
    request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    """Return field locations and code-owned messages without rejected input."""
    issues = []
    for item in error.errors()[:_MAX_VALIDATION_ISSUES]:
        error_type = _validation_error_type(item.get("type"))
        issues.append(
            ValidationIssue(
                location=_validation_location(item.get("loc")),
                message=_validation_message(error_type),
                error_type=error_type,
            )
        )
    _record_boundary_error(request, kind=ErrorKind.VALIDATION)
    _log_boundary_error(
        event="http.error.validation",
        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
        error_code="request_validation_error",
        error_type=type(error).__name__,
    )
    return _problem_response(
        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
        problem_type=_problem_type("request_validation_error"),
        title="Request validation failed",
        detail="One or more request values are invalid.",
        instance=request.url.path,
        code="request_validation_error",
        errors=issues,
    )


async def handle_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
    """Map framework HTTP errors without trusting arbitrary public detail text."""
    title = _status_title(error.status_code)
    _record_boundary_error(request, kind=ErrorKind.HTTP)
    _log_boundary_error(
        event="http.error.response",
        status_code=error.status_code,
        error_code=f"http_{error.status_code}",
        error_type=type(error).__name__,
    )
    return _problem_response(
        status_code=error.status_code,
        title=title,
        detail=title,
        instance=request.url.path,
        code=f"http_{error.status_code}",
        headers=_safe_http_headers(error.headers),
    )


def internal_server_error_response(*, instance: str) -> JSONResponse:
    """Build the fixed fallback response used by the outer request middleware."""
    return _problem_response(
        status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
        title="Internal Server Error",
        detail="The server could not complete the request.",
        instance=instance,
        code="internal_error",
    )


def _problem_response(
    *,
    status_code: int,
    problem_type: str = "about:blank",
    title: str,
    detail: str,
    instance: str,
    code: str,
    errors: list[ValidationIssue] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    log_context = get_log_context()
    trace_id, _ = get_trace_identifiers()
    problem = ProblemDetails(
        type=problem_type,
        title=title,
        status=status_code,
        detail=detail,
        instance=instance,
        code=code,
        request_id=log_context.request_id if log_context is not None else "unavailable",
        trace_id=trace_id if trace_id is not None else "unavailable",
        errors=errors,
    )
    return JSONResponse(
        status_code=status_code,
        content=problem.model_dump(mode="json", exclude_none=True),
        headers=headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )


def _record_boundary_error(request: Request, *, kind: ErrorKind) -> None:
    observability = getattr(request.app.state, "observability", None)
    if isinstance(observability, ObservabilityState):
        observability.metrics.record_error(component=ErrorComponent.API, kind=kind)


def _log_boundary_error(
    *,
    event: str,
    status_code: int,
    error_code: str,
    error_type: str,
) -> None:
    logger.warning(
        "Request was rejected at the HTTP error boundary",
        extra={
            "error_code": error_code,
            "error_type": error_type,
            "event": event,
            "status_code": int(status_code),
        },
    )


def _status_title(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "HTTP Error"


def _problem_type(code: str) -> str:
    return f"urn:ai-travel-planner:problem:{code}"


def _validation_message(error_type: str) -> str:
    """Map untrusted validator output to a small, stable public vocabulary."""
    if error_type == "missing":
        return "Field is required."
    if error_type == "extra_forbidden":
        return "Unexpected field."
    return "Invalid value."


def _validation_error_type(value: Any) -> str:
    """Collapse validator-defined error identifiers into a public allowlist."""
    if value == "missing":
        return "missing"
    if value == "extra_forbidden":
        return "extra_forbidden"
    return "invalid_value"


def _validation_location(value: Any) -> list[str]:
    """Expose only the code-owned request source, never dynamic input keys."""
    if isinstance(value, (list, tuple)) and value:
        source = value[0]
        if isinstance(source, str) and source in _VALIDATION_SOURCES:
            return [source]
    return ["request"]


def _safe_http_headers(headers: Mapping[str, str] | None) -> dict[str, str] | None:
    """Keep only protocol headers that are expected on controlled HTTP errors."""
    if headers is None:
        return None
    safe_headers: dict[str, str] = {}
    for name, value in headers.items():
        normalized_name = name.lower()
        if normalized_name in _SAFE_HTTP_ERROR_HEADERS and _safe_http_header_value(
            normalized_name,
            value,
        ):
            safe_headers[name] = value
    return safe_headers


def _safe_http_header_value(name: str, value: str) -> bool:
    """Accept a minimal grammar for the three supported protocol headers."""
    if (
        not value
        or len(value) > 256
        or any(ord(character) < 32 or ord(character) > 126 for character in value)
    ):
        return False
    if name == "retry-after":
        return value.isascii() and value.isdigit() and len(value) <= 10
    if name == "allow":
        methods = [method.strip().upper() for method in value.split(",")]
        return bool(methods) and all(method in _HTTP_METHODS for method in methods)
    return value in {"Basic", "Bearer"}


def _inline_problem_schema() -> dict[str, Any]:
    """Inline Pydantic definitions so OpenAPI contains no dangling local refs."""
    schema = ProblemDetails.model_json_schema()
    definitions = schema.pop("$defs", {})

    def expand(node: Any, active: frozenset[str] = frozenset()) -> Any:
        if isinstance(node, list):
            return [expand(item, active) for item in node]
        if not isinstance(node, dict):
            return node

        reference = node.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            definition_name = reference.removeprefix("#/$defs/")
            target = definitions.get(definition_name)
            if not isinstance(target, dict) or definition_name in active:
                raise RuntimeError("Problem Details schema contains an invalid local reference")
            replacement = expand(target, active | {definition_name})
            if not isinstance(replacement, dict):
                raise RuntimeError("Problem Details schema definition must be an object")
            siblings = {key: expand(value, active) for key, value in node.items() if key != "$ref"}
            return {**replacement, **siblings}

        return {key: expand(value, active) for key, value in node.items()}

    expanded = expand(schema)
    if not isinstance(expanded, dict):
        raise RuntimeError("Problem Details schema must be an object")
    return expanded
