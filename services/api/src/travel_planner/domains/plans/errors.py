"""Controlled failures at the asynchronous plan application boundary."""

from http import HTTPStatus

from travel_planner.core.errors import ApplicationError


class PlanNotFoundError(ApplicationError):
    """Conceal absent plans and plans belonging to another user."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.NOT_FOUND,
            code="plan_not_found",
            title="Plan not found",
            detail="The requested plan was not found.",
        )


class PlanVersionNotFoundError(ApplicationError):
    """Conceal absent and differently-owned immutable versions."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.NOT_FOUND,
            code="plan_version_not_found",
            title="Plan version not found",
            detail="The requested plan version was not found.",
        )


class PlanStartConflictError(ApplicationError):
    """Reject a second active initial-planning operation."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="plan_start_conflict",
            title="Planning is already in progress",
            detail="This trip already has an active planning job.",
        )


class PlanIdempotencyConflictError(ApplicationError):
    """Reject reuse of a key for a different request target or body."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="idempotency_key_conflict",
            title="Idempotency key conflict",
            detail="The idempotency key was already used for a different request.",
        )


class PlanArchivedTripError(ApplicationError):
    """Prevent planning an archived requirement aggregate."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="trip_archived",
            title="Trip is archived",
            detail="Archived trips cannot be planned.",
        )


__all__ = [
    "PlanArchivedTripError",
    "PlanIdempotencyConflictError",
    "PlanNotFoundError",
    "PlanStartConflictError",
    "PlanVersionNotFoundError",
]
