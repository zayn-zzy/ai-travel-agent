"""Safe, provider-neutral failure taxonomy for external operations."""

from __future__ import annotations

import re
from enum import Enum

from travel_planner.providers.contracts.common import ProviderService  # noqa: TC001

_OPERATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MAX_RETRY_AFTER_SECONDS = 86_400


class ProviderErrorKind(str, Enum):
    """Failure kinds that drive retry and degradation policy."""

    INVALID_REQUEST = "invalid_request"
    AUTHENTICATION = "authentication"
    PERMISSION_DENIED = "permission_denied"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"
    INVALID_RESPONSE = "invalid_response"


_RETRYABLE_KINDS = frozenset(
    {
        ProviderErrorKind.RATE_LIMITED,
        ProviderErrorKind.TIMEOUT,
        ProviderErrorKind.UNAVAILABLE,
    }
)


class ProviderError(Exception):
    """A sanitized provider failure with deterministic recovery metadata."""

    def __init__(
        self,
        *,
        service: ProviderService,
        operation: str,
        kind: ProviderErrorKind,
        retry_after_seconds: int | None = None,
    ) -> None:
        if _OPERATION_PATTERN.fullmatch(operation) is None:
            raise ValueError("provider operation must be stable snake_case")
        if retry_after_seconds is not None:
            if kind not in _RETRYABLE_KINDS:
                raise ValueError("retry_after_seconds requires a retryable failure")
            if type(retry_after_seconds) is not int:
                raise TypeError("retry_after_seconds must be an integer")
            if not 1 <= retry_after_seconds <= _MAX_RETRY_AFTER_SECONDS:
                raise ValueError("retry_after_seconds must be between 1 and 86400")

        super().__init__(f"{service.value} provider operation failed: {kind.value}")
        self.service = service
        self.operation = operation
        self.kind = kind
        self.retry_after_seconds = retry_after_seconds

    @property
    def retryable(self) -> bool:
        """Return the centrally defined retry decision for this failure kind."""
        return self.kind in _RETRYABLE_KINDS
