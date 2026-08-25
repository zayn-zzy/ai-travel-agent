"""Deterministic unit tests for the provider-neutral budget engine."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from travel_planner.domains.budgeting import (
    MAX_MINOR_AMOUNT,
    BudgetIssueCode,
    BudgetIssueScope,
    BudgetRequest,
    BudgetStatus,
    CostCategory,
    CostEstimate,
    CurrencyDefinition,
    ExchangeRateSnapshot,
    Money,
    MoneyRange,
    PricingBasis,
    calculate_budget,
)

NOW = datetime(2026, 8, 25, 12, tzinfo=timezone.utc)
JPY = CurrencyDefinition(currency="JPY", minor_unit_exponent=0)
USD = CurrencyDefinition(currency="USD", minor_unit_exponent=2)
EUR = CurrencyDefinition(currency="EUR", minor_unit_exponent=2)


def cost(
    item_id: str,
    *,
    lower: int,
    upper: int | None = None,
    currency: str = "JPY",
    category: CostCategory = CostCategory.FOOD,
    basis: PricingBasis = PricingBasis.FIXED,
    occurrences: int = 1,
) -> CostEstimate:
    """Build a compact cost fixture while retaining strict production types."""
    return CostEstimate(
        item_id=item_id,
        category=category,
        pricing_basis=basis,
        unit_price=MoneyRange(
            currency=currency,
            lower_minor=lower,
            upper_minor=lower if upper is None else upper,
        ),
        occurrences=occurrences,
    )


def rate(
    base: str,
    quote: str,
    value: str,
    *,
    effective_at: datetime = NOW - timedelta(hours=1),
    expires_at: datetime = NOW + timedelta(hours=1),
) -> ExchangeRateSnapshot:
    """Build one directed, currently usable FX fixture."""
    return ExchangeRateSnapshot(
        base_currency=base,
        quote_currency=quote,
        rate=Decimal(value),
        effective_at=effective_at,
        expires_at=expires_at,
    )


def request(
    *items: CostEstimate,
    budget_minor: int = MAX_MINOR_AMOUNT,
    party_size: int = 2,
    night_count: int = 3,
    currencies: tuple[CurrencyDefinition, ...] = (JPY, USD, EUR),
    exchange_rates: tuple[ExchangeRateSnapshot, ...] = (),
    contingency_basis_points: int = 0,
    display_currency: str = "JPY",
) -> BudgetRequest:
    """Build a complete calculation request."""
    return BudgetRequest(
        budget=Money(currency=display_currency, amount_minor=budget_minor),
        party_size=party_size,
        night_count=night_count,
        items=items,
        currencies=currencies,
        exchange_rates=exchange_rates,
        evaluated_at=NOW,
        contingency_basis_points=contingency_basis_points,
    )


@pytest.mark.parametrize(
    ("basis", "occurrences", "expected_multiplier"),
    [
        (PricingBasis.FIXED, 1, 1),
        (PricingBasis.PER_OCCURRENCE, 4, 4),
        (PricingBasis.PER_PERSON, 1, 3),
        (PricingBasis.PER_NIGHT, 1, 2),
        (PricingBasis.PER_PERSON_NIGHT, 1, 6),
    ],
)
def test_pricing_bases_expand_integer_minor_units(
    basis: PricingBasis,
    occurrences: int,
    expected_multiplier: int,
) -> None:
    result = calculate_budget(
        request(
            cost("priced-item", lower=125, basis=basis, occurrences=occurrences),
            party_size=3,
            night_count=2,
        )
    )

    assert result.is_complete
    assert result.lines[0].multiplier == expected_multiplier
    assert result.lines[0].converted_total == MoneyRange(
        currency="JPY",
        lower_minor=125 * expected_multiplier,
        upper_minor=125 * expected_multiplier,
    )


def test_zero_night_trip_makes_per_night_costs_zero() -> None:
    result = calculate_budget(
        request(
            cost("hotel", lower=20_000, basis=PricingBasis.PER_PERSON_NIGHT),
            party_size=4,
            night_count=0,
        )
    )

    assert result.lines[0].multiplier == 0
    assert result.total == MoneyRange(currency="JPY", lower_minor=0, upper_minor=0)


def test_fx_multiplies_quantity_before_one_half_up_rounding() -> None:
    result = calculate_budget(
        request(
            cost("small-fee", lower=1, currency="USD", basis=PricingBasis.PER_PERSON),
            party_size=3,
            exchange_rates=(rate("USD", "JPY", "150.5"),),
        )
    )

    # USD 0.01 * 3 * 150.5 = JPY 4.515, rounded once to JPY 5. Rounding
    # each person's converted unit first would incorrectly produce JPY 6.
    assert result.lines[0].converted_total == MoneyRange(
        currency="JPY",
        lower_minor=5,
        upper_minor=5,
    )


def test_fx_uses_half_up_at_an_exact_half_minor_unit() -> None:
    result = calculate_budget(
        request(
            cost("half-yen", lower=1, currency="USD"),
            exchange_rates=(rate("USD", "JPY", "50"),),
        )
    )

    assert result.total == MoneyRange(currency="JPY", lower_minor=1, upper_minor=1)


def test_fx_conversion_honors_both_currency_minor_exponents() -> None:
    result = calculate_budget(
        request(
            cost(
                "tickets",
                lower=100,
                currency="JPY",
                basis=PricingBasis.PER_OCCURRENCE,
                occurrences=2,
            ),
            display_currency="USD",
            exchange_rates=(rate("JPY", "USD", "0.0067"),),
        )
    )

    assert result.total == MoneyRange(currency="USD", lower_minor=134, upper_minor=134)


def test_fx_uses_latest_snapshot_effective_at_evaluation_time() -> None:
    old = rate(
        "USD",
        "JPY",
        "100",
        effective_at=NOW - timedelta(days=2),
        expires_at=NOW + timedelta(days=2),
    )
    current = rate(
        "USD",
        "JPY",
        "150",
        effective_at=NOW - timedelta(days=1),
        expires_at=NOW + timedelta(days=1),
    )
    future = rate(
        "USD",
        "JPY",
        "999",
        effective_at=NOW + timedelta(seconds=1),
        expires_at=NOW + timedelta(days=3),
    )

    result = calculate_budget(
        request(
            cost("museum", lower=100, currency="USD"),
            exchange_rates=(future, old, current),
        )
    )

    assert result.lines[0].exchange_rate is current
    assert result.total == MoneyRange(currency="JPY", lower_minor=150, upper_minor=150)


@pytest.mark.parametrize(
    "exchange_rates",
    [
        (rate("JPY", "USD", "0.0067"),),
        (rate("USD", "EUR", "0.9"), rate("EUR", "JPY", "165")),
    ],
)
def test_fx_never_inverts_or_triangulates_rates(
    exchange_rates: tuple[ExchangeRateSnapshot, ...],
) -> None:
    result = calculate_budget(
        request(
            cost("foreign-cost", lower=100, currency="USD"),
            exchange_rates=exchange_rates,
        )
    )

    assert result.status is None
    assert result.total is None
    assert result.issues[0].code is BudgetIssueCode.EXCHANGE_RATE_MISSING


@pytest.mark.parametrize(
    "unusable_rate",
    [
        rate(
            "USD",
            "JPY",
            "150",
            effective_at=NOW - timedelta(days=2),
            expires_at=NOW,
        ),
        rate(
            "USD",
            "JPY",
            "150",
            effective_at=NOW + timedelta(seconds=1),
            expires_at=NOW + timedelta(days=1),
        ),
    ],
)
def test_expired_or_not_yet_effective_rate_is_stale(
    unusable_rate: ExchangeRateSnapshot,
) -> None:
    result = calculate_budget(
        request(
            cost("foreign-cost", lower=100, currency="USD"),
            exchange_rates=(unusable_rate,),
        )
    )

    assert not result.is_complete
    assert result.issues[0].code is BudgetIssueCode.EXCHANGE_RATE_STALE


def test_missing_currency_definition_is_a_stable_issue() -> None:
    result = calculate_budget(
        request(
            cost("foreign-cost", lower=100, currency="USD"),
            currencies=(JPY,),
            exchange_rates=(rate("USD", "JPY", "150"),),
        )
    )

    assert result.issues == (result.issues[0],)
    assert result.issues[0].code is BudgetIssueCode.CURRENCY_DEFINITION_MISSING
    assert result.issues[0].source_currency == "USD"
    assert result.status is None


def test_incomplete_category_is_not_reported_as_a_complete_partial_subtotal() -> None:
    result = calculate_budget(
        request(
            cost("known-meal", lower=1_000, category=CostCategory.FOOD),
            cost(
                "unknown-meal",
                lower=10,
                currency="USD",
                category=CostCategory.FOOD,
            ),
            cost("known-ticket", lower=500, category=CostCategory.ADMISSION),
        )
    )

    assert [subtotal.category for subtotal in result.category_totals] == [CostCategory.ADMISSION]
    assert result.total is None


def test_missing_display_currency_definition_stops_before_line_calculation() -> None:
    result = calculate_budget(
        request(
            cost("meal", lower=1_000),
            currencies=(USD,),
        )
    )

    assert result.lines == ()
    assert result.issues[0].scope is BudgetIssueScope.CURRENCY
    assert result.issues[0].source_currency == "JPY"


def test_category_and_line_order_are_independent_of_input_order() -> None:
    unordered = (
        cost("z-meal", lower=300, category=CostCategory.FOOD),
        cost("train", lower=800, category=CostCategory.INTERCITY_TRANSPORT),
        cost("a-meal", lower=200, category=CostCategory.FOOD),
        cost("hotel", lower=1_000, category=CostCategory.ACCOMMODATION),
    )

    result = calculate_budget(request(*unordered))

    assert [line.item_id for line in result.lines] == [
        "hotel",
        "train",
        "a-meal",
        "z-meal",
    ]
    assert [subtotal.category for subtotal in result.category_totals] == [
        CostCategory.ACCOMMODATION,
        CostCategory.INTERCITY_TRANSPORT,
        CostCategory.FOOD,
    ]
    assert result.category_totals[-1].amount == MoneyRange(
        currency="JPY",
        lower_minor=500,
        upper_minor=500,
    )


def test_contingency_uses_ceil_for_both_interval_endpoints() -> None:
    result = calculate_budget(
        request(
            cost("range", lower=1, upper=11),
            contingency_basis_points=1_000,
        )
    )

    assert result.subtotal == MoneyRange(currency="JPY", lower_minor=1, upper_minor=11)
    assert result.contingency == MoneyRange(currency="JPY", lower_minor=1, upper_minor=2)
    assert result.total == MoneyRange(currency="JPY", lower_minor=2, upper_minor=13)


@pytest.mark.parametrize(
    ("lower", "upper", "budget_minor", "expected"),
    [
        (800, 1_000, 1_000, BudgetStatus.WITHIN),
        (800, 1_001, 1_000, BudgetStatus.AT_RISK),
        (1_001, 1_200, 1_000, BudgetStatus.OVER),
    ],
)
def test_budget_status_uses_the_complete_conservative_interval(
    lower: int,
    upper: int,
    budget_minor: int,
    expected: BudgetStatus,
) -> None:
    result = calculate_budget(
        request(
            cost("range", lower=lower, upper=upper),
            budget_minor=budget_minor,
        )
    )

    assert result.status is expected


def test_item_expansion_overflow_returns_no_misleading_total() -> None:
    result = calculate_budget(
        request(
            cost("too-large", lower=MAX_MINOR_AMOUNT, basis=PricingBasis.PER_PERSON),
            party_size=2,
        )
    )

    assert result.lines == ()
    assert result.total is None
    assert result.status is None
    assert result.issues[0].code is BudgetIssueCode.AMOUNT_OVERFLOW
    assert result.issues[0].scope is BudgetIssueScope.ITEM


def test_fx_conversion_overflow_returns_the_same_stable_issue() -> None:
    result = calculate_budget(
        request(
            cost("too-large-after-fx", lower=1, currency="USD"),
            exchange_rates=(rate("USD", "JPY", "1e22"),),
        )
    )

    assert result.issues[0].code is BudgetIssueCode.AMOUNT_OVERFLOW
    assert result.issues[0].item_id == "too-large-after-fx"


def test_category_sum_overflow_is_identified() -> None:
    result = calculate_budget(
        request(
            cost("large", lower=MAX_MINOR_AMOUNT, category=CostCategory.FOOD),
            cost("small", lower=1, category=CostCategory.FOOD),
        )
    )

    assert len(result.lines) == 2
    assert result.category_totals == ()
    assert result.issues[0].scope is BudgetIssueScope.CATEGORY
    assert result.issues[0].category is CostCategory.FOOD


def test_cross_category_subtotal_overflow_is_identified() -> None:
    result = calculate_budget(
        request(
            cost("hotel", lower=MAX_MINOR_AMOUNT, category=CostCategory.ACCOMMODATION),
            cost("meal", lower=1, category=CostCategory.FOOD),
        )
    )

    assert len(result.category_totals) == 2
    assert result.issues[0].scope is BudgetIssueScope.SUBTOTAL
    assert result.total is None


def test_total_with_ceil_contingency_overflow_is_identified() -> None:
    result = calculate_budget(
        request(
            cost("maximum", lower=MAX_MINOR_AMOUNT),
            contingency_basis_points=1,
        )
    )

    assert result.subtotal == MoneyRange(
        currency="JPY",
        lower_minor=MAX_MINOR_AMOUNT,
        upper_minor=MAX_MINOR_AMOUNT,
    )
    assert result.contingency is not None
    assert result.issues[0].scope is BudgetIssueScope.TOTAL
    assert result.total is None


def test_issue_order_is_stable_regardless_of_input_order() -> None:
    result = calculate_budget(
        request(
            cost("z", lower=1, currency="USD"),
            cost("a", lower=1, currency="USD"),
        )
    )

    assert [issue.item_id for issue in result.issues] == ["a", "z"]


def test_empty_cost_set_has_a_complete_zero_total() -> None:
    result = calculate_budget(request(budget_minor=0, contingency_basis_points=2_500))

    assert result.is_complete
    assert result.category_totals == ()
    assert result.total == MoneyRange(currency="JPY", lower_minor=0, upper_minor=0)
    assert result.status is BudgetStatus.WITHIN


def test_domain_values_are_frozen() -> None:
    money = Money(currency="JPY", amount_minor=100)

    with pytest.raises(FrozenInstanceError):
        money.amount_minor = 200  # type: ignore[misc]


@pytest.mark.parametrize(
    "invalid_money",
    [
        ("jpy", 1),
        ("JPY", -1),
        ("JPY", True),
        ("JPY", MAX_MINOR_AMOUNT + 1),
    ],
)
def test_money_rejects_non_minor_unit_or_out_of_range_values(
    invalid_money: tuple[str, int],
) -> None:
    with pytest.raises((TypeError, ValueError)):
        Money(currency=invalid_money[0], amount_minor=invalid_money[1])


def test_request_rejects_ambiguous_duplicate_identifiers_and_snapshots() -> None:
    duplicate_item = cost("same", lower=1)
    with pytest.raises(ValueError, match="item_id"):
        request(duplicate_item, duplicate_item)

    duplicate_currency = CurrencyDefinition(currency="JPY", minor_unit_exponent=0)
    with pytest.raises(ValueError, match="currency definitions"):
        request(currencies=(JPY, duplicate_currency))

    snapshot = rate("USD", "JPY", "150")
    conflicting_snapshot = rate("USD", "JPY", "151")
    with pytest.raises(ValueError, match="exchange-rate snapshots"):
        request(exchange_rates=(snapshot, conflicting_snapshot))


def test_exchange_rate_requires_decimal_and_utc_freshness_window() -> None:
    with pytest.raises(TypeError, match="Decimal"):
        ExchangeRateSnapshot(
            base_currency="USD",
            quote_currency="JPY",
            rate=150,  # type: ignore[arg-type]
            effective_at=NOW,
            expires_at=NOW + timedelta(hours=1),
        )
    with pytest.raises(ValueError, match="UTC-aware"):
        ExchangeRateSnapshot(
            base_currency="USD",
            quote_currency="JPY",
            rate=Decimal("150"),
            effective_at=NOW.replace(tzinfo=None),
            expires_at=NOW + timedelta(hours=1),
        )
    with pytest.raises(ValueError, match="later"):
        rate("USD", "JPY", "150", effective_at=NOW, expires_at=NOW)


def test_occurrences_are_only_valid_for_per_occurrence_prices() -> None:
    with pytest.raises(ValueError, match="occurrences"):
        cost("fixed", lower=1, occurrences=2)


def test_contingency_basis_points_are_bounded() -> None:
    with pytest.raises(ValueError, match="contingency_basis_points"):
        request(contingency_basis_points=10_001)
