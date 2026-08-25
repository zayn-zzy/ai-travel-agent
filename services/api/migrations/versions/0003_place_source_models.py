"""Add canonical places, provider references, and fact citations.

Revision ID: 0003_place_source_models
Revises: 0002_core_travel_models
Create Date: 2026-08-25
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

revision: str = "0003_place_source_models"
down_revision: str | None = "0002_core_travel_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> tuple[sa.Column[Any], sa.Column[Any], sa.Column[Any]]:
    """Return the historical UUID/timestamp mixin columns."""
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


def upgrade() -> None:
    """Create canonical place facts and their freshness/attribution graph."""
    location_type = Geography(
        geometry_type="POINT",
        srid=4326,
        spatial_index=False,
    ).with_variant(sa.Text(), "sqlite")
    op.create_table(
        "places",
        sa.Column("canonical_name", sa.String(length=300), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("location", location_type, nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=True),
        sa.Column(
            "categories_json",
            sa.JSON(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column(
            "last_verified_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "length(trim(canonical_name)) BETWEEN 1 AND 300",
            name=op.f("ck_places_canonical_name_length"),
        ),
        sa.CheckConstraint(
            "address IS NULL OR length(trim(address)) BETWEEN 1 AND 1000",
            name=op.f("ck_places_address_length"),
        ),
        sa.CheckConstraint(
            "timezone IS NULL OR length(trim(timezone)) BETWEEN 1 AND 64",
            name=op.f("ck_places_timezone_length"),
        ),
        sa.CheckConstraint(
            "latitude BETWEEN -90 AND 90",
            name=op.f("ck_places_latitude_range"),
        ),
        sa.CheckConstraint(
            "longitude BETWEEN -180 AND 180",
            name=op.f("ck_places_longitude_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_places")),
    )
    op.create_index(
        "ix_places_location_gist",
        "places",
        ["location"],
        unique=False,
        postgresql_using="gist",
    )
    if op.get_bind().dialect.name == "postgresql":
        op.create_check_constraint(
            op.f("ck_places_location_coordinates_match"),
            "places",
            "ST_X(CAST(location AS geometry)) = longitude AND "
            "ST_Y(CAST(location AS geometry)) = latitude",
        )

    op.create_table(
        "place_provider_references",
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=512), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "length(trim(provider_id)) BETWEEN 1 AND 64",
            name=op.f("ck_place_provider_references_provider_id_length"),
        ),
        sa.CheckConstraint(
            "length(trim(external_id)) BETWEEN 1 AND 512",
            name=op.f("ck_place_provider_references_external_id_length"),
        ),
        sa.CheckConstraint(
            "first_seen_at <= last_verified_at",
            name=op.f("ck_place_provider_references_verification_order"),
        ),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_place_provider_references_place_id_places"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_place_provider_references")),
        sa.UniqueConstraint(
            "provider_id",
            "external_id",
            name=op.f("uq_place_provider_references_provider_external"),
        ),
    )
    op.create_index(
        "ix_place_provider_references_place_id",
        "place_provider_references",
        ["place_id"],
        unique=False,
    )

    op.create_table(
        "sources",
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
        *_timestamps(),
        sa.CheckConstraint(
            "length(trim(provider_id)) BETWEEN 1 AND 64",
            name=op.f("ck_sources_provider_id_length"),
        ),
        sa.CheckConstraint(
            "storage_policy IN ('application_owned', 'licensed_persistent', 'reference_only')",
            name=op.f("ck_sources_storage_policy"),
        ),
        sa.CheckConstraint(
            "source_url IS NULL OR length(trim(source_url)) BETWEEN 1 AND 2048",
            name=op.f("ck_sources_source_url_length"),
        ),
        sa.CheckConstraint(
            "expires_at > retrieved_at",
            name=op.f("ck_sources_freshness_order"),
        ),
        sa.CheckConstraint(
            "snapshot_hash IS NULL OR "
            "(length(snapshot_hash) = 64 AND snapshot_hash = lower(snapshot_hash))",
            name=op.f("ck_sources_snapshot_hash_format"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
    )
    op.create_index(
        "ix_sources_provider_id",
        "sources",
        ["provider_id"],
        unique=False,
    )
    op.create_index(
        "ix_sources_expires_at",
        "sources",
        ["expires_at"],
        unique=False,
    )

    op.create_table(
        "place_source_citations",
        sa.Column("place_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("fact_kind", sa.String(length=64), nullable=False),
        *_timestamps(),
        sa.CheckConstraint(
            "fact_kind IN ('identity', 'name', 'address', 'location', 'timezone', "
            "'categories', 'opening_hours', 'price')",
            name=op.f("ck_place_source_citations_fact_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["place_id"],
            ["places.id"],
            name=op.f("fk_place_source_citations_place_id_places"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_place_source_citations_source_id_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_place_source_citations")),
        sa.UniqueConstraint(
            "place_id",
            "source_id",
            "fact_kind",
            name=op.f("uq_place_source_citations_fact"),
        ),
    )
    op.create_index(
        "ix_place_source_citations_place_fact",
        "place_source_citations",
        ["place_id", "fact_kind"],
        unique=False,
    )
    op.create_index(
        "ix_place_source_citations_source_id",
        "place_source_citations",
        ["source_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the place catalog while preserving earlier travel tables."""
    op.drop_index(
        "ix_place_source_citations_source_id",
        table_name="place_source_citations",
    )
    op.drop_index(
        "ix_place_source_citations_place_fact",
        table_name="place_source_citations",
    )
    op.drop_table("place_source_citations")
    op.drop_index("ix_sources_expires_at", table_name="sources")
    op.drop_index("ix_sources_provider_id", table_name="sources")
    op.drop_table("sources")
    op.drop_index(
        "ix_place_provider_references_place_id",
        table_name="place_provider_references",
    )
    op.drop_table("place_provider_references")
    op.drop_index(
        "ix_places_location_gist",
        table_name="places",
        postgresql_using="gist",
    )
    op.drop_table("places")
