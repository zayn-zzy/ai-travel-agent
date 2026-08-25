"""Strict immutable snapshots exchanged by the planning agent workflow.

The schemas in this module are deliberately persistence- and provider-neutral.  A
worker may build a :class:`TripSnapshot` from any repository implementation and
persist the JSON representation of :class:`PublishedPlanSnapshot` without keeping
an ORM session alive while the workflow runs.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import Annotated
from uuid import UUID  # noqa: TC003 - Pydantic resolves this annotation at runtime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

MAX_AGENT_TEXT = 2_000
MAX_DAYS = 31
MAX_ITEMS_PER_DAY = 9
MAX_CANDIDATES = 20
MAX_CITATIONS = 100
MAX_WARNINGS = 100


class AgentSchema(BaseModel):
    """Strict, immutable base used at every model and tool boundary."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
        validate_default=True,
    )


class TripPace(str, Enum):
    """Stable pace values copied from the authoritative trip aggregate."""

    SLOW = "slow"
    MODERATE = "moderate"
    ACTIVE = "active"


class ParticipantAgeGroup(str, Enum):
    """Privacy-preserving age bands used by requirement analysis."""

    INFANT = "infant"
    CHILD = "child"
    ADULT = "adult"
    SENIOR = "senior"


class MoneySnapshot(AgentSchema):
    """Exact money in a declared ISO-4217-style minor unit."""

    amount_minor: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000_000)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    minor_unit_exponent: Annotated[int, Field(strict=True, ge=0, le=6)] = 0


class ParticipantSnapshot(AgentSchema):
    """One traveler group from the confirmed trip requirements."""

    age_group: ParticipantAgeGroup
    mobility_profile: Annotated[str, Field(min_length=1, max_length=100)] = "standard"
    count: Annotated[int, Field(strict=True, ge=1, le=20)]


class PreferenceSnapshot(AgentSchema):
    """One confirmed hard constraint or weighted preference."""

    category: Annotated[str, Field(min_length=1, max_length=50)]
    value: Annotated[str, Field(min_length=1, max_length=255)]
    weight: Annotated[float, Field(strict=True, ge=0, le=1)] = 1.0
    hard_constraint: bool = False


class TripSnapshot(AgentSchema):
    """Complete immutable input copied before a worker starts planning."""

    trip_id: UUID
    revision: Annotated[int, Field(strict=True, ge=1)]
    destination: Annotated[str, Field(min_length=1, max_length=500)]
    destination_place_id: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    start_date: date
    end_date: date
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    locale: Annotated[
        str,
        Field(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"),
    ] = "zh-CN"
    region_code: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] | None = "JP"
    budget: MoneySnapshot
    party: Annotated[tuple[ParticipantSnapshot, ...], Field(min_length=1, max_length=20)]
    preferences: Annotated[tuple[PreferenceSnapshot, ...], Field(max_length=30)] = ()
    pace: TripPace = TripPace.MODERATE
    special_requirements: Annotated[str, Field(min_length=1, max_length=MAX_AGENT_TEXT)] | None = (
        None
    )

    @field_validator("timezone")
    @classmethod
    def require_iana_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        return value

    @model_validator(mode="after")
    def validate_trip(self) -> TripSnapshot:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days >= MAX_DAYS:
            raise ValueError(f"trip cannot exceed {MAX_DAYS} days")
        if sum(group.count for group in self.party) > 20:
            raise ValueError("party size cannot exceed 20")
        party_keys = {(group.age_group, group.mobility_profile.casefold()) for group in self.party}
        if len(party_keys) != len(self.party):
            raise ValueError("participant groups must be unique")
        preference_keys = {
            (preference.category.casefold(), preference.value.casefold())
            for preference in self.preferences
        }
        if len(preference_keys) != len(self.preferences):
            raise ValueError("preferences must be unique")
        return self

    @property
    def party_size(self) -> int:
        """Return the confirmed traveler count without model inference."""
        return sum(group.count for group in self.party)


