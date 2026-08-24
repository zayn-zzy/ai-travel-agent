"""Correlation context shared by HTTP requests and worker executions."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel, ConfigDict, Field, field_validator

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from opentelemetry.context import Context

REQUEST_ID_HEADER = "x-request-id"
TRACE_ID_HEADER = "x-trace-id"
TRACEPARENT_HEADER = "traceparent"

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_TRACEPARENT_PATTERN = re.compile(
    r"^00-(?P<trace_id>[0-9a-f]{32})-(?P<parent_id>[0-9a-f]{16})-"
    r"(?P<trace_flags>[0-9a-f]{2})$"
)
_SAFE_CONTEXT_VALUE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ZERO_TRACE_ID = "0" * 32
_ZERO_SPAN_ID = "0" * 16
_PROPAGATOR = TraceContextTextMapPropagator()


@dataclass(frozen=True, slots=True)
class LogContext:
    """Low-cardinality execution metadata added to application log records."""

    request_id: str
    component: str
    job_id: str | None = None
    parent_span_id: str | None = None


class CorrelationCarrier(BaseModel):
    """Strict, transport-neutral trace metadata stored beside a queued message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(min_length=1, max_length=64, pattern=_REQUEST_ID_PATTERN.pattern)
    traceparent: str

    @field_validator("traceparent")
    @classmethod
    def validate_traceparent(cls, value: str) -> str:
        """Require a valid W3C version 00 carrier with non-zero identifiers."""
        match = _TRACEPARENT_PATTERN.fullmatch(value)
        if match is None:
            raise ValueError("traceparent must use the W3C version 00 format")
        if match.group("trace_id") == _ZERO_TRACE_ID:
            raise ValueError("traceparent trace ID cannot be all zeroes")
        if match.group("parent_id") == _ZERO_SPAN_ID:
            raise ValueError("traceparent parent ID cannot be all zeroes")
        return value


_log_context: ContextVar[LogContext | None] = ContextVar(
    "travel_planner_log_context",
    default=None,
)


def new_request_id(candidate: str | None = None) -> str:
    """Keep a safe caller ID or generate an unguessable request identifier."""
    if candidate is not None and _REQUEST_ID_PATTERN.fullmatch(candidate) is not None:
        return candidate
    return uuid4().hex


def validate_context_value(value: str, *, field_name: str) -> str:
    """Validate a value that will be attached to logs or metric operations."""
    if _SAFE_CONTEXT_VALUE_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field_name} contains unsupported characters")
    return value


@contextmanager
def bind_log_context(context: LogContext) -> Iterator[LogContext]:
    """Bind execution metadata and reliably restore an enclosing context."""
    token = _log_context.set(context)
    try:
        yield context
    finally:
        _log_context.reset(token)


def get_log_context() -> LogContext | None:
    """Return metadata for the current async execution context, if any."""
    return _log_context.get()


def get_trace_identifiers() -> tuple[str | None, str | None]:
    """Return the active OpenTelemetry trace and span identifiers as lowercase hex."""
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None, None
    return f"{span_context.trace_id:032x}", f"{span_context.span_id:016x}"


def get_traceparent() -> str | None:
    """Serialize the active span as a W3C traceparent header value."""
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None
    return (
        f"00-{span_context.trace_id:032x}-{span_context.span_id:016x}-"
        f"{int(span_context.trace_flags):02x}"
    )


def capture_correlation() -> CorrelationCarrier:
    """Capture the current request and trace for a future transport boundary."""
    context = get_log_context()
    if context is None:
        raise RuntimeError("correlation can only be captured inside an observed execution")

    carrier: dict[str, str] = {}
    _PROPAGATOR.inject(carrier)
    traceparent = carrier.get(TRACEPARENT_HEADER)
    if traceparent is None:
        raise RuntimeError("an active trace span is required to capture correlation")

    return CorrelationCarrier(
        request_id=context.request_id,
        traceparent=traceparent,
    )


def extract_parent_context(carrier: CorrelationCarrier) -> tuple[Context, str]:
    """Extract the parent OpenTelemetry context from validated queue metadata."""
    serialized = carrier.model_dump(exclude_none=True)
    parent_context = _PROPAGATOR.extract(carrier=serialized)
    parent_span = trace.get_current_span(parent_context).get_span_context()
    if not parent_span.is_valid:
        raise ValueError("correlation carrier did not contain a valid parent span")
    return parent_context, f"{parent_span.span_id:016x}"


def extract_http_parent_context(headers: Mapping[str, str]) -> Context:
    """Extract traceparent while deliberately dropping untrusted tracestate."""
    traceparent = headers.get(TRACEPARENT_HEADER)
    carrier = {TRACEPARENT_HEADER: traceparent} if traceparent is not None else {}
    return _PROPAGATOR.extract(carrier=carrier)
