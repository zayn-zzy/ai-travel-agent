"""Application-user dependency built from a verified Cognito principal."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from travel_planner.api.dependencies.auth import CurrentPrincipalDependency  # noqa: TC001
from travel_planner.api.dependencies.database import DatabaseSession  # noqa: TC001
from travel_planner.domains.trips.repository import find_or_create_user
from travel_planner.persistence.models import User

if TYPE_CHECKING:
    from travel_planner.auth.security import CurrentPrincipal


async def get_current_user(
    principal: CurrentPrincipalDependency,
    session: DatabaseSession,
) -> User:
    """Resolve or provision the local profile for one authenticated subject."""
    display_name = _safe_display_name(principal)
    return await find_or_create_user(
        session,
        identity_subject=principal.sub,
        display_name=display_name,
    )


def _safe_display_name(principal: CurrentPrincipal) -> str | None:
    username = principal.username
    if username is None:
        return None
    normalized = username.strip()
    if not normalized:
        return None
    return normalized[:100]


CurrentUserDependency = Annotated[User, Depends(get_current_user)]