class SecurityFlag(str, Enum):
    """Stable handling flags; never echo the suspicious input into audit data."""

    PROMPT_INJECTION = "prompt_injection"
    SENSITIVE_TEXT_REDACTED = "sensitive_text_redacted"
    CONTROL_CHARACTERS_REMOVED = "control_characters_removed"


class PlaceInterest(str, Enum):
    """Small planning taxonomy aligned with the provider place contract."""

    ATTRACTION = "attraction"
    CULTURE = "culture"
    NATURE = "nature"
    FOOD = "food"
    SHOPPING = "shopping"
    LODGING = "lodging"
    TRANSPORT = "transport"
    ENTERTAINMENT = "entertainment"
    OTHER = "other"


class RequirementAnalysis(AgentSchema):
    """Narrow structured model output; authoritative Trip fields are excluded."""

    destination_is_ambiguous: bool = False
    blocking_questions: Annotated[tuple[str, ...], Field(max_length=5)] = ()
    interests: Annotated[tuple[PlaceInterest, ...], Field(min_length=1, max_length=8)]
    search_terms: Annotated[tuple[str, ...], Field(min_length=1, max_length=6)]

    @field_validator("blocking_questions")
    @classmethod
    def bound_questions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not question or len(question) > 300 for question in value):
            raise ValueError("blocking questions must contain 1 to 300 characters")
        if len({question.casefold() for question in value}) != len(value):
            raise ValueError("blocking questions must be unique")
        return value

    @field_validator("interests")
    @classmethod
    def unique_interests(cls, value: tuple[PlaceInterest, ...]) -> tuple[PlaceInterest, ...]:
        if len(set(value)) != len(value):
            raise ValueError("interests must be unique")
        return value

    @field_validator("search_terms")
    @classmethod
    def validate_search_terms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not term or len(term) > 100 for term in value):
            raise ValueError("search terms must contain 1 to 100 characters")
        if len({term.casefold() for term in value}) != len(value):
            raise ValueError("search terms must be unique")
        return value

    @model_validator(mode="after")
    def require_ambiguity_question(self) -> RequirementAnalysis:
        if self.destination_is_ambiguous and not self.blocking_questions:
            raise ValueError("destination ambiguity requires a blocking question")
        return self


class SearchIntent(AgentSchema):
    """One bounded provider query derived from requirement analysis."""

    query: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    categories: Annotated[tuple[PlaceInterest, ...], Field(min_length=1, max_length=8)]

    @field_validator("categories")
    @classmethod
    def unique_categories(
        cls,
        value: tuple[PlaceInterest, ...],
    ) -> tuple[PlaceInterest, ...]:
        if len(set(value)) != len(value):
            raise ValueError("search intent categories must be unique")
        return value


class TravelBrief(AgentSchema):
    """Strict authoritative requirements plus bounded model-derived search intent."""

    trip_id: UUID
    trip_revision: Annotated[int, Field(strict=True, ge=1)]
    input_hash: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    destination_query: Annotated[str, Field(min_length=1, max_length=500)]
    destination_place_id: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    start_date: date
    end_date: date
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    locale: Annotated[str, Field(min_length=2, max_length=35)]
    region_code: Annotated[str, Field(pattern=r"^[A-Z]{2}$")] | None = None
    budget: MoneySnapshot
    party: Annotated[tuple[ParticipantSnapshot, ...], Field(min_length=1, max_length=20)]
    party_size: Annotated[int, Field(strict=True, ge=1, le=20)]
    preferences: Annotated[tuple[PreferenceSnapshot, ...], Field(max_length=30)] = ()
    pace: TripPace
    special_requirements: Annotated[str, Field(min_length=1, max_length=MAX_AGENT_TEXT)] | None
    search_intents: Annotated[tuple[SearchIntent, ...], Field(min_length=1, max_length=6)]
    blocking_questions: Annotated[tuple[str, ...], Field(max_length=5)] = ()
    security_flags: Annotated[tuple[SecurityFlag, ...], Field(max_length=3)] = ()

    @model_validator(mode="after")
    def validate_brief(self) -> TravelBrief:
        if self.end_date < self.start_date:
            raise ValueError("brief dates must be ordered")
        if self.party_size != sum(group.count for group in self.party):
            raise ValueError("party_size must equal the participant total")
        if len(set(self.security_flags)) != len(self.security_flags):
            raise ValueError("security flags must be unique")
        return self


