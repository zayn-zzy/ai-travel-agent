"""Add asynchronous planning jobs and immutable plan snapshots.

Revision ID: 0004_async_planning
Revises: 0003_place_source_models
Create Date: 2026-08-25
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

revision: str = "0004_async_planning"
down_revision: str | None = "0003_place_source_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_IMMUTABLE_TABLES = (
    "plan_versions",
    "plan_version_sources",
    "itinerary_days",
    "itinerary_items",
    "cost_items",
    "plan_source_citations",
    "agent_runs",
)

_VERSION_CHILD_TABLES = (
    "plan_version_sources",
    "itinerary_days",
    "itinerary_items",
    "cost_items",
    "plan_source_citations",
)


def _id_timestamps() -> tuple[sa.Column[Any], sa.Column[Any], sa.Column[Any]]:
    return (
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), nullable=False)


def _enum(*values: str, name: str) -> sa.Enum:
    return sa.Enum(
        *values,
        name=name,
        native_enum=False,
        create_constraint=False,
    )


def upgrade() -> None:
    """Create the plan, durable queue, event, snapshot, and Agent audit graph."""
    plan_constraints: list[sa.SchemaItem] = [
        sa.CheckConstraint(
            "status IN ('queued', 'generating', 'needs_input', 'ready', 'failed', 'archived')",
            name=op.f("ck_plans_status"),
        ),
        sa.CheckConstraint(
            "trip_revision >= 1",
            name=op.f("ck_plans_trip_revision_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
            name=op.f("fk_plans_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plans")),
        sa.UniqueConstraint("trip_id", name=op.f("uq_plans_trip_id")),
        sa.UniqueConstraint("id", "trip_id", name=op.f("uq_plans_id_trip_id")),
    ]
    if op.get_bind().dialect.name == "sqlite":
        plan_constraints.append(
            sa.ForeignKeyConstraint(
                ["id", "current_version_id"],
                ["plan_versions.plan_id", "plan_versions.id"],
                name=op.f("fk_plans_current_version_same_plan"),
            )
        )
    op.create_table(
        "plans",
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("trip_revision", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            _enum(
                "queued",
                "generating",
                "needs_input",
                "ready",
                "failed",
                "archived",
                name="plan_status",
            ),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("current_version_id", sa.Uuid(), nullable=True),
        *_id_timestamps(),
        *plan_constraints,
    )
    op.create_index(op.f("ix_plans_trip_id"), "plans", ["trip_id"], unique=False)

    op.create_table(
        "planning_jobs",
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column(
            "type",
            _enum("initial_plan", "replan", name="planning_job_type"),
            nullable=False,
        ),
        sa.Column(
            "status",
            _enum(
                "queued",
                "running",
                "needs_input",
                "succeeded",
                "failed",
                "cancelled",
                name="planning_job_status",
            ),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "stage",
            _enum(
                "queued",
                "requirements",
                "research",
                "compose",
                "optimize",
                "budget",
                "critique",
                "publish",
                "complete",
                name="planning_job_stage",
            ),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("progress", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("correlation_json", sa.JSON(), nullable=False),
        sa.Column("trace_id", sa.String(length=32), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column(
            "next_event_sequence",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_id_timestamps(),
        sa.CheckConstraint(
            "type IN ('initial_plan', 'replan')",
            name=op.f("ck_planning_jobs_type"),
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'needs_input', 'succeeded', 'failed', 'cancelled')",
            name=op.f("ck_planning_jobs_status"),
        ),
        sa.CheckConstraint(
            "stage IN ('queued', 'requirements', 'research', 'compose', 'optimize', "
            "'budget', 'critique', 'publish', 'complete')",
            name=op.f("ck_planning_jobs_stage"),
        ),
        sa.CheckConstraint(
            "progress BETWEEN 0 AND 100",
            name=op.f("ck_planning_jobs_progress_range"),
        ),
        sa.CheckConstraint(
            "attempt_count BETWEEN 0 AND max_attempts",
            name=op.f("ck_planning_jobs_attempt_range"),
        ),
        sa.CheckConstraint(
            "max_attempts BETWEEN 1 AND 10",
            name=op.f("ck_planning_jobs_max_attempts_range"),
        ),
        sa.CheckConstraint(
            "next_event_sequence >= 1",
            name=op.f("ck_planning_jobs_event_sequence_positive"),
        ),
        sa.CheckConstraint(
            "length(request_hash) = 64 AND request_hash = lower(request_hash)",
            name=op.f("ck_planning_jobs_request_hash_format"),
        ),
        sa.CheckConstraint(
            "length(trace_id) = 32 AND trace_id = lower(trace_id)",
            name=op.f("ck_planning_jobs_trace_id_format"),
        ),
        sa.CheckConstraint(
            "error_code IS NULL OR length(error_code) BETWEEN 2 AND 64",
            name=op.f("ck_planning_jobs_error_code_length"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["plans.id"],
            name=op.f("fk_planning_jobs_plan_id_plans"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_planning_jobs_requested_by_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planning_jobs")),
        sa.UniqueConstraint(
            "requested_by",
            "type",
            "idempotency_key",
            name=op.f("uq_planning_jobs_request_idempotency"),
        ),
        sa.UniqueConstraint(
            "id",
            "plan_id",
            name=op.f("uq_planning_jobs_id_plan_id"),
        ),
    )
    op.create_index(
        op.f("ix_planning_jobs_plan_id"),
        "planning_jobs",
        ["plan_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_planning_jobs_queue"),
        "planning_jobs",
        ["status", "available_at", "created_at"],
        unique=False,
    )

    op.create_table(
        "planning_job_events",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column(
            "event_type",
            _enum(
                "job.queued",
                "job.started",
                "job.stage_changed",
                "job.progress",
                "job.retry_scheduled",
                "job.needs_input",
                "job.completed",
                "job.failed",
                "job.cancelled",
                name="planning_job_event_type",
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            _enum(
                "queued",
                "running",
                "needs_input",
                "succeeded",
                "failed",
                "cancelled",
                name="planning_job_status",
            ),
            nullable=False,
        ),
        sa.Column(
            "stage",
            _enum(
                "queued",
                "requirements",
                "research",
                "compose",
                "optimize",
                "budget",
                "critique",
                "publish",
                "complete",
                name="planning_job_stage",
            ),
            nullable=False,
        ),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("payload_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        _id(),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sequence >= 1",
            name=op.f("ck_planning_job_events_sequence_positive"),
        ),
        sa.CheckConstraint(
            "event_type IN ('job.queued', 'job.started', 'job.stage_changed', 'job.progress', "
            "'job.retry_scheduled', 'job.needs_input', 'job.completed', 'job.failed', "
            "'job.cancelled')",
            name=op.f("ck_planning_job_events_event_type"),
        ),
        sa.CheckConstraint(
            "progress BETWEEN 0 AND 100",
            name=op.f("ck_planning_job_events_progress_range"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["planning_jobs.id"],
            name=op.f("fk_planning_job_events_job_id_planning_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planning_job_events")),
        sa.UniqueConstraint(
            "job_id",
            "sequence",
            name=op.f("uq_planning_job_events_sequence"),
        ),
    )
    op.create_index(
        op.f("ix_planning_job_events_job_sequence"),
        "planning_job_events",
        ["job_id", "sequence"],
        unique=False,
    )

    op.create_table(
        "plan_versions",
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("based_on_version_id", sa.Uuid(), nullable=True),
        sa.Column(
            "trigger",
            _enum("initial", "feedback", "manual", name="plan_version_trigger"),
            nullable=False,
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("assumptions_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("warnings_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column(
            "validation_status",
            _enum("valid", "degraded", name="plan_validation_status"),
            nullable=False,
        ),
        sa.Column(
            "budget_status",
            _enum("within", "at_risk", "over", name="plan_budget_status"),
            nullable=False,
        ),
        sa.Column("total_cost_lower_minor", sa.BigInteger(), nullable=False),
        sa.Column("total_cost_upper_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        _id(),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "version_no >= 1",
            name=op.f("ck_plan_versions_version_no_positive"),
        ),
        sa.CheckConstraint(
            "trigger IN ('initial', 'feedback', 'manual')",
            name=op.f("ck_plan_versions_trigger"),
        ),
        sa.CheckConstraint(
            "validation_status IN ('valid', 'degraded')",
            name=op.f("ck_plan_versions_validation_status"),
        ),
        sa.CheckConstraint(
            "budget_status IN ('within', 'at_risk', 'over')",
            name=op.f("ck_plan_versions_budget_status"),
        ),
        sa.CheckConstraint(
            "total_cost_lower_minor >= 0",
            name=op.f("ck_plan_versions_cost_lower_nonnegative"),
        ),
        sa.CheckConstraint(
            "total_cost_upper_minor >= total_cost_lower_minor",
            name=op.f("ck_plan_versions_cost_range_order"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name=op.f("ck_plan_versions_currency_format"),
        ),
        sa.CheckConstraint(
            "length(trim(timezone)) BETWEEN 1 AND 64",
            name=op.f("ck_plan_versions_timezone_length"),
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["plans.id"],
            name=op.f("fk_plan_versions_plan_id_plans"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id", "plan_id"],
            ["planning_jobs.id", "planning_jobs.plan_id"],
            name=op.f("fk_plan_versions_job_same_plan"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id", "based_on_version_id"],
            ["plan_versions.plan_id", "plan_versions.id"],
            name=op.f("fk_plan_versions_based_on_same_plan"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_versions")),
        sa.UniqueConstraint("plan_id", "version_no", name=op.f("uq_plan_versions_number")),
        sa.UniqueConstraint("plan_id", "id", name=op.f("uq_plan_versions_plan_id_id")),
        sa.UniqueConstraint("job_id", name=op.f("uq_plan_versions_job_id")),
    )
    op.create_index(
        op.f("ix_plan_versions_plan_id"),
        "plan_versions",
        ["plan_id"],
        unique=False,
    )

    if op.get_bind().dialect.name == "postgresql":
        op.create_foreign_key(
            op.f("fk_plans_current_version_same_plan"),
            "plans",
            "plan_versions",
            ["id", "current_version_id"],
            ["plan_id", "id"],
        )

    op.create_table(
        "plan_version_sources",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("storage_policy", sa.String(length=32), nullable=False),
        sa.Column("source_url", sa.String(length=2048), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "attributions_json",
            sa.JSON(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column("snapshot_hash", sa.String(length=64), nullable=True),
        _id(),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(provider_id)) BETWEEN 1 AND 64",
            name=op.f("ck_plan_version_sources_provider_id_length"),
        ),
        sa.CheckConstraint(
            "storage_policy IN ('application_owned', 'licensed_persistent', 'reference_only')",
            name=op.f("ck_plan_version_sources_storage_policy"),
        ),
        sa.CheckConstraint(
            "source_url IS NULL OR length(trim(source_url)) BETWEEN 1 AND 2048",
            name=op.f("ck_plan_version_sources_source_url_length"),
        ),
        sa.CheckConstraint(
            "expires_at > retrieved_at",
            name=op.f("ck_plan_version_sources_freshness_order"),
        ),
        sa.CheckConstraint(
            "snapshot_hash IS NULL OR "
            "(length(snapshot_hash) = 64 AND snapshot_hash = lower(snapshot_hash))",
            name=op.f("ck_plan_version_sources_snapshot_hash_format"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["plan_versions.id"],
            name=op.f("fk_plan_version_sources_version_id_plan_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_version_sources")),
        sa.UniqueConstraint(
            "id",
            "version_id",
            name=op.f("uq_plan_version_sources_id_version"),
        ),
    )
    op.create_index(
        op.f("ix_plan_version_sources_version_id"),
        "plan_version_sources",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "itinerary_days",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("theme", sa.String(length=300), nullable=True),
        sa.Column("start_place_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("weather_json", sa.JSON(), nullable=True),
        sa.Column("warnings_json", sa.JSON(), server_default=sa.text("'[]'"), nullable=False),
        _id(),
        sa.CheckConstraint("ordinal >= 1", name=op.f("ck_itinerary_days_ordinal_positive")),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["plan_versions.id"],
            name=op.f("fk_itinerary_days_version_id_plan_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["start_place_id"],
            ["places.id"],
            name=op.f("fk_itinerary_days_start_place_id_places"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_itinerary_days")),
        sa.UniqueConstraint("version_id", "ordinal", name=op.f("uq_itinerary_days_ordinal")),
        sa.UniqueConstraint(
            "version_id",
            "local_date",
            name=op.f("uq_itinerary_days_local_date"),
        ),
        sa.UniqueConstraint("id", "version_id", name=op.f("uq_itinerary_days_id_version")),
    )
    op.create_index(
        op.f("ix_itinerary_days_version_id"),
        "itinerary_days",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "itinerary_items",
        sa.Column("day_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("place_id", sa.Uuid(), nullable=True),
        sa.Column("provider_reference_id", sa.Uuid(), nullable=True),
        sa.Column("provider_place_id", sa.String(length=600), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column(
            "kind",
            _enum("activity", "meal", "transport", "rest", "lodging", name="itinerary_item_kind"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("transport_mode", sa.String(length=32), nullable=True),
        sa.Column("travel_minutes", sa.Integer(), nullable=True),
        sa.Column("distance_meters", sa.Integer(), nullable=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("locked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "status",
            _enum("planned", "degraded", name="itinerary_item_status"),
            server_default=sa.text("'planned'"),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        _id(),
        sa.CheckConstraint(
            "kind IN ('activity', 'meal', 'transport', 'rest', 'lodging')",
            name=op.f("ck_itinerary_items_kind"),
        ),
        sa.CheckConstraint(
            "status IN ('planned', 'degraded')",
            name=op.f("ck_itinerary_items_status"),
        ),
        sa.CheckConstraint("sequence >= 1", name=op.f("ck_itinerary_items_sequence_positive")),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_itinerary_items_time_order")),
        sa.CheckConstraint(
            "duration_minutes >= 1",
            name=op.f("ck_itinerary_items_duration_positive"),
        ),
        sa.CheckConstraint(
            "travel_minutes IS NULL OR travel_minutes >= 0",
            name=op.f("ck_itinerary_items_travel_minutes_nonnegative"),
        ),
        sa.CheckConstraint(
            "distance_meters IS NULL OR distance_meters >= 0",
            name=op.f("ck_itinerary_items_distance_nonnegative"),
        ),
        sa.CheckConstraint(
            "provider_place_id IS NULL OR length(trim(provider_place_id)) BETWEEN 1 AND 600",
            name=op.f("ck_itinerary_items_provider_place_id_length"),
        ),
        sa.CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL)",
            name=op.f("ck_itinerary_items_coordinates_pair"),
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR latitude BETWEEN -90 AND 90",
            name=op.f("ck_itinerary_items_latitude_range"),
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180",
            name=op.f("ck_itinerary_items_longitude_range"),
        ),
        sa.ForeignKeyConstraint(
            ["day_id", "version_id"],
            ["itinerary_days.id", "itinerary_days.version_id"],
            name=op.f("fk_itinerary_items_day_same_version"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_itinerary_items_place_id_places"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_reference_id"],
            ["place_provider_references.id"],
            name=op.f("fk_itinerary_items_provider_reference_id_place_provider_references"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_itinerary_items")),
        sa.UniqueConstraint("day_id", "sequence", name=op.f("uq_itinerary_items_sequence")),
        sa.UniqueConstraint("id", "version_id", name=op.f("uq_itinerary_items_id_version")),
        sa.UniqueConstraint(
            "id",
            "day_id",
            "version_id",
            name=op.f("uq_itinerary_items_id_day_version"),
        ),
    )
    op.create_index(
        op.f("ix_itinerary_items_day_id"),
        "itinerary_items",
        ["day_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_itinerary_items_version_id"),
        "itinerary_items",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "cost_items",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("day_id", sa.Uuid(), nullable=True),
        sa.Column("itinerary_item_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("lower_minor", sa.BigInteger(), nullable=False),
        sa.Column("upper_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("confidence", sa.String(length=32), nullable=False),
        sa.Column("pricing_basis", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        _id(),
        sa.CheckConstraint("lower_minor >= 0", name=op.f("ck_cost_items_lower_nonnegative")),
        sa.CheckConstraint("upper_minor >= lower_minor", name=op.f("ck_cost_items_range_order")),
        sa.CheckConstraint("quantity >= 1", name=op.f("ck_cost_items_quantity_positive")),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name=op.f("ck_cost_items_currency_format"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["plan_versions.id"],
            name=op.f("fk_cost_items_version_id_plan_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["day_id", "version_id"],
            ["itinerary_days.id", "itinerary_days.version_id"],
            name=op.f("fk_cost_items_day_same_version"),
        ),
        sa.ForeignKeyConstraint(
            ["itinerary_item_id", "version_id"],
            ["itinerary_items.id", "itinerary_items.version_id"],
            name=op.f("fk_cost_items_item_same_version"),
        ),
        sa.ForeignKeyConstraint(
            ["itinerary_item_id", "day_id", "version_id"],
            ["itinerary_items.id", "itinerary_items.day_id", "itinerary_items.version_id"],
            name=op.f("fk_cost_items_item_same_day"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id", "version_id"],
            ["plan_version_sources.id", "plan_version_sources.version_id"],
            name=op.f("fk_cost_items_source_same_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cost_items")),
    )
    op.create_index(
        op.f("ix_cost_items_version_id"),
        "cost_items",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "plan_source_citations",
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("fact_kind", sa.String(length=64), nullable=False),
        _id(),
        sa.CheckConstraint(
            "entity_type IN ('version', 'day', 'item', 'cost', 'weather')",
            name=op.f("ck_plan_source_citations_entity_type"),
        ),
        sa.CheckConstraint(
            "length(fact_kind) BETWEEN 1 AND 64",
            name=op.f("ck_plan_source_citations_fact_kind_length"),
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["plan_versions.id"],
            name=op.f("fk_plan_source_citations_version_id_plan_versions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id", "version_id"],
            ["plan_version_sources.id", "plan_version_sources.version_id"],
            name=op.f("fk_plan_source_citations_source_same_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_source_citations")),
        sa.UniqueConstraint(
            "version_id",
            "entity_type",
            "entity_id",
            "source_id",
            "fact_kind",
            name=op.f("uq_plan_source_citations_fact"),
        ),
    )
    op.create_index(
        op.f("ix_plan_source_citations_version_id"),
        "plan_source_citations",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "agent_runs",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("agent_name", sa.String(length=128), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("audit_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("token_usage_json", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("cost_microusd", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "status",
            _enum("running", "succeeded", "failed", name="agent_run_status"),
            server_default=sa.text("'running'"),
            nullable=False,
        ),
        sa.Column("trace_id", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_id_timestamps(),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name=op.f("ck_agent_runs_status"),
        ),
        sa.CheckConstraint(
            "length(input_hash) = 64 AND input_hash = lower(input_hash)",
            name=op.f("ck_agent_runs_input_hash_format"),
        ),
        sa.CheckConstraint(
            "cost_microusd >= 0",
            name=op.f("ck_agent_runs_cost_microusd_nonnegative"),
        ),
        sa.CheckConstraint(
            "length(trace_id) = 32 AND trace_id = lower(trace_id)",
            name=op.f("ck_agent_runs_trace_id_format"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["planning_jobs.id"],
            name=op.f("fk_agent_runs_job_id_planning_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
    )
    op.create_index(
        op.f("ix_agent_runs_job_id"),
        "agent_runs",
        ["job_id"],
        unique=False,
    )

    _create_immutability_triggers()


def _create_immutability_triggers() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        op.execute(
            """
            CREATE FUNCTION reject_plan_snapshot_mutation() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'published plan snapshots are immutable'
                    USING ERRCODE = '23514';
            END;
            $$ LANGUAGE plpgsql
            """
        )
        op.execute(
            """
            CREATE FUNCTION require_running_planning_job() RETURNS trigger AS $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM planning_jobs
                    WHERE id = NEW.job_id AND status = 'running'
                ) THEN
                    RAISE EXCEPTION 'immutable plan records require a running job'
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        op.execute(
            """
            CREATE FUNCTION require_running_version_job() RETURNS trigger AS $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM plan_versions AS version
                    JOIN planning_jobs AS job ON job.id = version.job_id
                    WHERE version.id = NEW.version_id AND job.status = 'running'
                ) THEN
                    RAISE EXCEPTION 'immutable plan records require a running job'
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
            """
        )
        for table_name in _IMMUTABLE_TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_immutable BEFORE UPDATE OR DELETE "
                f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION "
                "reject_plan_snapshot_mutation()"
            )
        for table_name in ("plan_versions", "agent_runs"):
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_require_running_job BEFORE INSERT "
                f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION "
                "require_running_planning_job()"
            )
        for table_name in _VERSION_CHILD_TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_require_running_job BEFORE INSERT "
                f"ON {table_name} FOR EACH ROW EXECUTE FUNCTION "
                "require_running_version_job()"
            )
    elif dialect == "sqlite":
        for table_name in _IMMUTABLE_TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_immutable_update BEFORE UPDATE ON {table_name} "
                "BEGIN SELECT RAISE(ABORT, 'published plan snapshots are immutable'); END"
            )
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_immutable_delete BEFORE DELETE ON {table_name} "
                "BEGIN SELECT RAISE(ABORT, 'published plan snapshots are immutable'); END"
            )
        for table_name in ("plan_versions", "agent_runs"):
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_require_running_job BEFORE INSERT "
                f"ON {table_name} WHEN NOT EXISTS ("
                "SELECT 1 FROM planning_jobs "
                "WHERE id = NEW.job_id AND status = 'running'"
                ") BEGIN SELECT RAISE(ABORT, "
                "'immutable plan records require a running job'); END"
            )
        for table_name in _VERSION_CHILD_TABLES:
            op.execute(
                f"CREATE TRIGGER trg_{table_name}_require_running_job BEFORE INSERT "
                f"ON {table_name} WHEN NOT EXISTS ("
                "SELECT 1 FROM plan_versions AS version "
                "JOIN planning_jobs AS job ON job.id = version.job_id "
                "WHERE version.id = NEW.version_id AND job.status = 'running'"
                ") BEGIN SELECT RAISE(ABORT, "
                "'immutable plan records require a running job'); END"
            )


