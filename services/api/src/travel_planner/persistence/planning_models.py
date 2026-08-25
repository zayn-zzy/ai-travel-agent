"""Persistence mappings for asynchronous planning jobs and immutable plans."""

# ruff: noqa: TC003 -- SQLAlchemy resolves mapped annotations at runtime.

from __future__ import annotations

from datetime import date, datetime
from enum import Enum as PythonEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from travel_planner.persistence.base import Base
from travel_planner.persistence.models import TimestampMixin, UUIDPrimaryKeyMixin


class PlanStatus(str, PythonEnum):
    """Lifecycle of a user-visible plan aggregate."""

    QUEUED = "queued"
    GENERATING = "generating"
    NEEDS_INPUT = "needs_input"
    READY = "ready"
    FAILED = "failed"
    ARCHIVED = "archived"


class PlanVersionTrigger(str, PythonEnum):
    """Reason an immutable plan version was produced."""

    INITIAL = "initial"
    FEEDBACK = "feedback"
    MANUAL = "manual"


class PlanValidationStatus(str, PythonEnum):
    """Publication-gate result stored with a version snapshot."""

    VALID = "valid"
    DEGRADED = "degraded"


class PlanBudgetStatus(str, PythonEnum):
    """Deterministically recomputed budget result shown to users."""

    WITHIN = "within"
    AT_RISK = "at_risk"
    OVER = "over"


class PlanningJobType(str, PythonEnum):
    """Bounded planning operations understood by the worker."""

    INITIAL_PLAN = "initial_plan"
    REPLAN = "replan"


class PlanningJobStatus(str, PythonEnum):
    """Durable job states, including the explicit needs-input terminal state."""

    QUEUED = "queued"
    RUNNING = "running"
    NEEDS_INPUT = "needs_input"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PlanningJobStage(str, PythonEnum):
    """Monotonic, code-owned planning stages exposed through progress APIs."""

    QUEUED = "queued"
    REQUIREMENTS = "requirements"
    RESEARCH = "research"
    COMPOSE = "compose"
    OPTIMIZE = "optimize"
    BUDGET = "budget"
    CRITIQUE = "critique"
    PUBLISH = "publish"
    COMPLETE = "complete"


class PlanningJobEventType(str, PythonEnum):
    """Stable SSE event names."""

    QUEUED = "job.queued"
    STARTED = "job.started"
    STAGE_CHANGED = "job.stage_changed"
    PROGRESS = "job.progress"
    RETRY_SCHEDULED = "job.retry_scheduled"
    NEEDS_INPUT = "job.needs_input"
    COMPLETED = "job.completed"
    FAILED = "job.failed"
    CANCELLED = "job.cancelled"


class ItineraryItemKind(str, PythonEnum):
    """Small presentation-neutral itinerary taxonomy."""

    ACTIVITY = "activity"
    MEAL = "meal"
    TRANSPORT = "transport"
    REST = "rest"
    LODGING = "lodging"


class ItineraryItemStatus(str, PythonEnum):
    """Whether an item is ordinary or carries a recognizable warning."""

    PLANNED = "planned"
    DEGRADED = "degraded"