class GeoPointSnapshot(AgentSchema):
    """WGS84 coordinate detached from a provider DTO."""

    latitude: Annotated[float, Field(strict=True, ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(strict=True, ge=-180, le=180, allow_inf_nan=False)]


class AttributionSnapshot(AgentSchema):
    """Safe plain-text attribution rendered with a citation."""

    text: Annotated[str, Field(min_length=1, max_length=500)]
    url: HttpUrl | None = None


class CitationSnapshot(AgentSchema):
    """One immutable external-source citation shared by normalized facts."""

    citation_id: Annotated[str, Field(pattern=r"^src_[a-f0-9]{24}$")]
    provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    retrieved_at: AwareDatetime
    expires_at: AwareDatetime
    source_url: HttpUrl | None = None
    attributions: Annotated[tuple[AttributionSnapshot, ...], Field(max_length=20)] = ()
    scopes: Annotated[tuple[str, ...], Field(min_length=1, max_length=20)]

    @field_validator("retrieved_at", "expires_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("citation timestamps must use UTC")
        return value

    @model_validator(mode="after")
    def validate_citation(self) -> CitationSnapshot:
        if self.expires_at <= self.retrieved_at:
            raise ValueError("citation expiry must follow retrieval")
        if len(set(self.scopes)) != len(self.scopes):
            raise ValueError("citation scopes must be unique")
        return self


class DestinationSnapshot(AgentSchema):
    """Uniquely geocoded destination used as the planning origin."""

    provider_place_id: Annotated[str, Field(min_length=1, max_length=600)]
    name_display: Annotated[str, Field(min_length=1, max_length=500)]
    formatted_address: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    location: GeoPointSnapshot
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    citation_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=5)]


class OpeningPeriodSnapshot(AgentSchema):
    """One provider-backed recurring local opening interval."""

    opens_day: Annotated[int, Field(strict=True, ge=0, le=6)]
    opens_at: time
    closes_day: Annotated[int, Field(strict=True, ge=0, le=6)]
    closes_at: time


class PlaceCandidate(AgentSchema):
    """A cited candidate that Composer may reference by its exact place ID."""

    place_id: Annotated[str, Field(min_length=1, max_length=600)]
    name_display: Annotated[str, Field(min_length=1, max_length=300)]
    name_local: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    formatted_address: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    location: GeoPointSnapshot
    categories: Annotated[tuple[PlaceInterest, ...], Field(min_length=1, max_length=10)]
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    opening_periods: Annotated[tuple[OpeningPeriodSnapshot, ...], Field(max_length=100)] | None = (
        None
    )
    opening_hours_expires_at: AwareDatetime | None = None
    citation_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=5)]

    @model_validator(mode="after")
    def validate_place(self) -> PlaceCandidate:
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("candidate categories must be unique")
        if len(set(self.citation_ids)) != len(self.citation_ids):
            raise ValueError("candidate citation IDs must be unique")
        return self


class WeatherKind(str, Enum):
    """Provider-neutral weather provenance class."""

    FORECAST = "forecast"
    CLIMATE_NORMAL = "climate_normal"
    UNAVAILABLE = "unavailable"


