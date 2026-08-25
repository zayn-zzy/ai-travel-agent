"""Destination-local invariants at the immutable publication boundary."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from travel_planner.domains.plans.models import (
    PlanPublicationDraft,
    PublicationCostItem,
    PublicationDay,
    PublicationItem,
)
from travel_planner.persistence.planning_models import (
    ItineraryItemKind,
    PlanBudgetStatus,
    PlanValidationStatus,
)


def test_publication_validates_dates_in_the_destination_timezone() -> None:
    """A prior UTC date is valid when it is the requested local calendar day."""
    draft = _draft(local_date=date(2026, 10, 10))
    assert draft.days[0].local_date == date(2026, 10, 10)


def test_publication_rejects_a_different_destination_local_date() -> None:
    """Timestamp offsets cannot silently move an item onto another itinerary day."""
    with pytest.raises(ValidationError, match="destination-local day"):
        _draft(local_date=date(2026, 10, 9))


def test_publication_rejects_a_cost_linked_to_an_item_on_another_day() -> None:
    """A cost cannot claim one day while pointing at an item from another day."""
    base = _draft(local_date=date(2026, 10, 10))
    second_day = PublicationDay(
        key="day-2",
        local_date=date(2026, 10, 11),
        ordinal=2,
        items=(
            PublicationItem(
                key="item-2",
                kind=ItineraryItemKind.ACTIVITY,
                title="Second-day visit",
                start_at=datetime(2026, 10, 11, 1, tzinfo=timezone.utc),
                end_at=datetime(2026, 10, 11, 2, tzinfo=timezone.utc),
                duration_minutes=60,
                sequence=1,
            ),
        ),
    )
    invalid_cost = PublicationCostItem(
        key="cost-1",
        day_key="day-1",
        item_key="item-2",
        category="activity",
        description="Cross-day cost",
        lower_minor=100,
        upper_minor=100,
        currency="JPY",
        confidence="assumption",
        pricing_basis="fixed",
    )

    with pytest.raises(ValidationError, match="same day"):
        PlanPublicationDraft.model_validate(
            {
                **base.model_dump(),
                "days": (*base.days, second_day),
                "cost_items": (invalid_cost,),
            }
        )


def _draft(*, local_date: date) -> PlanPublicationDraft:
    return PlanPublicationDraft(
        trip_revision=1,
        summary="Timezone boundary",
        validation_status=PlanValidationStatus.VALID,
        budget_status=PlanBudgetStatus.WITHIN,
        total_cost_lower_minor=0,
        total_cost_upper_minor=0,
        currency="JPY",
        timezone="Asia/Tokyo",
        days=(
            PublicationDay(
                key="day-1",
                local_date=local_date,
                ordinal=1,
                items=(
                    PublicationItem(
                        key="item-1",
                        kind=ItineraryItemKind.ACTIVITY,
                        title="Evening arrival",
                        start_at=datetime(2026, 10, 9, 16, tzinfo=timezone.utc),
                        end_at=datetime(2026, 10, 9, 17, tzinfo=timezone.utc),
                        duration_minutes=60,
                        sequence=1,
                    ),
                ),
            ),
        ),
    )
