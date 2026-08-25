"""Negative database tests for immutable plan and same-aggregate constraints."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from helpers import empty_postgresql_database
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

API_ROOT = Path(__file__).resolve().parents[3]

_SNAPSHOT_IDS = {
    name: f"00000000-0000-0000-0000-{position:012x}"
    for position, name in enumerate(
        (
            "user",
            "trip_a",
            "trip_b",
            "plan_a",
            "plan_b",
            "job_a",
            "job_b",
            "version_a",
            "version_b",
            "source_a",
            "source_b",
            "day_one",
            "day_two",
            "item_two",
            "agent_run",
            "canonical_source",
            "terminal_job",
        ),
        start=1,
    )
}


def test_plan_version_is_immutable_and_job_must_share_its_plan(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path / 'planning-constraints.sqlite3'}"
    config = Config(str(API_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    engine = create_engine(database_url)
    ids = {
        name: (character * 32)
        for name, character in {
            "user": "1",
            "trip_a": "2",
            "trip_b": "3",
            "plan_a": "4",
            "plan_b": "5",
            "job_a": "6",
            "job_b": "7",
            "version": "8",
        }.items()
    }
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.execute(
            text("INSERT INTO users (id, identity_subject) VALUES (:id, 'subject')"),
            {"id": ids["user"]},
        )
        for suffix in ("a", "b"):
            connection.execute(
                text(
                    "INSERT INTO trips "
                    "(id, owner_id, title, destination_text, start_date, end_date, "
                    "budget_minor, currency, party_size, pace, timezone, status, revision) "
                    "VALUES (:id, :owner, 'Trip', 'Kyoto', '2026-10-10', '2026-10-10', "
                    "1000, 'JPY', 1, 'moderate', 'Asia/Tokyo', 'ready', 1)"
                ),
                {"id": ids[f"trip_{suffix}"], "owner": ids["user"]},
            )
            connection.execute(
                text(
                    "INSERT INTO plans (id, trip_id, trip_revision, status) "
                    "VALUES (:id, :trip, 1, 'generating')"
                ),
                {"id": ids[f"plan_{suffix}"], "trip": ids[f"trip_{suffix}"]},
            )
            connection.execute(
                text(
                    "INSERT INTO planning_jobs "
                    "(id, plan_id, requested_by, type, status, stage, progress, "
                    "idempotency_key, request_hash, correlation_json, trace_id) "
                    "VALUES (:id, :plan, :owner, 'initial_plan', 'running', 'queued', 0, "
                    ":key, :hash, '{}', :trace)"
                ),
                {
                    "id": ids[f"job_{suffix}"],
                    "plan": ids[f"plan_{suffix}"],
                    "owner": ids["user"],
                    "key": f"key-{suffix}",
                    "hash": suffix * 64,
                    "trace": suffix * 32,
                },
            )
        connection.execute(
            text(
                "INSERT INTO plan_versions "
                "(id, plan_id, job_id, version_no, trigger, summary, validation_status, "
                "budget_status, total_cost_lower_minor, total_cost_upper_minor, "
                "currency, timezone) "
                "VALUES (:id, :plan, :job, 1, 'initial', 'valid', 'valid', 'within', "
                "0, 0, 'JPY', 'Asia/Tokyo')"
            ),
            {"id": ids["version"], "plan": ids["plan_a"], "job": ids["job_a"]},
        )

    with engine.begin() as connection, pytest.raises(IntegrityError):
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.execute(
            text(
                "INSERT INTO plan_versions "
                "(id, plan_id, job_id, version_no, trigger, summary, validation_status, "
                "budget_status, total_cost_lower_minor, total_cost_upper_minor, "
                "currency, timezone) "
                "VALUES (:id, :plan, :job, 2, 'initial', 'invalid relation', 'valid', "
                "'within', 0, 0, 'JPY', 'Asia/Tokyo')"
            ),
            {"id": "9" * 32, "plan": ids["plan_a"], "job": ids["job_b"]},
        )

    for statement in (
        "UPDATE plan_versions SET summary = 'mutated' WHERE id = :id",
        "DELETE FROM plan_versions WHERE id = :id",
    ):
        with engine.begin() as connection, pytest.raises(IntegrityError):
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.execute(text(statement), {"id": ids["version"]})
    engine.dispose()


def test_version_sources_and_agent_runs_are_append_only_on_sqlite(tmp_path: Path) -> None:
    """SQLite enforces snapshot immutability and same-version/day relationships."""
    _assert_version_source_guards(f"sqlite:///{tmp_path / 'planning-source-constraints.sqlite3'}")


def test_version_sources_and_agent_runs_are_append_only_on_postgresql() -> None:
    """The production dialect installs the same immutable snapshot boundary."""
    with empty_postgresql_database() as database_url:
        _assert_version_source_guards(database_url)


def _assert_version_source_guards(database_url: str) -> None:
    config = Config(str(API_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            if connection.dialect.name == "sqlite":
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            _seed_snapshot_graph(connection)

        for statement, row_id in (
            (
                "UPDATE plan_version_sources SET provider_id = 'changed' WHERE id = :id",
                _SNAPSHOT_IDS["source_a"],
            ),
            (
                "DELETE FROM plan_version_sources WHERE id = :id",
                _SNAPSHOT_IDS["source_a"],
            ),
            (
                "UPDATE agent_runs SET model = 'changed' WHERE id = :id",
                _SNAPSHOT_IDS["agent_run"],
            ),
            (
                "DELETE FROM agent_runs WHERE id = :id",
                _SNAPSHOT_IDS["agent_run"],
            ),
        ):
            with engine.begin() as connection, pytest.raises(IntegrityError):
                if connection.dialect.name == "sqlite":
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                connection.execute(text(statement), {"id": row_id})

        _assert_cross_version_source_is_rejected(engine)
        _assert_cross_day_cost_is_rejected(engine)
        _assert_nullable_cost_relationships_are_preserved(engine)

        # T206 canonical sources remain mutable; only version-owned snapshots
        # are append-only.
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE sources SET provider_id = 'updated' WHERE id = :id"),
                {"id": _SNAPSHOT_IDS["canonical_source"]},
            )
            assert (
                connection.scalar(
                    text("SELECT provider_id FROM sources WHERE id = :id"),
                    {"id": _SNAPSHOT_IDS["canonical_source"]},
                )
                == "updated"
            )
            connection.execute(
                text("DELETE FROM sources WHERE id = :id"),
                {"id": _SNAPSHOT_IDS["canonical_source"]},
            )

        _assert_terminal_jobs_cannot_append_snapshot_rows(engine)
    finally:
        engine.dispose()


def _seed_snapshot_graph(connection: Connection) -> None:
    ids = _SNAPSHOT_IDS
    connection.execute(
        text("INSERT INTO users (id, identity_subject) VALUES (:id, 'snapshot-subject')"),
        {"id": ids["user"]},
    )
    for suffix in ("a", "b"):
        connection.execute(
            text(
                "INSERT INTO trips "
                "(id, owner_id, title, destination_text, start_date, end_date, budget_minor, "
                "currency, party_size, pace, timezone, status, revision) "
                "VALUES (:id, :owner, 'Trip', 'Kyoto', '2026-10-10', '2026-10-11', "
                "1000, 'JPY', 1, 'moderate', 'Asia/Tokyo', 'ready', 1)"
            ),
            {"id": ids[f"trip_{suffix}"], "owner": ids["user"]},
        )
        connection.execute(
            text(
                "INSERT INTO plans (id, trip_id, trip_revision, status) "
                "VALUES (:id, :trip, 1, 'generating')"
            ),
            {"id": ids[f"plan_{suffix}"], "trip": ids[f"trip_{suffix}"]},
        )
        connection.execute(
            text(
                "INSERT INTO planning_jobs "
                "(id, plan_id, requested_by, type, status, stage, progress, idempotency_key, "
                "request_hash, correlation_json, trace_id) "
                "VALUES (:id, :plan, :owner, 'initial_plan', 'running', 'queued', 0, "
                ":key, :hash, '{}', :trace)"
            ),
            {
                "id": ids[f"job_{suffix}"],
                "plan": ids[f"plan_{suffix}"],
                "owner": ids["user"],
                "key": f"snapshot-{suffix}",
                "hash": suffix * 64,
                "trace": suffix * 32,
            },
        )
        connection.execute(
            text(
                "INSERT INTO plan_versions "
                "(id, plan_id, job_id, version_no, trigger, summary, validation_status, "
                "budget_status, total_cost_lower_minor, total_cost_upper_minor, currency, "
                "timezone) "
                "VALUES (:id, :plan, :job, 1, 'initial', 'snapshot', 'valid', 'within', "
                "0, 0, 'JPY', 'Asia/Tokyo')"
            ),
            {
                "id": ids[f"version_{suffix}"],
                "plan": ids[f"plan_{suffix}"],
                "job": ids[f"job_{suffix}"],
            },
        )
        connection.execute(
            text(
                "INSERT INTO plan_version_sources "
                "(id, version_id, provider_id, storage_policy, retrieved_at, expires_at) "
                "VALUES (:id, :version, 'test_provider', 'reference_only', "
                "'2026-10-01 00:00:00+00:00', '2026-10-02 00:00:00+00:00')"
            ),
            {"id": ids[f"source_{suffix}"], "version": ids[f"version_{suffix}"]},
        )

    for ordinal, key in enumerate(("day_one", "day_two"), start=1):
        connection.execute(
            text(
                "INSERT INTO itinerary_days (id, version_id, local_date, ordinal) "
                "VALUES (:id, :version, :local_date, :ordinal)"
            ),
            {
                "id": ids[key],
                "version": ids["version_a"],
                "local_date": f"2026-10-{9 + ordinal:02d}",
                "ordinal": ordinal,
            },
        )
    connection.execute(
        text(
            "INSERT INTO itinerary_items "
            "(id, day_id, version_id, kind, title, start_at, end_at, duration_minutes, sequence) "
            "VALUES (:id, :day, :version, 'activity', 'Second day', "
            "'2026-10-11 01:00:00+00:00', '2026-10-11 02:00:00+00:00', 60, 1)"
        ),
        {
            "id": ids["item_two"],
            "day": ids["day_two"],
            "version": ids["version_a"],
        },
    )
    connection.execute(
        text(
            "INSERT INTO agent_runs "
            "(id, job_id, agent_name, model, prompt_version, input_hash, status, trace_id) "
            "VALUES (:id, :job, 'planning_orchestrator', 'test-model', 'm3', :hash, "
            "'succeeded', :trace)"
        ),
        {
            "id": ids["agent_run"],
            "job": ids["job_a"],
            "hash": "c" * 64,
            "trace": "c" * 32,
        },
    )
    connection.execute(
        text(
            "INSERT INTO sources "
            "(id, provider_id, storage_policy, retrieved_at, expires_at) "
            "VALUES (:id, 'canonical', 'licensed_persistent', "
            "'2026-10-01 00:00:00+00:00', '2026-10-02 00:00:00+00:00')"
        ),
        {"id": ids["canonical_source"]},
    )


def _assert_cross_version_source_is_rejected(engine: Engine) -> None:
    for statement in (
        "INSERT INTO plan_source_citations "
        "(id, version_id, source_id, entity_type, entity_id, fact_kind) "
        "VALUES ('00000000-0000-0000-0000-000000000101', :version, :source, "
        "'version', :version, 'weather')",
        "INSERT INTO cost_items "
        "(id, version_id, category, description, lower_minor, upper_minor, currency, "
        "confidence, pricing_basis, source_id) "
        "VALUES ('00000000-0000-0000-0000-000000000102', :version, 'food', "
        "'cross-version', 1, 1, 'JPY', 'assumption', 'fixed', :source)",
    ):
        with engine.begin() as connection, pytest.raises(IntegrityError):
            if connection.dialect.name == "sqlite":
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.execute(
                text(statement),
                {
                    "version": _SNAPSHOT_IDS["version_a"],
                    "source": _SNAPSHOT_IDS["source_b"],
                },
            )


def _assert_cross_day_cost_is_rejected(engine: Engine) -> None:
    with engine.begin() as connection, pytest.raises(IntegrityError):
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.execute(
            text(
                "INSERT INTO cost_items "
                "(id, version_id, day_id, itinerary_item_id, category, description, "
                "lower_minor, upper_minor, currency, confidence, pricing_basis) "
                "VALUES ('00000000-0000-0000-0000-000000000103', :version, :day, :item, "
                "'food', 'cross-day', 1, 1, 'JPY', 'assumption', 'fixed')"
            ),
            {
                "version": _SNAPSHOT_IDS["version_a"],
                "day": _SNAPSHOT_IDS["day_one"],
                "item": _SNAPSHOT_IDS["item_two"],
            },
        )


def _assert_nullable_cost_relationships_are_preserved(engine: Engine) -> None:
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        for row_id, day_id, item_id in (
            ("00000000-0000-0000-0000-000000000104", None, _SNAPSHOT_IDS["item_two"]),
            ("00000000-0000-0000-0000-000000000105", _SNAPSHOT_IDS["day_one"], None),
            ("00000000-0000-0000-0000-000000000106", None, None),
        ):
            connection.execute(
                text(
                    "INSERT INTO cost_items "
                    "(id, version_id, day_id, itinerary_item_id, category, description, "
                    "lower_minor, upper_minor, currency, confidence, pricing_basis) "
                    "VALUES (:id, :version, :day, :item, 'food', 'valid nullable link', "
                    "1, 1, 'JPY', 'assumption', 'fixed')"
                ),
                {
                    "id": row_id,
                    "version": _SNAPSHOT_IDS["version_a"],
                    "day": day_id,
                    "item": item_id,
                },
            )


def _assert_terminal_jobs_cannot_append_snapshot_rows(engine: Engine) -> None:
    ids = _SNAPSHOT_IDS
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.execute(
            text(
                "INSERT INTO planning_jobs "
                "(id, plan_id, requested_by, type, status, stage, progress, idempotency_key, "
                "request_hash, correlation_json, trace_id) "
                "VALUES (:id, :plan, :owner, 'replan', 'succeeded', 'complete', 100, "
                "'terminal-job', :hash, '{}', :trace)"
            ),
            {
                "id": ids["terminal_job"],
                "plan": ids["plan_a"],
                "owner": ids["user"],
                "hash": "d" * 64,
                "trace": "d" * 32,
            },
        )
        connection.execute(
            text("UPDATE planning_jobs SET status = 'succeeded' WHERE id = :id"),
            {"id": ids["job_a"]},
        )

    statements = (
        (
            "INSERT INTO plan_versions "
            "(id, plan_id, job_id, version_no, trigger, summary, validation_status, "
            "budget_status, total_cost_lower_minor, total_cost_upper_minor, currency, timezone) "
            "VALUES ('00000000-0000-0000-0000-000000000201', :plan, :terminal_job, 2, "
            "'replan', 'late version', 'valid', 'within', 0, 0, 'JPY', 'Asia/Tokyo')",
            {"plan": ids["plan_a"], "terminal_job": ids["terminal_job"]},
        ),
        (
            "INSERT INTO plan_version_sources "
            "(id, version_id, provider_id, storage_policy, retrieved_at, expires_at) "
            "VALUES ('00000000-0000-0000-0000-000000000202', :version, 'late', "
            "'reference_only', '2026-10-01 00:00:00+00:00', "
            "'2026-10-02 00:00:00+00:00')",
            {"version": ids["version_a"]},
        ),
        (
            "INSERT INTO itinerary_days (id, version_id, local_date, ordinal) "
            "VALUES ('00000000-0000-0000-0000-000000000203', :version, "
            "'2026-10-12', 3)",
            {"version": ids["version_a"]},
        ),
        (
            "INSERT INTO itinerary_items "
            "(id, day_id, version_id, kind, title, start_at, end_at, duration_minutes, sequence) "
            "VALUES ('00000000-0000-0000-0000-000000000204', :day, :version, "
            "'activity', 'Late item', '2026-10-10 03:00:00+00:00', "
            "'2026-10-10 04:00:00+00:00', 60, 2)",
            {"day": ids["day_one"], "version": ids["version_a"]},
        ),
        (
            "INSERT INTO cost_items "
            "(id, version_id, category, description, lower_minor, upper_minor, currency, "
            "confidence, pricing_basis) VALUES "
            "('00000000-0000-0000-0000-000000000205', :version, 'food', "
            "'late cost', 1, 1, 'JPY', 'assumption', 'fixed')",
            {"version": ids["version_a"]},
        ),
        (
            "INSERT INTO plan_source_citations "
            "(id, version_id, source_id, entity_type, entity_id, fact_kind) VALUES "
            "('00000000-0000-0000-0000-000000000206', :version, :source, "
            "'version', :version, 'weather')",
            {"version": ids["version_a"], "source": ids["source_a"]},
        ),
        (
            "INSERT INTO agent_runs "
            "(id, job_id, agent_name, model, prompt_version, input_hash, status, trace_id) "
            "VALUES ('00000000-0000-0000-0000-000000000207', :job, "
            "'planning_orchestrator', 'test-model', 'm3', :hash, 'succeeded', :trace)",
            {"job": ids["job_a"], "hash": "e" * 64, "trace": "e" * 32},
        ),
    )
    for statement, parameters in statements:
        with engine.begin() as connection, pytest.raises(IntegrityError):
            if connection.dialect.name == "sqlite":
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.execute(text(statement), parameters)
