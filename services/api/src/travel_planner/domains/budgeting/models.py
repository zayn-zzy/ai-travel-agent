"""Provider-neutral values used by the deterministic budget engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum

MAX_MINOR_AMOUNT = (1 << 63) - 1
BASIS_POINTS_DENOMINATOR = 10_000
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


class CostCategory(str, Enum):
    """Stable cost buckets shown in a plan budget."""

    ACCOMMODATION = "accommodation"
    INTERCITY_TRANSPORT = "intercity_transport"
    LOCAL_TRANSPORT = "local_transport"
    ADMISSION = "admission"
    FOOD = "food"
    SHOPPING_AND_OTHER = "shopping_and_other"


class PricingBasis(str, Enum):
    """Rule used to expand one quoted price into a trip cost."""

    FIXED = "fixed"
    PER_OCCURRENCE = "per_occurrence"
    PER_PERSON = "per_person"
    PER_NIGHT = "per_night"
    PER_PERSON_NIGHT = "per_person_night"


class BudgetStatus(str, Enum):
    """Relationship between a complete conservative interval and the budget."""

    WITHIN = "within"
    AT_RISK = "at_risk"
    OVER = "over"


class BudgetIssueCode(str, Enum):
    """Stable reasons why an evaluation could not produce a complete total."""

    CURRENCY_DEFINITION_MISSING = "currency_definition_missing"
    EXCHANGE_RATE_MISSING = "exchange_rate_missing"
    EXCHANGE_RATE_STALE = "exchange_rate_stale"
    AMOUNT_OVERFLOW = "amount_overflow"


class BudgetIssueScope(str, Enum):
    """Bounded location at which a budget issue occurred."""

    CURRENCY = "currency"
    ITEM = "item"
    CATEGORY = "category"
    SUBTOTAL = "subtotal"
    TOTAL = "total"


def _require_exact_int(value: int, *, name: str, minimum: int, maximum: int) -> None:
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")


def _require_currency_code(value: str, *, name: str = "currency") -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if _CURRENCY_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{name} must be a three-letter uppercase currency code")


def _require_utc(value: datetime, *, name: str) -> None:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"{name} must be a UTC-aware datetime")


@dataclass(frozen=True, slots=True)
class Money:
    """One non-negative monetary amount stored in the currency's minor unit."""

    currency: str
    amount_minor: int

    def __post_init__(self) -> None:
        _require_currency_code(self.currency)
        _require_exact_int(
            self.amount_minor,
            name="amount_minor",
            minimum=0,
            maximum=MAX_MINOR_AMOUNT,
        )


@dataclass(frozen=True, slots=True)
class MoneyRange:
    """Inclusive low/high estimate in integer minor units."""

    currency: str
    lower_minor: int
    upper_minor: int

    def __post_init__(self) -> None:
        _require_currency_code(self.currency)
        _require_exact_int(
            self.lower_minor,
            name="lower_minor",
            minimum=0,
            maximum=MAX_MINOR_AMOUNT,
        )
        _require_exact_int(
            self.upper_minor,
            name="upper_minor",
            minimum=0,
            maximum=MAX_MINOR_AMOUNT,
        )
        if self.lower_minor > self.upper_minor:
            raise ValueError("lower_minor must not exceed upper_minor")


@dataclass(frozen=True, slots=True)
class CurrencyDefinition:
    """Minor-unit exponent needed for deterministic cross-currency conversion."""

    currency: str
    minor_unit_exponent: int

    def __post_init__(self) -> None:
        _require_currency_code(self.currency)
        _require_exact_int(
            self.minor_unit_exponent,
            name="minor_unit_exponent",
            minimum=0,
            maximum=6,
        )


@dataclass(frozen=True, slots=True)
class ExchangeRateSnapshot:
    """A directed rate where quote major units equal base major units times rate."""

    base_currency: str
    quote_currency: str
    rate: Decimal
    effective_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        _require_currency_code(self.base_currency, name="base_currency")
        _require_currency_code(self.quote_currency, name="quote_currency")
        if self.base_currency == self.quote_currency:
            raise ValueError("exchange-rate currencies must differ")
        if not isinstance(self.rate, Decimal):
            raise TypeError("rate must be a Decimal")
        if not self.rate.is_finite() or self.rate <= 0:
            raise ValueError("rate must be finite and positive")
        _require_utc(self.effective_at, name="effective_at")
        _require_utc(self.expires_at, name="expires_at")
        if self.expires_at <= self.effective_at:
            raise ValueError("expires_at must be later than effective_at")


