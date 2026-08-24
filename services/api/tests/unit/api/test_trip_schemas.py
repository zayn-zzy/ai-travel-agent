"""Deterministic validation tests for the public Trip contract."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from travel_planner.api.schemas.trips import MAX_BUDGET_MINOR, TripCreate, TripUpdate
from travel_planner.persistence.models import MAX_PARTY_SIZE, MAX_TRIP_DAYS


def valid_trip_payload() -> dict[str, object]:
    """Return a complete create request using exact integer money."""
    return {
        "destination": "京都, 日本",
        "start_date": "2026-10-10",
        "end_date": "2026-10-13",
        "budget": {"amount_minor": 300_000, "currency": "JPY"},
        "party": [{"age_group": "adult", "mobility_profile": "standard", "count": 2}],
        "preferences": [
            {
                "category": "culture",
                "value": "temples",
                "weight": 0.9,
                "hard_constraint": False,
            }
        ],
        "pace": "moderate",
        "timezone": "Asia/Tokyo",
        "special_requirements": "避免清晨出发",
    }


def test_create_schema_preserves_integer_money_and_local_dates() -> None:
    payload = TripCreate.model_validate(valid_trip_payload())

    assert payload.budget.amount_minor == 300_000
    assert isinstance(payload.budget.amount_minor, int)
    assert payload.start_date == date(2026, 10, 10)
    assert payload.end_date == date(2026, 10, 13)


@pytest.mark.parametrize("amount", [-1, MAX_BUDGET_MINOR + 1, 1.25, True, "100"])
def test_create_schema_rejects_invalid_or_inexact_money(amount: object) -> None:
    request = valid_trip_payload()
    request["budget"] = {"amount_minor": amount, "currency": "JPY"}

    with pytest.raises(ValidationError):
        TripCreate.model_validate(request)


@pytest.mark.parametrize("currency", ["jpy", "JP", "JPYY", "J1Y"])
def test_create_schema_rejects_invalid_currency_shape(currency: str) -> None:
    request = valid_trip_payload()
    request["budget"] = {"amount_minor": 1, "currency": currency}

    with pytest.raises(ValidationError):
        TripCreate.model_validate(request)


def test_create_schema_rejects_reversed_or_overlong_dates() -> None:
    reversed_request = valid_trip_payload()
    reversed_request["start_date"] = "2026-10-14"
    reversed_request["end_date"] = "2026-10-13"
    with pytest.raises(ValidationError):
        TripCreate.model_validate(reversed_request)

    overlong_request = valid_trip_payload()
    start_date = date(2026, 10, 10)
    overlong_request["start_date"] = start_date.isoformat()
    overlong_request["end_date"] = (start_date + timedelta(days=MAX_TRIP_DAYS)).isoformat()
    with pytest.raises(ValidationError):
        TripCreate.model_validate(overlong_request)


def test_create_schema_rejects_party_over_limit_and_duplicate_groups() -> None:
    oversized_request = valid_trip_payload()
    oversized_request["party"] = [
        {"age_group": "adult", "mobility_profile": "standard", "count": MAX_PARTY_SIZE},
        {"age_group": "child", "mobility_profile": "standard", "count": 1},
    ]
    with pytest.raises(ValidationError):
        TripCreate.model_validate(oversized_request)

    duplicate_request = valid_trip_payload()
    duplicate_request["party"] = [
        {"age_group": "adult", "mobility_profile": "Standard", "count": 1},
        {"age_group": "adult", "mobility_profile": "standard", "count": 1},
    ]
    with pytest.raises(ValidationError):
        TripCreate.model_validate(duplicate_request)


def test_create_schema_rejects_duplicate_preferences_and_unknown_fields() -> None:
    duplicate_request = valid_trip_payload()
    duplicate_request["preferences"] = [
        {"category": "Diet", "value": "Vegetarian", "weight": 1},
        {"category": "diet", "value": "vegetarian", "weight": 1},
    ]
    with pytest.raises(ValidationError):
        TripCreate.model_validate(duplicate_request)

    extra_request = valid_trip_payload()
    extra_request["owner_id"] = "0f714605-30e6-43ef-a120-760e49056ca7"
    with pytest.raises(ValidationError):
        TripCreate.model_validate(extra_request)


@pytest.mark.parametrize("weight", [0.005, 0.30000000000000004, 0.9999999999999999])
def test_create_schema_rejects_preference_precision_the_database_cannot_preserve(
    weight: float,
) -> None:
    request = valid_trip_payload()
    request["preferences"] = [{"category": "culture", "value": "temples", "weight": weight}]

    with pytest.raises(ValidationError):
        TripCreate.model_validate(request)


def test_create_schema_accepts_preference_precision_the_database_preserves() -> None:
    request = valid_trip_payload()
    request["preferences"] = [{"category": "culture", "value": "temples", "weight": 0.29}]
    assert TripCreate.model_validate(request).preferences[0].weight == 0.29


def test_create_schema_requires_a_real_iana_timezone() -> None:
    request = valid_trip_payload()
    request["timezone"] = "Japan/Tokyo-ish"

    with pytest.raises(ValidationError):
        TripCreate.model_validate(request)


def test_update_schema_requires_revision_and_an_edit() -> None:
    with pytest.raises(ValidationError):
        TripUpdate.model_validate({"revision": 1})

    update = TripUpdate.model_validate({"revision": 2, "special_requirements": None})

    assert update.revision == 2
    assert update.model_fields_set == {"revision", "special_requirements"}