class AgentRunStatus(str, PythonEnum):
    """Audit lifecycle for one model-backed specialist invocation."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


PLAN_STATUS_TYPE = Enum(
    PlanStatus,
    name="plan_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
PLAN_TRIGGER_TYPE = Enum(
    PlanVersionTrigger,
    name="plan_version_trigger",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
PLAN_VALIDATION_TYPE = Enum(
    PlanValidationStatus,
    name="plan_validation_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
PLAN_BUDGET_STATUS_TYPE = Enum(
    PlanBudgetStatus,
    name="plan_budget_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
JOB_TYPE_TYPE = Enum(
    PlanningJobType,
    name="planning_job_type",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
JOB_STATUS_TYPE = Enum(
    PlanningJobStatus,
    name="planning_job_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
JOB_STAGE_TYPE = Enum(
    PlanningJobStage,
    name="planning_job_stage",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
EVENT_TYPE_TYPE = Enum(
    PlanningJobEventType,
    name="planning_job_event_type",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
ITEM_KIND_TYPE = Enum(
    ItineraryItemKind,
    name="itinerary_item_kind",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
ITEM_STATUS_TYPE = Enum(
    ItineraryItemStatus,
    name="itinerary_item_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)
AGENT_RUN_STATUS_TYPE = Enum(
    AgentRunStatus,
    name="agent_run_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)


class Plan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A mutable pointer to immutable itinerary versions for one Trip."""

    __tablename__ = "plans"
    __table_args__ = (
        UniqueConstraint("trip_id", name="uq_plans_trip_id"),
        UniqueConstraint("id", "trip_id", name="uq_plans_id_trip_id"),
        CheckConstraint(
            "status IN ('queued', 'generating', 'needs_input', 'ready', 'failed', 'archived')",
            name="status",
        ),
        CheckConstraint("trip_revision >= 1", name="trip_revision_positive"),
        ForeignKeyConstraint(
            ["id", "current_version_id"],
            ["plan_versions.plan_id", "plan_versions.id"],
            name="fk_plans_current_version_same_plan",
            use_alter=True,
        ),
        Index("ix_plans_trip_id", "trip_id"),
    )

    trip_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("trips.id", name="fk_plans_trip_id_trips", ondelete="CASCADE"),
        nullable=False,
    )
    trip_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[PlanStatus] = mapped_column(
        PLAN_STATUS_TYPE,
        default=PlanStatus.QUEUED,
        server_default=PlanStatus.QUEUED.value,
        nullable=False,
    )
    current_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    trip: Mapped[Any] = relationship("Trip", back_populates="plans")
    versions: Mapped[list[PlanVersion]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="PlanVersion.plan_id",
    )
    jobs: Mapped[list[PlanningJob]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanningJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable, lease-claimed work item and authoritative queue record."""

    __tablename__ = "planning_jobs"
    __table_args__ = (
        UniqueConstraint(
            "requested_by",
            "type",
            "idempotency_key",
            name="uq_planning_jobs_request_idempotency",
        ),
        UniqueConstraint("id", "plan_id", name="uq_planning_jobs_id_plan_id"),
        CheckConstraint("type IN ('initial_plan', 'replan')", name="type"),
        CheckConstraint(
            "status IN ('queued', 'running', 'needs_input', 'succeeded', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint(
            "stage IN ('queued', 'requirements', 'research', 'compose', 'optimize', "
            "'budget', 'critique', 'publish', 'complete')",
            name="stage",
        ),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("attempt_count BETWEEN 0 AND max_attempts", name="attempt_range"),
        CheckConstraint("max_attempts BETWEEN 1 AND 10", name="max_attempts_range"),
        CheckConstraint("next_event_sequence >= 1", name="event_sequence_positive"),
        CheckConstraint(
            "length(request_hash) = 64 AND request_hash = lower(request_hash)",
            name="request_hash_format",
        ),
        CheckConstraint(
            "length(trace_id) = 32 AND trace_id = lower(trace_id)",
            name="trace_id_format",
        ),
        CheckConstraint(
            "error_code IS NULL OR length(error_code) BETWEEN 2 AND 64",
            name="error_code_length",
        ),
        Index("ix_planning_jobs_plan_id", "plan_id"),
        Index("ix_planning_jobs_queue", "status", "available_at", "created_at"),
    )

    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("plans.id", name="fk_planning_jobs_plan_id_plans", ondelete="CASCADE"),
        nullable=False,
    )
    requested_by: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_planning_jobs_requested_by_users", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[PlanningJobType] = mapped_column(JOB_TYPE_TYPE, nullable=False)
    status: Mapped[PlanningJobStatus] = mapped_column(
        JOB_STATUS_TYPE,
        default=PlanningJobStatus.QUEUED,
        server_default=PlanningJobStatus.QUEUED.value,
        nullable=False,
    )
    stage: Mapped[PlanningJobStage] = mapped_column(
        JOB_STAGE_TYPE,
        default=PlanningJobStage.QUEUED,
        server_default=PlanningJobStage.QUEUED.value,
        nullable=False,
    )
    progress: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation: Mapped[dict[str, str]] = mapped_column(
        "correlation_json",
        JSON,
        nullable=False,
    )
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    next_event_sequence: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default="1",
        nullable=False,
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_id: Mapped[str | None] = mapped_column(String(128))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    plan: Mapped[Plan] = relationship(back_populates="jobs")
    events: Mapped[list[PlanningJobEvent]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="PlanningJobEvent.sequence",
    )
    agent_runs: Mapped[list[AgentRun]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanningJobEvent(UUIDPrimaryKeyMixin, Base):
    """Persisted monotonic event used for resumable SSE delivery."""

    __tablename__ = "planning_job_events"
    __table_args__ = (
        UniqueConstraint("job_id", "sequence", name="uq_planning_job_events_sequence"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(
            "event_type IN ('job.queued', 'job.started', 'job.stage_changed', 'job.progress', "
            "'job.retry_scheduled', 'job.needs_input', 'job.completed', 'job.failed', "
            "'job.cancelled')",
            name="event_type",
        ),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_planning_job_events_job_sequence", "job_id", "sequence"),
    )

    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "planning_jobs.id",
            name="fk_planning_job_events_job_id_planning_jobs",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[PlanningJobEventType] = mapped_column(EVENT_TYPE_TYPE, nullable=False)
    status: Mapped[PlanningJobStatus] = mapped_column(JOB_STATUS_TYPE, nullable=False)
    stage: Mapped[PlanningJobStage] = mapped_column(JOB_STAGE_TYPE, nullable=False)
    progress: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        "payload_json",
        JSON,
        default=dict,
        server_default=text("'{}'"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    job: Mapped[PlanningJob] = relationship(back_populates="events")


class PlanVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable, publication-gated itinerary snapshot."""

    __tablename__ = "plan_versions"
    __table_args__ = (
        UniqueConstraint("plan_id", "version_no", name="uq_plan_versions_number"),
        UniqueConstraint("plan_id", "id", name="uq_plan_versions_plan_id_id"),
        UniqueConstraint("job_id", name="uq_plan_versions_job_id"),
        ForeignKeyConstraint(
            ["job_id", "plan_id"],
            ["planning_jobs.id", "planning_jobs.plan_id"],
            name="fk_plan_versions_job_same_plan",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["plan_id", "based_on_version_id"],
            ["plan_versions.plan_id", "plan_versions.id"],
            name="fk_plan_versions_based_on_same_plan",
        ),
        CheckConstraint("version_no >= 1", name="version_no_positive"),
        CheckConstraint("trigger IN ('initial', 'feedback', 'manual')", name="trigger"),
        CheckConstraint("validation_status IN ('valid', 'degraded')", name="validation_status"),
        CheckConstraint("budget_status IN ('within', 'at_risk', 'over')", name="budget_status"),
        CheckConstraint("total_cost_lower_minor >= 0", name="cost_lower_nonnegative"),
        CheckConstraint(
            "total_cost_upper_minor >= total_cost_lower_minor",
            name="cost_range_order",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_format",
        ),
        CheckConstraint("length(trim(timezone)) BETWEEN 1 AND 64", name="timezone_length"),
        Index("ix_plan_versions_plan_id", "plan_id"),
    )

    plan_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("plans.id", name="fk_plan_versions_plan_id_plans", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    based_on_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    trigger: Mapped[PlanVersionTrigger] = mapped_column(PLAN_TRIGGER_TYPE, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    assumptions: Mapped[list[str]] = mapped_column(
        "assumptions_json",
        JSON,
        default=list,
        server_default=text("'[]'"),
        nullable=False,
    )
    warnings: Mapped[list[str]] = mapped_column(
        "warnings_json",
        JSON,
        default=list,
        server_default=text("'[]'"),
        nullable=False,
    )
    validation_status: Mapped[PlanValidationStatus] = mapped_column(
        PLAN_VALIDATION_TYPE,
        nullable=False,
    )
    budget_status: Mapped[PlanBudgetStatus] = mapped_column(
        PLAN_BUDGET_STATUS_TYPE,
        nullable=False,
    )
    total_cost_lower_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_cost_upper_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    plan: Mapped[Plan] = relationship(back_populates="versions", foreign_keys=[plan_id])
    days: Mapped[list[ItineraryDay]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ItineraryDay.ordinal",
    )
    cost_items: Mapped[list[CostItem]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    citations: Mapped[list[PlanSourceCitation]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sources: Mapped[list[PlanVersionSource]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanVersionSource(UUIDPrimaryKeyMixin, Base):
    """Immutable freshness, attribution, and license metadata for one version."""

    __tablename__ = "plan_version_sources"
    __table_args__ = (
        UniqueConstraint("id", "version_id", name="uq_plan_version_sources_id_version"),
        CheckConstraint(
            "length(trim(provider_id)) BETWEEN 1 AND 64",
            name="provider_id_length",
        ),
        CheckConstraint(
            "storage_policy IN ('application_owned', 'licensed_persistent', 'reference_only')",
            name="storage_policy",
        ),
        CheckConstraint(
            "source_url IS NULL OR length(trim(source_url)) BETWEEN 1 AND 2048",
            name="source_url_length",
        ),
        CheckConstraint("expires_at > retrieved_at", name="freshness_order"),
        CheckConstraint(
            "snapshot_hash IS NULL OR "
            "(length(snapshot_hash) = 64 AND snapshot_hash = lower(snapshot_hash))",
            name="snapshot_hash_format",
        ),
        Index("ix_plan_version_sources_version_id", "version_id"),
    )

    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "plan_versions.id",
            name="fk_plan_version_sources_version_id_plan_versions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attributions: Mapped[list[dict[str, str | None]]] = mapped_column(
        "attributions_json",
        JSON,
        default=list,
        server_default=text("'[]'"),
        nullable=False,
    )
    snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    version: Mapped[PlanVersion] = relationship(back_populates="sources")


class ItineraryDay(UUIDPrimaryKeyMixin, Base):
    """One immutable destination-local day within a version."""

    __tablename__ = "itinerary_days"
    __table_args__ = (
        UniqueConstraint("version_id", "ordinal", name="uq_itinerary_days_ordinal"),
        UniqueConstraint("version_id", "local_date", name="uq_itinerary_days_local_date"),
        UniqueConstraint("id", "version_id", name="uq_itinerary_days_id_version"),
        CheckConstraint("ordinal >= 1", name="ordinal_positive"),
        Index("ix_itinerary_days_version_id", "version_id"),
    )

    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "plan_versions.id",
            name="fk_itinerary_days_version_id_plan_versions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    theme: Mapped[str | None] = mapped_column(String(300))
    start_place_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("places.id", name="fk_itinerary_days_start_place_id_places"),
    )
    notes: Mapped[str | None] = mapped_column(Text)
    weather: Mapped[dict[str, Any] | None] = mapped_column("weather_json", JSON)
    warnings: Mapped[list[str]] = mapped_column(
        "warnings_json",
        JSON,
        default=list,
        server_default=text("'[]'"),
        nullable=False,
    )

    version: Mapped[PlanVersion] = relationship(back_populates="days")
    items: Mapped[list[ItineraryItem]] = relationship(
        back_populates="day",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ItineraryItem.sequence",
    )


class ItineraryItem(UUIDPrimaryKeyMixin, Base):
    """One immutable scheduled activity or transport segment."""

    __tablename__ = "itinerary_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["day_id", "version_id"],
            ["itinerary_days.id", "itinerary_days.version_id"],
            name="fk_itinerary_items_day_same_version",
            ondelete="CASCADE",
        ),
        UniqueConstraint("day_id", "sequence", name="uq_itinerary_items_sequence"),
        UniqueConstraint("id", "version_id", name="uq_itinerary_items_id_version"),
        UniqueConstraint(
            "id",
            "day_id",
            "version_id",
            name="uq_itinerary_items_id_day_version",
        ),
        CheckConstraint(
            "kind IN ('activity', 'meal', 'transport', 'rest', 'lodging')", name="kind"
        ),
        CheckConstraint("status IN ('planned', 'degraded')", name="status"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint("end_at > start_at", name="time_order"),
        CheckConstraint("duration_minutes >= 1", name="duration_positive"),
        CheckConstraint(
            "travel_minutes IS NULL OR travel_minutes >= 0",
            name="travel_minutes_nonnegative",
        ),
        CheckConstraint(
            "distance_meters IS NULL OR distance_meters >= 0",
            name="distance_nonnegative",
        ),
        CheckConstraint(
            "provider_place_id IS NULL OR length(trim(provider_place_id)) BETWEEN 1 AND 600",
            name="provider_place_id_length",
        ),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL)",
            name="coordinates_pair",
        ),
        CheckConstraint(
            "latitude IS NULL OR latitude BETWEEN -90 AND 90",
            name="latitude_range",
        ),
        CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180",
            name="longitude_range",
        ),
        Index("ix_itinerary_items_day_id", "day_id"),
        Index("ix_itinerary_items_version_id", "version_id"),
    )

    day_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    place_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("places.id", name="fk_itinerary_items_place_id_places"),
    )
    provider_reference_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "place_provider_references.id",
            name="fk_itinerary_items_provider_reference_id_place_provider_references",
        ),
    )
    provider_place_id: Mapped[str | None] = mapped_column(String(600))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    kind: Mapped[ItineraryItemKind] = mapped_column(ITEM_KIND_TYPE, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    transport_mode: Mapped[str | None] = mapped_column(String(32))
    travel_minutes: Mapped[int | None] = mapped_column(Integer)
    distance_meters: Mapped[int | None] = mapped_column(Integer)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    locked: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )
    status: Mapped[ItineraryItemStatus] = mapped_column(
        ITEM_STATUS_TYPE,
        default=ItineraryItemStatus.PLANNED,
        server_default=ItineraryItemStatus.PLANNED.value,
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    day: Mapped[ItineraryDay] = relationship(back_populates="items")
    place: Mapped[Any | None] = relationship("Place", foreign_keys=[place_id])
    provider_reference: Mapped[Any | None] = relationship(
        "PlaceProviderReference",
        foreign_keys=[provider_reference_id],
    )


class CostItem(UUIDPrimaryKeyMixin, Base):
    """One recomputable cost line and its source/assumption boundary."""

    __tablename__ = "cost_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["day_id", "version_id"],
            ["itinerary_days.id", "itinerary_days.version_id"],
            name="fk_cost_items_day_same_version",
        ),
        ForeignKeyConstraint(
            ["itinerary_item_id", "version_id"],
            ["itinerary_items.id", "itinerary_items.version_id"],
            name="fk_cost_items_item_same_version",
        ),
        ForeignKeyConstraint(
            ["itinerary_item_id", "day_id", "version_id"],
            ["itinerary_items.id", "itinerary_items.day_id", "itinerary_items.version_id"],
            name="fk_cost_items_item_same_day",
        ),
        ForeignKeyConstraint(
            ["source_id", "version_id"],
            ["plan_version_sources.id", "plan_version_sources.version_id"],
            name="fk_cost_items_source_same_version",
        ),
        CheckConstraint("lower_minor >= 0", name="lower_nonnegative"),
        CheckConstraint("upper_minor >= lower_minor", name="range_order"),
        CheckConstraint("quantity >= 1", name="quantity_positive"),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="currency_format",
        ),
        Index("ix_cost_items_version_id", "version_id"),
    )

    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "plan_versions.id",
            name="fk_cost_items_version_id_plan_versions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    day_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    itinerary_item_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    lower_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    upper_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), nullable=False)
    pricing_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    source_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))

    version: Mapped[PlanVersion] = relationship(back_populates="cost_items")
    source: Mapped[PlanVersionSource | None] = relationship(viewonly=True)


