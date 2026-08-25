"""PostGIS-backed nearby queries for fresh canonical place locations."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast

from geoalchemy2 import Geography
from sqlalchemy import exists, func, select

from travel_planner.domains.places.models import GeoCoordinate, NearbyPlace
from travel_planner.persistence.place_models import (
    Place,
    PlaceFactKind,
    PlaceSourceCitation,
    Source,
    SourceStoragePolicy,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.sql.selectable import Exists


async def find_nearby_places(
    session: AsyncSession,
    *,
    center: GeoCoordinate,
    radius_meters: int,
    limit: int,
    as_of: datetime,
) -> tuple[NearbyPlace, ...]:
    """Use indexed ST_DWithin, then order by exact distance and stable UUID."""
    if isinstance(radius_meters, bool) or not 1 <= radius_meters <= 50_000:
        raise ValueError("nearby radius must be between 1 and 50000 meters")
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("nearby result limit must be between 1 and 100")
    if as_of.utcoffset() != timedelta(0):
        raise ValueError("nearby freshness time must use UTC")
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        raise RuntimeError("nearby place queries require PostgreSQL with PostGIS")

    center_geography = func.ST_SetSRID(
        func.ST_MakePoint(center.longitude, center.latitude),
        4326,
    ).cast(Geography(geometry_type="POINT", srid=4326, spatial_index=False))
    distance = func.ST_Distance(Place.location, center_geography).label("distance_meters")
    allowed_storage_policies = (
        SourceStoragePolicy.APPLICATION_OWNED.value,
        SourceStoragePolicy.LICENSED_PERSISTENT.value,
    )

    def has_fresh_source(fact_kind: PlaceFactKind) -> Exists:
        return exists(
            select(PlaceSourceCitation.id)
            .join(Source, Source.id == PlaceSourceCitation.source_id)
            .where(
                PlaceSourceCitation.place_id == Place.id,
                PlaceSourceCitation.fact_kind == fact_kind.value,
                Source.storage_policy.in_(allowed_storage_policies),
                Source.retrieved_at <= as_of,
                Source.expires_at > as_of,
            )
        )

    statement = (
        select(
            Place.id,
            Place.canonical_name,
            Place.latitude,
            Place.longitude,
            distance,
        )
        .where(
            func.ST_DWithin(Place.location, center_geography, radius_meters),
            has_fresh_source(PlaceFactKind.LOCATION),
            has_fresh_source(PlaceFactKind.NAME),
        )
        .order_by(distance.asc(), Place.id.asc())
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()
    return tuple(
        NearbyPlace(
            place_id=row.id,
            canonical_name=row.canonical_name,
            coordinate=GeoCoordinate(
                latitude=float(row.latitude),
                longitude=float(row.longitude),
            ),
            distance_meters=cast("float", row.distance_meters),
        )
        for row in rows
    )


__all__ = ["find_nearby_places"]
