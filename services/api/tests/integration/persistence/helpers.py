"""Disposable PostgreSQL helpers for persistence integration tests."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import TYPE_CHECKING
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import make_url

if TYPE_CHECKING:
    from collections.abc import Iterator

MIGRATION_DATABASE_ENV = "TRAVEL_PLANNER_MIGRATION_TEST_DATABASE_URL"


@contextmanager
def empty_postgresql_database() -> Iterator[str]:
    """Yield a uniquely named empty database and remove it afterward."""
    admin_url = os.environ.get(MIGRATION_DATABASE_ENV)
    if admin_url is None:
        pytest.skip(f"{MIGRATION_DATABASE_ENV} is not configured")

    database_name = f"travel_planner_persistence_{uuid4().hex}"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))

    parsed_admin_url = make_url(admin_url)
    psycopg_database_url = parsed_admin_url.set(database=database_name).render_as_string(
        hide_password=False
    )
    database_url = parsed_admin_url.set(
        drivername="postgresql+psycopg", database=database_name
    ).render_as_string(hide_password=False)
    try:
        with psycopg.connect(psycopg_database_url, autocommit=True) as connection:
            connection.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        yield database_url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (database_name,),
            )
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database_name)))