class PlanSourceCitation(UUIDPrimaryKeyMixin, Base):
    """Bind a version fact to reusable freshness and attribution metadata."""

    __tablename__ = "plan_source_citations"
    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "entity_type",
            "entity_id",
            "source_id",
            "fact_kind",
            name="uq_plan_source_citations_fact",
        ),
        CheckConstraint(
            "entity_type IN ('version', 'day', 'item', 'cost', 'weather')",
            name="entity_type",
        ),
        CheckConstraint("length(fact_kind) BETWEEN 1 AND 64", name="fact_kind_length"),
        ForeignKeyConstraint(
            ["source_id", "version_id"],
            ["plan_version_sources.id", "plan_version_sources.version_id"],
            name="fk_plan_source_citations_source_same_version",
        ),
        Index("ix_plan_source_citations_version_id", "version_id"),
    )

    version_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "plan_versions.id",
            name="fk_plan_source_citations_version_id_plan_versions",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fact_kind: Mapped[str] = mapped_column(String(64), nullable=False)

    version: Mapped[PlanVersion] = relationship(back_populates="citations")
    source: Mapped[PlanVersionSource] = relationship(viewonly=True)


class AgentRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Privacy-minimized model execution audit without full prompts."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status"),
        CheckConstraint(
            "length(input_hash) = 64 AND input_hash = lower(input_hash)",
            name="input_hash_format",
        ),
        CheckConstraint("cost_microusd >= 0", name="cost_microusd_nonnegative"),
        CheckConstraint(
            "length(trace_id) = 32 AND trace_id = lower(trace_id)",
            name="trace_id_format",
        ),
        Index("ix_agent_runs_job_id", "job_id"),
    )

    job_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "planning_jobs.id",
            name="fk_agent_runs_job_id_planning_jobs",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    agent_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    audit: Mapped[dict[str, Any]] = mapped_column(
        "audit_json",
        JSON,
        default=dict,
        server_default=text("'{}'"),
        nullable=False,
    )
    token_usage: Mapped[dict[str, int]] = mapped_column(
        "token_usage_json",
        JSON,
        default=dict,
        server_default=text("'{}'"),
        nullable=False,
    )
    cost_microusd: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        server_default="0",
        nullable=False,
    )
    status: Mapped[AgentRunStatus] = mapped_column(
        AGENT_RUN_STATUS_TYPE,
        default=AgentRunStatus.RUNNING,
        server_default=AgentRunStatus.RUNNING.value,
        nullable=False,
    )
    trace_id: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[PlanningJob] = relationship(back_populates="agent_runs")


