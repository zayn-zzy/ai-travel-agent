"""RFC 9457 problem detail response schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ValidationIssue(BaseModel):
    """A sanitized request validation issue without rejected input values."""

    model_config = ConfigDict(extra="forbid")

    location: list[str]
    message: str
    error_type: str


class ProblemDetails(BaseModel):
    """RFC 9457 fields plus stable correlation and application extensions."""

    model_config = ConfigDict(extra="forbid")

    type: str = "about:blank"
    title: str
    status: int
    detail: str
    instance: str
    code: str
    request_id: str
    trace_id: str
    errors: list[ValidationIssue] | None = None
