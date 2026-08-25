"""PostGIS acceptance for indexed, freshness-aware nearby place lookup."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from helpers import empty_postgresql_database
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from travel_planner.domains.places import GeoCoordinate, find_nearby_places
from travel_planner.persistence import (
    Place,
    PlaceFactKind,
    PlaceSourceCitation,
    Source,
    SourceStoragePolicy,
)

API_ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_CONFIG = API_ROOT / "alembic.ini"
NOW = datetime(2026, 8, 25, 8, 0, tzinfo=timezone.utc)


def _place(
    name: str,
    latitude: float,
    *,
    fresh: bool,
    retrieved_at: datetime | None = None,
    storage_policy: SourceStoragePolicy = SourceStoragePolicy.LICENSED_PERSISTENT,
    cite_name: bool = True,
) -> Place:
    place = Place(
        canonical_name=name,
        latitude=latitude,
        longitude=135.0,
        categories=[],
        last_verified_at=NOW,
    )
    source = Source(
        provider_id="licensed_catalog",
        storage_policy=storage_policy,
        retrieved_at=retrieved_at or NOW - timedelta(hours=1),
        expires_at=(retrieved_at + timedelta(hours=1))
        if retrieved_at is not None
        else (NOW + timedelta(hours=1) if fresh else NOW),
        attributions=[],
    )
    place.citations.append(PlaceSourceCitation(source=source, fact_kind=PlaceFactKind.LOCATION))
    if cite_name:
        place.citations.append(PlaceSourceCitation(source=source, fact_kind=PlaceFactKind.NAME))
    return place


def test_postgis_geography_gist_and_nearby_query() -> None:
    """Meters, GiST filtering, freshness, radius, and stable ordering work together."""
    with empty_postgresql_database() as database_url:
        config = Config(str(ALEMBIC_CONFIG))
        config.attributes["database_url"] = database_url
        command.upgrade(config, "head")

        async def exercise() -> None:
            engine = create_async_engine(database_url)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            try:
                async with sessions.begin() as session:
                    session.add_all(
                        [
                            _place("center", 35.0, fresh=True),
                            _place("near", 35.005, fresh=True),
                            _place("stale", 35.002, fresh=False),
                            _place(
                                "future",
                                35.003,
                                fresh=True,
                                retrieved_at=NOW + timedelta(minutes=1),
                            ),
                            _place(
                                "reference-only",
                                35.004,
                                fresh=True,
                                storage_policy=SourceStoragePolicy.REFERENCE_ONLY,
                            ),
                            _place("uncited-name", 35.006, fresh=True, cite_name=False),
                            _place("far", 36.0, fresh=True),
                        ]
                    )
                async with sessions() as session:
                    result = await find_nearby_places(
                        session,
                        center=GeoCoordinate(latitude=35.0, longitude=135.0),
                        radius_meters=1_000,
                        limit=10,
                        as_of=NOW,
                    )
                    assert [item.canonical_name for item in result] == ["center", "near"]
                    assert result[0].distance_meters == pytest.approx(0, abs=0.01)
                    assert 500 < result[1].distance_meters < 600

                async with engine.connect() as connection:
                    location_type = await connection.scalar(
                        text(
                            "SELECT format_type(a.atttypid, a.atttypmod) "
                            "FROM pg_attribute a "
                            "JOIN pg_class c ON c.oid = a.attrelid "
                            "WHERE c.relname = 'places' AND a.attname = 'location'"
                        )
                    )
                    index_method = await connection.scalar(
                        text(
                            "SELECT am.amname FROM pg_class i "
                            "JOIN pg_am am ON am.oid = i.relam "
                            "WHERE i.relname = 'ix_places_location_gist'"
                        )
                    )
                    assert str(location_type).casefold() == "geography(point,4326)"
                    assert index_method == "gist"

                async with engine.connect() as connection:
                    transaction = await connection.begin()
                    with pytest.raises(IntegrityError):
                        await connection.execute(
                            text("UPDATE places SET latitude = 36 WHERE canonical_name = 'center'")
                        )
                    await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(exercise())