def downgrade() -> None:
    """Remove all asynchronous planning data and queue infrastructure."""
    _drop_immutability_triggers()
    op.drop_index(op.f("ix_agent_runs_job_id"), table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index(
        op.f("ix_plan_source_citations_version_id"),
        table_name="plan_source_citations",
    )
    op.drop_table("plan_source_citations")
    op.drop_index(op.f("ix_cost_items_version_id"), table_name="cost_items")
    op.drop_table("cost_items")
    op.drop_index(op.f("ix_itinerary_items_version_id"), table_name="itinerary_items")
    op.drop_index(op.f("ix_itinerary_items_day_id"), table_name="itinerary_items")
    op.drop_table("itinerary_items")
    op.drop_index(op.f("ix_itinerary_days_version_id"), table_name="itinerary_days")
    op.drop_table("itinerary_days")
    op.drop_index(
        op.f("ix_plan_version_sources_version_id"),
        table_name="plan_version_sources",
    )
    op.drop_table("plan_version_sources")
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint(
            op.f("fk_plans_current_version_same_plan"),
            "plans",
            type_="foreignkey",
        )
    op.drop_index(op.f("ix_plan_versions_plan_id"), table_name="plan_versions")
    op.drop_table("plan_versions")
    op.drop_index(
        op.f("ix_planning_job_events_job_sequence"),
        table_name="planning_job_events",
    )
    op.drop_table("planning_job_events")
    op.drop_index(op.f("ix_planning_jobs_queue"), table_name="planning_jobs")
    op.drop_index(op.f("ix_planning_jobs_plan_id"), table_name="planning_jobs")
    op.drop_table("planning_jobs")
    op.drop_index(op.f("ix_plans_trip_id"), table_name="plans")
    op.drop_table("plans")


def _drop_immutability_triggers() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        for table_name in _IMMUTABLE_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_immutable ON {table_name}")
        for table_name in ("plan_versions", "agent_runs", *_VERSION_CHILD_TABLES):
            op.execute(
                f"DROP TRIGGER IF EXISTS trg_{table_name}_require_running_job ON {table_name}"
            )
        op.execute("DROP FUNCTION IF EXISTS require_running_version_job()")
        op.execute("DROP FUNCTION IF EXISTS require_running_planning_job()")
        op.execute("DROP FUNCTION IF EXISTS reject_plan_snapshot_mutation()")
    elif dialect == "sqlite":
        for table_name in _IMMUTABLE_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_immutable_update")
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_immutable_delete")
        for table_name in ("plan_versions", "agent_runs", *_VERSION_CHILD_TABLES):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_require_running_job")