class DailyWeatherSnapshot(AgentSchema):
    """One cited daily weather record."""

    local_date: date
    condition: Annotated[str, Field(min_length=1, max_length=30)]
    temperature_min_celsius: Annotated[
        float,
        Field(strict=True, ge=-100, le=70, allow_inf_nan=False),
    ]
    temperature_max_celsius: Annotated[
        float,
        Field(strict=True, ge=-100, le=70, allow_inf_nan=False),
    ]
    precipitation_probability_percent: (
        Annotated[
            float,
            Field(strict=True, ge=0, le=100, allow_inf_nan=False),
        ]
        | None
    ) = None
    precipitation_millimeters: (
        Annotated[
            float,
            Field(strict=True, ge=0, allow_inf_nan=False),
        ]
        | None
    ) = None
    wind_speed_kph: (
        Annotated[
            float,
            Field(strict=True, ge=0, allow_inf_nan=False),
        ]
        | None
    ) = None
    summary: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    citation_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=5)]

    @model_validator(mode="after")
    def validate_temperatures(self) -> DailyWeatherSnapshot:
        if self.temperature_min_celsius > self.temperature_max_celsius:
            raise ValueError("weather minimum cannot exceed maximum")
        return self


class WeatherSnapshot(AgentSchema):
    """Available cited weather or an explicit no-facts degradation."""

    kind: WeatherKind
    days: Annotated[tuple[DailyWeatherSnapshot, ...], Field(max_length=MAX_DAYS)] = ()
    unavailable_reason: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    citation_ids: Annotated[tuple[str, ...], Field(max_length=5)] = ()

    @model_validator(mode="after")
    def validate_weather(self) -> WeatherSnapshot:
        if self.kind is WeatherKind.UNAVAILABLE:
            if self.days or self.unavailable_reason is None:
                raise ValueError("unavailable weather requires a reason and no facts")
        elif not self.days or self.unavailable_reason is not None or not self.citation_ids:
            raise ValueError("available weather requires cited days")
        dates = [day.local_date for day in self.days]
        if dates != sorted(set(dates)):
            raise ValueError("weather days must be unique and ordered")
        return self


class DegradationCode(str, Enum):
    """Safe, stable warnings produced when optional research fails."""

    PLACE_SEARCH_UNAVAILABLE = "place_search_unavailable"
    PLACE_DETAILS_UNAVAILABLE = "place_details_unavailable"
    WEATHER_UNAVAILABLE = "weather_unavailable"
    WEATHER_OUTSIDE_WINDOW = "weather_outside_supported_window"
    ROUTING_DEGRADED = "routing_degraded"
    WALKING_ROUTE_CAUTION = "walking_route_caution"
    OPENING_HOURS_UNKNOWN = "opening_hours_unknown"
    BUDGET_AT_RISK = "budget_at_risk"


class CandidateSet(AgentSchema):
    """Cited facts that form Composer's complete allowlist."""

    input_hash: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    destination: DestinationSnapshot
    places: Annotated[tuple[PlaceCandidate, ...], Field(max_length=MAX_CANDIDATES)]
    weather: WeatherSnapshot
    citations: Annotated[
        tuple[CitationSnapshot, ...],
        Field(min_length=1, max_length=MAX_CITATIONS),
    ]
    warnings: Annotated[tuple[DegradationCode, ...], Field(max_length=MAX_WARNINGS)] = ()

    @model_validator(mode="after")
    def validate_sources_and_allowlist(self) -> CandidateSet:
        place_ids = [place.place_id for place in self.places]
        if len(set(place_ids)) != len(place_ids):
            raise ValueError("candidate place IDs must be unique")
        citation_ids = [citation.citation_id for citation in self.citations]
        if len(set(citation_ids)) != len(citation_ids):
            raise ValueError("citation IDs must be unique")
        allowed = set(citation_ids)
        referenced = set(self.destination.citation_ids) | set(self.weather.citation_ids)
        for place in self.places:
            referenced.update(place.citation_ids)
        for day in self.weather.days:
            referenced.update(day.citation_ids)
        if not referenced <= allowed:
            raise ValueError("all external facts must reference included citations")
        if len(set(self.warnings)) != len(self.warnings):
            raise ValueError("candidate warnings must be unique")
        return self


