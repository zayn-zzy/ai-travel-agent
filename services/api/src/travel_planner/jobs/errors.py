"""Controlled failures for job lifecycle and worker orchestration."""

from __future__ import annotations

from http import HTTPStatus

from travel_planner.core.errors import ApplicationError


class JobNotFoundError(ApplicationError):
    """Conceal both absent and differently owned jobs."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.NOT_FOUND,
            code="job_not_found",
            title="Planning job not found",
            detail="The requested planning job was not found.",
        )


class JobCancellationConflictError(ApplicationError):
    """Reject cancellation after a job has reached a terminal result."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="job_cancellation_conflict",
            title="Planning job cannot be cancelled",
            detail="The planning job has already reached a terminal state.",
        )


class JobEventCursorError(ApplicationError):
    """Reject malformed or impossible SSE replay cursors."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.BAD_REQUEST,
            code="job_event_cursor_invalid",
            title="Planning event cursor is invalid",
            detail="The supplied event cursor cannot be resumed.",
        )


class RetryableJobError(Exception):
    """A sanitized failure that may re-enter the bounded durable queue."""

    def __init__(self, code: str, *, retry_after_seconds: int = 1) -> None:
        if not 1 <= retry_after_seconds <= 3600:
            raise ValueError("retry delay must be between 1 and 3600 seconds")
        super().__init__(code)
        self.code = code
        self.retry_after_seconds = retry_after_seconds


class TerminalJobError(Exception):
    """A stable worker classification that must not be automatically retried."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


__all__ = [
    "JobCancellationConflictError",
    "JobEventCursorError",
    "JobNotFoundError",
    "RetryableJobError",
    "TerminalJobError",
]
