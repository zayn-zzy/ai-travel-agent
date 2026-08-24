"""Provider-neutral exchange-rate contracts."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Protocol, runtime_checkable

from pydantic import AwareDatetime, Field, field_validator, model_validator

from travel_planner.providers.contracts.common import CurrencyCode, ProviderDTO, SourceMetadata


class ExchangeRateRequest(ProviderDTO):
    """Request the rate for one directed currency pair."""

    base_currency: CurrencyCode
    quote_currency: CurrencyCode

    @model_validator(mode="after")
    def require_distinct_currencies(self) -> ExchangeRateRequest:
        if self.base_currency == self.quote_currency:
            raise ValueError("base and quote currencies must differ")
        return self


class ExchangeRate(ProviderDTO):
    """A directed Decimal rate where quote amount equals base amount times rate."""

    base_currency: CurrencyCode
    quote_currency: CurrencyCode
    rate: Annotated[
        Decimal,
        Field(strict=True, gt=Decimal("0"), max_digits=30, decimal_places=18),
    ]
    effective_at: AwareDatetime
    source: SourceMetadata

    @field_validator("rate")
    @classmethod
    def require_finite_rate(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("exchange rate must be finite")
        return value

    @field_validator("effective_at")
    @classmethod
    def require_utc_effective_time(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("effective_at must use UTC")
        return value

    @model_validator(mode="after")
    def require_matching_pair(self) -> ExchangeRate:
        if self.base_currency == self.quote_currency:
            raise ValueError("base and quote currencies must differ")
        return self


@runtime_checkable
class CurrencyProvider(Protocol):
    """Port implemented by any exchange-rate adapter."""

    async def get_exchange_rate(self, request: ExchangeRateRequest) -> ExchangeRate:
        """Return one directed rate without performing amount conversion or rounding."""
        ...
