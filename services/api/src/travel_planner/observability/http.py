"""Pure ASGI request correlation, structured access logging, and metrics."""

from __future__ import annotations

import logging
from time import perf_counter
from typing import TYPE_CHECKING, Any

from opentelemetry.trace import SpanKind, Status, StatusCode
from starlette.datastructures import Headers, MutableHeaders

from travel_planner.api.errors import internal_server_error_response
from travel_planner.observability.context import (
    REQUEST_ID_HEADER,
    TRACE_ID_HEADER,
    TRACEPARENT_HEADER,
    LogContext,
    bind_log_context,
    extract_http_parent_context,
    get_trace_identifiers,
    get_traceparent,
    new_request_id,
)
from travel_planner.observability.metrics import ErrorComponent, ErrorKind

if TYPE_CHECKING:
    from collections.abc import Collection

    from opentelemetry.trace import Tracer
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

    from travel_planner.observability.metrics import ObservabilityMetrics

logger = logging.getLogger(__name__)

_KNOWN_HTTP_METHODS = frozenset(
    {"CONNECT", "DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT", "TRACE"}
)


class HttpObservabilityMiddleware:
    """Observe HTTP traffic without BaseHTTPMiddleware context propagation limits."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        metrics: ObservabilityMetrics,
        tracer: Tracer,
        excluded_paths: Collection[str] = (),
    ) -> None:
        self.app = app
        self.metrics = metrics
        self.tracer = tracer
        self.excluded_paths = frozenset(excluded_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = _normalized_method(scope.get("method"))
        path = str(scope.get("path", "/"))
        headers = Headers(scope=scope)
        request_id = new_request_id(headers.get(REQUEST_ID_HEADER))
        parent_context = extract_http_parent_context(headers)
        should_observe = path not in self.excluded_paths
        started_at = perf_counter()
        status_code = 500
        response_started = False

        if should_observe:
            self.metrics.start_http_request(method)

        async def send_with_correlation(message: Message) -> None:
            nonlocal response_started, status_code
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message["status"])
                headers = MutableHeaders(scope=message)
                trace_id, _ = get_trace_identifiers()
                traceparent = get_traceparent()
                headers[REQUEST_ID_HEADER] = request_id
                if trace_id is not None and traceparent is not None:
                    headers[TRACE_ID_HEADER] = trace_id
                    headers[TRACEPARENT_HEADER] = traceparent
            await send(message)

        with (
            self.tracer.start_as_current_span(
                f"{method} request",
                context=parent_context,
                kind=SpanKind.SERVER,
                record_exception=False,
                set_status_on_exception=False,
            ) as span,
            bind_log_context(LogContext(request_id=request_id, component="api")),
        ):
            try:
                await self.app(scope, receive, send_with_correlation)
            except Exception as error:
                if not response_started:
                    status_code = 500
                error_kind = ErrorKind.STREAM if response_started else ErrorKind.UNHANDLED
                self.metrics.record_error(component=ErrorComponent.API, kind=error_kind)
                span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                logger.error(
                    "Unhandled request exception",
                    extra={
                        "error_code": "internal_error",
                        "error_type": type(error).__name__,
                        "event": "http.error.unhandled",
                        "status_code": status_code,
                    },
                )
                if response_started:
                    raise
                response = internal_server_error_response(instance=path)
                await response(scope, receive, send_with_correlation)
            finally:
                route = _route_template(scope)
                span.update_name(f"{method} {route}")
                span.set_attribute("http.request.method", method)
                span.set_attribute("http.route", route)
                span.set_attribute("http.response.status_code", status_code)
                if status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                if should_observe:
                    duration_seconds = perf_counter() - started_at
                    self.metrics.finish_http_request(
                        method=method,
                        route=route,
                        status_code=status_code,
                        duration_seconds=duration_seconds,
                    )
                    logger.info(
                        "HTTP request completed",
                        extra={
                            "duration_seconds": duration_seconds,
                            "event": "http.request.completed",
                            "http_method": method,
                            "http_route": route,
                            "status_class": _status_class(status_code),
                            "status_code": status_code,
                        },
                    )


def _route_template(scope: Scope) -> str:
    """Use the matched route template and collapse all unmatched paths."""
    route: Any = scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


def _status_class(status_code: int) -> str:
    if 100 <= status_code <= 599:
        return f"{status_code // 100}xx"
    return "unknown"


def _normalized_method(value: object) -> str:
    """Collapse arbitrary client method tokens into a bounded metric label."""
    method = value.upper() if isinstance(value, str) else "OTHER"
    return method if method in _KNOWN_HTTP_METHODS else "OTHER"