class DraftConstraint(str, Enum):
    """Scheduling constraint requested by Composer."""

    FLEXIBLE = "flexible"
    APPOINTMENT = "appointment"
    LOCKED = "locked"


class CostCategorySnapshot(str, Enum):
    """Budget categories mirrored without exposing a dataclass boundary."""

    ACCOMMODATION = "accommodation"
    INTERCITY_TRANSPORT = "intercity_transport"
    LOCAL_TRANSPORT = "local_transport"
    ADMISSION = "admission"
    FOOD = "food"
    SHOPPING_AND_OTHER = "shopping_and_other"


class PricingBasisSnapshot(str, Enum):
    """Supported deterministic cost expansion rules."""

    FIXED = "fixed"
    PER_OCCURRENCE = "per_occurrence"
    PER_PERSON = "per_person"
    PER_NIGHT = "per_night"
    PER_PERSON_NIGHT = "per_person_night"


class DraftCost(AgentSchema):
    """An explicitly labelled estimate, never presented as a supplier price."""

    cost_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
    category: CostCategorySnapshot
    pricing_basis: PricingBasisSnapshot
    lower_minor: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000_000)]
    upper_minor: Annotated[int, Field(strict=True, ge=0, le=10_000_000_000_000)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    occurrences: Annotated[int, Field(strict=True, ge=1, le=100)] = 1
    assumption: Annotated[str, Field(min_length=1, max_length=300)]

    @model_validator(mode="after")
    def validate_range_and_basis(self) -> DraftCost:
        if self.lower_minor > self.upper_minor:
            raise ValueError("cost lower bound cannot exceed upper bound")
        if self.pricing_basis is not PricingBasisSnapshot.PER_OCCURRENCE and self.occurrences != 1:
            raise ValueError("occurrences may vary only for per_occurrence costs")
        return self


class DraftItem(AgentSchema):
    """One model-proposed visit constrained to the candidate allowlist."""

    item_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
    place_id: Annotated[str, Field(min_length=1, max_length=600)]
    duration_minutes: Annotated[int, Field(strict=True, ge=15, le=720)]
    constraint: DraftConstraint = DraftConstraint.FLEXIBLE
    appointment_start_local: time | None = None
    appointment_end_local: time | None = None
    fixed_start_local: time | None = None
    rationale: Annotated[str, Field(min_length=1, max_length=500)]
    citation_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=5)]
    costs: Annotated[tuple[DraftCost, ...], Field(max_length=8)] = ()

    @model_validator(mode="after")
    def validate_constraint_shape(self) -> DraftItem:
        if self.constraint is DraftConstraint.FLEXIBLE:
            if any(
                value is not None
                for value in (
                    self.appointment_start_local,
                    self.appointment_end_local,
                    self.fixed_start_local,
                )
            ):
                raise ValueError("flexible items cannot define fixed times")
        elif self.constraint is DraftConstraint.APPOINTMENT:
            if (
                self.appointment_start_local is None
                or self.appointment_end_local is None
                or self.fixed_start_local is not None
                or self.appointment_end_local <= self.appointment_start_local
            ):
                raise ValueError("appointment items require an ordered local window")
        elif (
            self.fixed_start_local is None
            or self.appointment_start_local is not None
            or self.appointment_end_local is not None
        ):
            raise ValueError("locked items require only fixed_start_local")
        cost_ids = [cost.cost_id for cost in self.costs]
        if len(set(cost_ids)) != len(cost_ids):
            raise ValueError("item cost IDs must be unique")
        return self