@dataclass(frozen=True, slots=True)
class CostEstimate:
    """One quoted unit-price range and its expansion rule."""

    item_id: str
    category: CostCategory
    pricing_basis: PricingBasis
    unit_price: MoneyRange
    occurrences: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.item_id, str):
            raise TypeError("item_id must be a string")
        if not self.item_id or self.item_id != self.item_id.strip() or len(self.item_id) > 128:
            raise ValueError("item_id must be 1-128 non-whitespace-trimmed characters")
        if not isinstance(self.category, CostCategory):
            raise TypeError("category must be a CostCategory")
        if not isinstance(self.pricing_basis, PricingBasis):
            raise TypeError("pricing_basis must be a PricingBasis")
        if not isinstance(self.unit_price, MoneyRange):
            raise TypeError("unit_price must be a MoneyRange")
        _require_exact_int(
            self.occurrences,
            name="occurrences",
            minimum=1,
            maximum=MAX_MINOR_AMOUNT,
        )
        if self.pricing_basis is not PricingBasis.PER_OCCURRENCE and self.occurrences != 1:
            raise ValueError("occurrences may differ from one only for per_occurrence prices")


@dataclass(frozen=True, slots=True)
class BudgetRequest:
    """All deterministic inputs required to evaluate one trip budget."""

    budget: Money
    party_size: int
    night_count: int
    items: tuple[CostEstimate, ...]
    currencies: tuple[CurrencyDefinition, ...]
    exchange_rates: tuple[ExchangeRateSnapshot, ...]
    evaluated_at: datetime
    contingency_basis_points: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.budget, Money):
            raise TypeError("budget must be Money")
        _require_exact_int(
            self.party_size,
            name="party_size",
            minimum=1,
            maximum=MAX_MINOR_AMOUNT,
        )
        _require_exact_int(
            self.night_count,
            name="night_count",
            minimum=0,
            maximum=MAX_MINOR_AMOUNT,
        )
        _require_exact_int(
            self.contingency_basis_points,
            name="contingency_basis_points",
            minimum=0,
            maximum=BASIS_POINTS_DENOMINATOR,
        )
        _require_utc(self.evaluated_at, name="evaluated_at")
        if not isinstance(self.items, tuple) or not all(
            isinstance(item, CostEstimate) for item in self.items
        ):
            raise TypeError("items must be a tuple of CostEstimate values")
        if not isinstance(self.currencies, tuple) or not all(
            isinstance(currency, CurrencyDefinition) for currency in self.currencies
        ):
            raise TypeError("currencies must be a tuple of CurrencyDefinition values")
        if not isinstance(self.exchange_rates, tuple) or not all(
            isinstance(rate, ExchangeRateSnapshot) for rate in self.exchange_rates
        ):
            raise TypeError("exchange_rates must be a tuple of ExchangeRateSnapshot values")

        item_ids = [item.item_id for item in self.items]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("item_id values must be unique")
        currency_codes = [currency.currency for currency in self.currencies]
        if len(currency_codes) != len(set(currency_codes)):
            raise ValueError("currency definitions must be unique")
        snapshot_keys = [
            (rate.base_currency, rate.quote_currency, rate.effective_at)
            for rate in self.exchange_rates
        ]
        if len(snapshot_keys) != len(set(snapshot_keys)):
            raise ValueError("exchange-rate snapshots must be unique per pair and effective time")


@dataclass(frozen=True, slots=True)
class BudgetLine:
    """One successfully expanded and converted cost item."""

    item_id: str
    category: CostCategory
    pricing_basis: PricingBasis
    multiplier: int
    unit_price: MoneyRange
    converted_total: MoneyRange
    exchange_rate: ExchangeRateSnapshot | None


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    """A complete subtotal for one cost category."""

    category: CostCategory
    amount: MoneyRange


@dataclass(frozen=True, slots=True)
class BudgetIssue:
    """Machine-readable calculation issue without provider-specific details."""

    code: BudgetIssueCode
    scope: BudgetIssueScope
    target_currency: str
    item_id: str | None = None
    source_currency: str | None = None
    category: CostCategory | None = None


@dataclass(frozen=True, slots=True)
class BudgetResult:
    """Complete totals, or safe partial lines plus issues when totals are unavailable."""

    budget: Money
    lines: tuple[BudgetLine, ...]
    category_totals: tuple[CategoryTotal, ...]
    subtotal: MoneyRange | None
    contingency: MoneyRange | None
    total: MoneyRange | None
    status: BudgetStatus | None
    issues: tuple[BudgetIssue, ...]

    @property
    def is_complete(self) -> bool:
        """Return whether totals and budget status are safe to present as complete."""
        return not self.issues
