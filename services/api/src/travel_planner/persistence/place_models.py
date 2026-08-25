"""Canonical place, external reference, and fact-source mappings."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - SQLAlchemy resolves mapped annotations
from enum import Enum as PythonEnum
from uuid import UUID  # noqa: TC003 - SQLAlchemy resolves mapped annotations

from geoalchemy2 import Geography
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from travel_planner.persistence.base import Base
from travel_planner.persistence.models import TimestampMixin, UUIDPrimaryKeyMixin

PLACE_LOCATION_TYPE = Geography(
    geometry_type="POINT",
    srid=4326,
    spatial_index=False,
).with_variant(Text(), "sqlite")


class PlaceFactKind(str, PythonEnum):
    """Stable fact groups that can cite one bounded provider retrieval."""

    IDENTITY = "identity"
    NAME = "name"
    ADDRESS = "address"
    LOCATION = "location"
    TIMEZONE = "timezone"
    CATEGORIES = "categories"
    OPENING_HOURS = "opening_hours"
    PRICE = "price"


class SourceStoragePolicy(str, PythonEnum):
    """The asserted right under which a source may back persisted facts."""

    APPLICATION_OWNED = "application_owned"
    LICENSED_PERSISTENT = "licensed_persistent"
    REFERENCE_ONLY = "reference_only"


_LOCATION_COORDINATE_CONSISTENCY = CheckConstraint(
    "ST_X(CAST(location AS geometry)) = longitude AND ST_Y(CAST(location AS geometry)) = latitude",
    name="location_coordinates_match",
).ddl_if(dialect="postgresql")


class Place(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A canonical application-owned place, independent of provider IDs."""

    __tablename__ = "places"
    __table_args__ = (
        CheckConstraint(
            "length(trim(canonical_name)) BETWEEN 1 AND 300",
            name="canonical_name_length",
        ),
        CheckConstraint(
            "address IS NULL OR length(trim(address)) BETWEEN 1 AND 1000",
            name="address_length",
        ),
        CheckConstraint(
            "timezone IS NULL OR length(trim(timezone)) BETWEEN 1 AND 64",
            name="timezone_length",
        ),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        _LOCATION_COORDINATE_CONSISTENCY,
        Index("ix_places_location_gist", "location", postgresql_using="gist"),
    )

    canonical_name: Mapped[str] = mapped_column(String(300), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[str] = mapped_column(PLACE_LOCATION_TYPE, nullable=False)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    categories: Mapped[list[str]] = mapped_column(
        "categories_json",
        JSON,
        default=list,
        server_default="[]",
        nullable=False,
    )
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    provider_references: Mapped[list[PlaceProviderReference]] = relationship(
        back_populates="place",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    citations: Mapped[list[PlaceSourceCitation]] = relationship(
        back_populates="place",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlaceProviderReference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An opaque external identifier linked to one canonical place."""

    __tablename__ = "place_provider_references"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "external_id",
            name="uq_place_provider_references_provider_external",
        ),
        CheckConstraint(
            "length(trim(provider_id)) BETWEEN 1 AND 64",
            name="provider_id_length",
        ),
        CheckConstraint(
            "length(trim(external_id)) BETWEEN 1 AND 512",
            name="external_id_length",
        ),
        CheckConstraint(
            "first_seen_at <= last_verified_at",
            name="verification_order",
        ),
        Index("ix_place_provider_references_place_id", "place_id"),
    )

    place_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "places.id", name="fk_place_provider_references_place_id_places", ondelete="CASCADE"
        ),
        nullable=False,
    )
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    place: Mapped[Place] = relationship(back_populates="provider_references")


class Source(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Freshness, attribution, and integrity metadata for external facts."""

    __tablename__ = "sources"
    __table_args__ = (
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
        Index("ix_sources_provider_id", "provider_id"),
        Index("ix_sources_expires_at", "expires_at"),
    )

    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attributions: Mapped[list[dict[str, str | None]]] = mapped_column(
        "attributions_json",
        JSON,
        default=list,
        server_default="[]",
        nullable=False,
    )
    snapshot_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    place_citations: Mapped[list[PlaceSourceCitation]] = relationship(
        back_populates="source",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlaceSourceCitation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Bind one canonical fact group to its retrieval metadata."""

    __tablename__ = "place_source_citations"
    __table_args__ = (
        UniqueConstraint(
            "place_id",
            "source_id",
            "fact_kind",
            name="uq_place_source_citations_fact",
        ),
        CheckConstraint(
            "fact_kind IN ('identity', 'name', 'address', 'location', 'timezone', "
            "'categories', 'opening_hours', 'price')",
            name="fact_kind",
        ),
        Index(
            "ix_place_source_citations_place_fact",
            "place_id",
            "fact_kind",
        ),
        Index("ix_place_source_citations_source_id", "source_id"),
    )

    place_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "places.id", name="fk_place_source_citations_place_id_places", ondelete="CASCADE"
        ),
        nullable=False,
    )
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "sources.id", name="fk_place_source_citations_source_id_sources", ondelete="CASCADE"
        ),
        nullable=False,
    )
    # Keep the persisted value as a provider-neutral string. ``PlaceFactKind`` is
    # a ``str`` enum used by callers and query construction, while a plain String
    # column deliberately avoids a database enum that would make future fact-kind
    # migrations harder to roll back.
    fact_kind: Mapped[str] = mapped_column(String(64), nullable=False)

    place: Mapped[Place] = relationship(back_populates="citations")
    source: Mapped[Source] = relationship(back_populates="place_citations")


@event.listens_for(Place, "before_insert")
@event.listens_for(Place, "before_update")
def _synchronize_place_location(_: object, __: object, target: Place) -> None:
    """Keep the indexed geography value derived from reviewed coordinates."""
    longitude = float(target.longitude)
    latitude = float(target.latitude)
    target.location = f"SRID=4326;POINT({longitude!r} {latitude!r})"


__all__ = [
    "PLACE_LOCATION_TYPE",
    "Place",
    "PlaceFactKind",
    "PlaceProviderReference",
    "PlaceSourceCitation",
    "Source",
    "SourceStoragePolicy",
]