class DraftDay(AgentSchema):
    """One local calendar day proposed for deterministic optimization."""

    local_date: date
    day_start_local: time = time(9, 0)
    day_end_local: time = time(20, 0)
    items: Annotated[tuple[DraftItem, ...], Field(min_length=1, max_length=MAX_ITEMS_PER_DAY)]

    @model_validator(mode="after")
    def validate_day(self) -> DraftDay:
        if self.day_end_local <= self.day_start_local:
            raise ValueError("day end must follow day start")
        item_ids = [item.item_id for item in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("draft item IDs must be unique within a day")
        return self


class ItineraryDraft(AgentSchema):
    """Structured Composer output before deterministic routing and budgeting."""

    days: Annotated[tuple[DraftDay, ...], Field(min_length=1, max_length=MAX_DAYS)]
    summary: Annotated[str, Field(min_length=1, max_length=1_000)]

    @model_validator(mode="after")
    def validate_unique_ids(self) -> ItineraryDraft:
        dates = [day.local_date for day in self.days]
        if dates != sorted(set(dates)):
            raise ValueError("draft days must be unique and ordered")
        item_ids = [item.item_id for day in self.days for item in day.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("draft item IDs must be unique across the trip")
        cost_ids = [cost.cost_id for day in self.days for item in day.items for cost in item.costs]
        if len(set(cost_ids)) != len(cost_ids):
            raise ValueError("draft cost IDs must be unique across the trip")
        return self


class TravelModeSnapshot(str, Enum):
    """Travel mode requested for a day's route matrix."""

    WALKING = "walking"
    DRIVING = "driving"
    TRANSIT = "transit"


class OptimizedItem(AgentSchema):
    """One scheduled, cited item after deterministic route optimization."""

    item_id: str
    place_id: str
    title: str
    location: GeoPointSnapshot
    local_date: date
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    travel_from_previous_seconds: Annotated[int, Field(strict=True, ge=0)]
    wait_before_start_seconds: Annotated[int, Field(strict=True, ge=0)]
    rationale: str
    citation_ids: tuple[str, ...]
    cost_ids: tuple[str, ...] = ()


class OptimizedDay(AgentSchema):
    """One complete optimized day."""

    local_date: date
    travel_mode: TravelModeSnapshot
    items: Annotated[tuple[OptimizedItem, ...], Field(min_length=1, max_length=MAX_ITEMS_PER_DAY)]
    total_travel_seconds: Annotated[int, Field(strict=True, ge=0)]
    total_wait_seconds: Annotated[int, Field(strict=True, ge=0)]
    finishes_at: AwareDatetime
    route_citation_ids: Annotated[tuple[str, ...], Field(min_length=1, max_length=5)]


class BudgetLineSnapshot(AgentSchema):
    """One deterministically expanded cost line."""

    cost_id: str
    category: CostCategorySnapshot
    pricing_basis: PricingBasisSnapshot
    multiplier: Annotated[int, Field(strict=True, ge=0)]
    lower_minor: Annotated[int, Field(strict=True, ge=0)]
    upper_minor: Annotated[int, Field(strict=True, ge=0)]
    currency: str
    assumption: str


class CategoryTotalSnapshot(AgentSchema):
    """One complete deterministic category subtotal."""

    category: CostCategorySnapshot
    lower_minor: Annotated[int, Field(strict=True, ge=0)]
    upper_minor: Annotated[int, Field(strict=True, ge=0)]


class BudgetStatusSnapshot(str, Enum):
    """Budget engine result copied into the publishable snapshot."""

    WITHIN = "within"
    AT_RISK = "at_risk"
    OVER = "over"


class BudgetSnapshot(AgentSchema):
    """Complete or explicitly incomplete deterministic budget explanation."""

    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    budget_minor: Annotated[int, Field(strict=True, ge=0)]
    status: BudgetStatusSnapshot | None
    lines: tuple[BudgetLineSnapshot, ...]
    category_totals: tuple[CategoryTotalSnapshot, ...]
    subtotal_lower_minor: Annotated[int, Field(strict=True, ge=0)] | None
    subtotal_upper_minor: Annotated[int, Field(strict=True, ge=0)] | None
    contingency_lower_minor: Annotated[int, Field(strict=True, ge=0)] | None
    contingency_upper_minor: Annotated[int, Field(strict=True, ge=0)] | None
    total_lower_minor: Annotated[int, Field(strict=True, ge=0)] | None
    total_upper_minor: Annotated[int, Field(strict=True, ge=0)] | None
    issues: Annotated[tuple[str, ...], Field(max_length=50)] = ()

    @property
    def is_complete(self) -> bool:
        """Return whether this snapshot is safe to present as a complete total."""
        return not self.issues and self.status is not None and self.total_upper_minor is not None


class OptimizedPlan(AgentSchema):
    """Deterministic plan candidate that still requires publication gating."""

    trip_id: UUID
    trip_revision: int
    input_hash: str
    destination: DestinationSnapshot
    timezone: str
    start_date: date
    end_date: date
    summary: str
    days: Annotated[tuple[OptimizedDay, ...], Field(min_length=1, max_length=MAX_DAYS)]
    weather: WeatherSnapshot
    budget: BudgetSnapshot
    citations: Annotated[
        tuple[CitationSnapshot, ...],
        Field(min_length=1, max_length=MAX_CITATIONS),
    ]
    warnings: Annotated[tuple[DegradationCode, ...], Field(max_length=MAX_WARNINGS)] = ()


class CriticSeverity(str, Enum):
    """Severity returned by the model critic."""

    ERROR = "error"
    WARNING = "warning"


class CriticIssue(AgentSchema):
    """Bounded, non-sensitive critique suitable for a repair prompt."""

    code: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    severity: CriticSeverity
    item_ids: Annotated[tuple[str, ...], Field(max_length=10)] = ()
    message: Annotated[str, Field(min_length=1, max_length=300)]


class ModelCritique(AgentSchema):
    """Strict model opinion combined with deterministic validators by the gate."""

    publishable: bool
    issues: Annotated[tuple[CriticIssue, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def validate_decision(self) -> ModelCritique:
        has_errors = any(issue.severity is CriticSeverity.ERROR for issue in self.issues)
        if self.publishable == has_errors:
            raise ValueError("publishable must be false exactly when critic errors exist")
        return self


class GateDecision(AgentSchema):
    """Combined deterministic/model publication decision."""

    publishable: bool
    issues: Annotated[tuple[CriticIssue, ...], Field(max_length=100)] = ()

    @model_validator(mode="after")
    def validate_decision(self) -> GateDecision:
        has_errors = any(issue.severity is CriticSeverity.ERROR for issue in self.issues)
        if self.publishable == has_errors:
            raise ValueError("gate publishable flag must reflect blocking issues")
        return self


class AgentStage(str, Enum):
    """Bounded stages recorded in an Agent run audit."""

    REQUIREMENT_ANALYST = "requirement_analyst"
    RESEARCH = "research"
    COMPOSER = "composer"
    OPTIMIZER = "optimizer"
    CRITIC = "critic"
    REPAIR = "repair"
    PUBLICATION_GATE = "publication_gate"


class PlanningProgressStage(str, Enum):
    """Stable worker-visible stages used for SSE progress and lease checks."""

    REQUIREMENTS = "requirements"
    RESEARCH = "research"
    COMPOSE = "compose"
    OPTIMIZE = "optimize"
    BUDGET = "budget"
    CRITIQUE = "critique"
    REPAIR = "repair"


class PlanningProgressState(str, Enum):
    """Whether a workflow stage has begun or completed."""

    STARTED = "started"
    COMPLETED = "completed"


class PlanningProgressEvent(AgentSchema):
    """Framework-free bounded progress event; never contains user/provider text."""

    stage: PlanningProgressStage
    state: PlanningProgressState
    progress_percent: Annotated[int, Field(strict=True, ge=0, le=99)]


class StageAudit(AgentSchema):
    """Safe per-stage usage record without prompts or raw tool arguments."""

    stage: AgentStage
    model_calls: Annotated[int, Field(strict=True, ge=0)] = 0
    input_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    output_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    cost_microusd: Annotated[int, Field(strict=True, ge=0)] = 0
    tool_calls: Annotated[int, Field(strict=True, ge=0)] = 0
    elapsed_milliseconds: Annotated[int, Field(strict=True, ge=0)] = 0


class AgentRunAudit(AgentSchema):
    """Persistable resource/cost audit for the complete workflow."""

    input_hash: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    model: Annotated[str, Field(min_length=1, max_length=100)]
    stages: tuple[StageAudit, ...]
    total_input_tokens: Annotated[int, Field(strict=True, ge=0)]
    total_output_tokens: Annotated[int, Field(strict=True, ge=0)]
    total_cost_microusd: Annotated[int, Field(strict=True, ge=0)]
    total_tool_calls: Annotated[int, Field(strict=True, ge=0)]
    wall_clock_milliseconds: Annotated[int, Field(strict=True, ge=0)]
    repair_attempts: Annotated[int, Field(strict=True, ge=0)]


class PublishedPlanSnapshot(AgentSchema):
    """Immutable JSON-ready version passed to the persistence publisher."""

    trip_id: UUID
    trip_revision: Annotated[int, Field(strict=True, ge=1)]
    input_hash: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    destination: DestinationSnapshot
    timezone: str
    start_date: date
    end_date: date
    summary: str
    days: tuple[OptimizedDay, ...]
    weather: WeatherSnapshot
    budget: BudgetSnapshot
    citations: tuple[CitationSnapshot, ...]
    warnings: tuple[DegradationCode, ...]
    published_at: AwareDatetime
    audit: AgentRunAudit

    @field_validator("published_at")
    @classmethod
    def publication_uses_utc(cls, value: datetime) -> datetime:
        if value.utcoffset() != timedelta(0):
            raise ValueError("published_at must use UTC")
        return value


class PlanningStatus(str, Enum):
    """Terminal outcome consumed by a worker without inspecting exceptions."""

    PUBLISHED = "published"
    NEEDS_INPUT = "needs_input"
    FAILED = "failed"


class PlanningFailureCode(str, Enum):
    """Safe stable terminal failures exposed by the orchestration boundary."""

    MODEL_UNAVAILABLE = "model_unavailable"
    BUDGET_EXCEEDED = "agent_budget_exceeded"
    DESTINATION_NOT_FOUND = "destination_not_found"
    RESEARCH_UNAVAILABLE = "research_unavailable"
    ROUTING_UNAVAILABLE = "routing_unavailable"
    NO_CANDIDATES = "no_candidates"
    INVALID_MODEL_OUTPUT = "invalid_model_output"
    ROUTE_INFEASIBLE = "route_infeasible"
    PUBLICATION_REJECTED = "publication_rejected"
    INTERNAL_ERROR = "internal_error"


class PlanningOutcome(AgentSchema):
    """Exhaustive terminal union for the async worker/publisher boundary."""

    status: PlanningStatus
    plan: PublishedPlanSnapshot | None = None
    questions: Annotated[tuple[str, ...], Field(max_length=5)] = ()
    failure_code: PlanningFailureCode | None = None
    audit: AgentRunAudit

    @field_validator("questions")
    @classmethod
    def validate_questions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not question or len(question) > 500 for question in value):
            raise ValueError("questions must contain 1 to 500 characters")
        if len(set(value)) != len(value):
            raise ValueError("questions must be unique")
        return value

    @model_validator(mode="after")
    def validate_terminal_shape(self) -> PlanningOutcome:
        if self.status is PlanningStatus.PUBLISHED:
            if self.plan is None or self.questions or self.failure_code is not None:
                raise ValueError("published outcomes require only a plan")
        elif self.status is PlanningStatus.NEEDS_INPUT:
            if self.plan is not None or not self.questions or self.failure_code is not None:
                raise ValueError("needs_input outcomes require only questions")
        elif self.plan is not None or self.questions or self.failure_code is None:
            raise ValueError("failed outcomes require only a failure code")
        if self.plan is not None and self.plan.audit != self.audit:
            raise ValueError("published plan and outcome audits must match")
        return self