_IMMUTABLE_SNAPSHOT_TYPES = (
    PlanVersion,
    PlanVersionSource,
    ItineraryDay,
    ItineraryItem,
    CostItem,
    PlanSourceCitation,
    AgentRun,
)


def _reject_snapshot_mutation(_: object, __: object, ___: object) -> None:
    """Make snapshot mutation fail before SQL reaches the database."""
    raise ValueError("published plan snapshots are immutable")


for _snapshot_type in _IMMUTABLE_SNAPSHOT_TYPES:
    event.listen(_snapshot_type, "before_update", _reject_snapshot_mutation)
    event.listen(_snapshot_type, "before_delete", _reject_snapshot_mutation)


__all__ = [
    "AgentRun",
    "AgentRunStatus",
    "CostItem",
    "ItineraryDay",
    "ItineraryItem",
    "ItineraryItemKind",
    "ItineraryItemStatus",
    "Plan",
    "PlanBudgetStatus",
    "PlanSourceCitation",
    "PlanStatus",
    "PlanValidationStatus",
    "PlanVersion",
    "PlanVersionSource",
    "PlanVersionTrigger",
    "PlanningJob",
    "PlanningJobEvent",
    "PlanningJobEventType",
    "PlanningJobStage",
    "PlanningJobStatus",
    "PlanningJobType",
]
