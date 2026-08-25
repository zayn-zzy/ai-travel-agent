"""Controlled errors for the trip-requirement use cases."""

from http import HTTPStatus

from travel_planner.core.errors import ApplicationError


class TripNotFoundError(ApplicationError):
    """Hide both absent trips and trips owned by another user."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.NOT_FOUND,
            code="trip_not_found",
            title="Trip not found",
            detail="The requested trip was not found.",
        )


class TripArchivedError(ApplicationError):
    """Prevent mutation of an archived requirement aggregate."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="trip_archived",
            title="Trip is archived",
            detail="Archived trips cannot be modified.",
        )


class TripLockedError(ApplicationError):
    """Prevent editing requirements after confirmation starts planning."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="trip_locked",
            title="Trip requirements are locked",
            detail="Confirmed trip requirements cannot be modified.",
        )


class TripRevisionConflictError(ApplicationError):
    """Reject a patch based on a stale representation."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.CONFLICT,
            code="trip_revision_conflict",
            title="Trip revision conflict",
            detail="The trip changed after it was loaded. Refresh and try again.",
        )


class TripDateRangeError(ApplicationError):
    """Reject a partial patch whose combined dates are invalid."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="trip_date_range_invalid",
            title="Trip date range is invalid",
            detail="The trip dates must be ordered and stay within the supported duration.",
        )


class TripCursorError(ApplicationError):
    """Reject cursors that are not part of the current user's result set."""

    def __init__(self) -> None:
        super().__init__(
            status_code=HTTPStatus.BAD_REQUEST,
            code="trip_cursor_invalid",
            title="Trip cursor is invalid",
            detail="The supplied trip cursor is no longer available.",
        )
