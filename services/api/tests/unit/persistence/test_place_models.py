"""Portable model tests for canonical places and fact citations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from travel_planner.persistence import (
    Base,
    Place,
    PlaceFactKind,
    PlaceProviderReference,
    PlaceSourceCitation,
    Source,
    SourceStoragePolicy,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Engine

NOW = datetime(2026, 8, 25, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def sqlite_engine() -> Iterator[Engine]:
    """Use SQLite only for portable columns, constraints, and cascades."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def _place(*, name: str = "Canonical Kyoto", latitude: float = 35.0116) -> Place:
    return Place(
        canonical_name=name,
        address="Kyoto, Japan",
        latitude=latitude,
        longitude=135.7681,
        timezone="Asia/Tokyo",
        categories=["culture", "attraction"],
        last_verified_at=NOW,
    )


def _source(*, expires_at: datetime | None = None) -> Source:
    return Source(
        provider_id="licensed_catalog",
        storage_policy=SourceStoragePolicy.LICENSED_PERSISTENT,
        source_url="https://example.test/places/kyoto",
        retrieved_at=NOW,
        expires_at=expires_at or NOW + timedelta(days=1),
        attributions=[{"text": "Licensed catalog", "url": "https://example.test"}],
        snapshot_hash="a" * 64,
    )


def test_place_graph_persists_neutral_fields_and_derived_location(sqlite_engine: Engine) -> None:
    """Provider references and citations remain separate from canonical facts."""
    place = _place()
    source = _source()
    place.provider_references.append(
        PlaceProviderReference(
            provider_id="licensed_catalog",
            external_id="opaque-kyoto",
            first_seen_at=NOW,
            last_verified_at=NOW,
        )
    )
    place.citations.append(
        PlaceSourceCitation(
            source=source,
            fact_kind=PlaceFactKind.LOCATION,
        )
    )

    with Session(sqlite_engine, expire_on_commit=False) as session:
        session.add(place)
        session.commit()

        assert place.location == "SRID=4326;POINT(135.7681 35.0116)"
        assert place.categories == ["culture", "attraction"]
        assert place.provider_references[0].external_id == "opaque-kyoto"
        assert place.citations[0].source.attributions[0]["text"] == "Licensed catalog"


@pytest.mark.parametrize(
    "entity",
    [
        _place(name=" "),
        _place(latitude=91),
        _source(expires_at=NOW),
        Source(
            provider_id="licensed_catalog",
            storage_policy=SourceStoragePolicy.LICENSED_PERSISTENT,
            retrieved_at=NOW,
            expires_at=NOW + timedelta(days=1),
            snapshot_hash="ABC",
        ),
        Source(
            provider_id="licensed_catalog",
            storage_policy="unlicensed",
            retrieved_at=NOW,
            expires_at=NOW + timedelta(days=1),
        ),
    ],
)
def test_place_and_source_database_constraints_reject_invalid_facts(
    sqlite_engine: Engine,
    entity: Place | Source,
) -> None:
    """Direct persistence cannot bypass coordinate, freshness, or text checks."""
    with Session(sqlite_engine) as session:
        session.add(entity)
        with pytest.raises(IntegrityError, match="CHECK constraint failed"):
            session.commit()


def test_provider_reference_and_fact_citation_keys_are_unique(sqlite_engine: Engine) -> None:
    """One external identity and one fact/source edge cannot be duplicated."""
    first = _place(name="First")
    second = _place(name="Second", latitude=35.02)
    first.provider_references.append(
        PlaceProviderReference(
            provider_id="licensed_catalog",
            external_id="same-external-id",
            first_seen_at=NOW,
            last_verified_at=NOW,
        )
    )
    second.provider_references.append(
        PlaceProviderReference(
            provider_id="licensed_catalog",
            external_id="same-external-id",
            first_seen_at=NOW,
            last_verified_at=NOW,
        )
    )
    with Session(sqlite_engine) as session:
        session.add_all([first, second])
        with pytest.raises(IntegrityError):
            session.commit()

    place = _place()
    source = _source()
    place.citations = [
        PlaceSourceCitation(source=source, fact_kind=PlaceFactKind.NAME),
        PlaceSourceCitation(source=source, fact_kind=PlaceFactKind.NAME),
    ]
    with Session(sqlite_engine) as session:
        session.add(place)
        with pytest.raises(IntegrityError):
            session.commit()


def test_place_and_source_deletion_cascades_join_rows(sqlite_engine: Engine) -> None:
    """Physical catalog cleanup cannot leave provider or citation orphans."""
    place = _place()
    source = _source()
    place.provider_references = [
        PlaceProviderReference(
            provider_id="licensed_catalog",
            external_id="kyoto",
            first_seen_at=NOW,
            last_verified_at=NOW,
        )
    ]
    place.citations = [PlaceSourceCitation(source=source, fact_kind=PlaceFactKind.LOCATION)]
    with Session(sqlite_engine) as session:
        session.add(place)
        session.commit()
        session.delete(place)
        session.commit()

        assert session.scalar(select(func.count()).select_from(PlaceProviderReference)) == 0
        assert session.scalar(select(func.count()).select_from(PlaceSourceCitation)) == 0
        assert session.scalar(select(func.count()).select_from(Source)) == 1
