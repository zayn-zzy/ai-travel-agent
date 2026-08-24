"""HTTP integration tests for the transaction-scoped session dependency."""

from typing import cast
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from travel_planner.api.dependencies.database import DatabaseSession
from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.persistence.database import Database


class TrackingSession:
    """Session double that records the HTTP dependency's transaction outcome."""

    def __init__(self, *, commit_error: BaseException | None = None) -> None:
        self.commit_error = commit_error
        self.commit_calls = 0
        self.rollback_calls = 0
        self.close_calls = 0

    async def commit(self) -> None:
        self.commit_calls += 1
        if self.commit_error is not None:
            raise self.commit_error

    async def rollback(self) -> None:
        self.rollback_calls += 1

    async def close(self) -> None:
        self.close_calls += 1


def transaction_app(
    session: TrackingSession,
    *,
    endpoint_error: BaseException | None = None,
) -> FastAPI:
    """Create an application whose database runtime yields one tracking session."""
    app = create_app(Settings(environment="test"))
    engine = cast("AsyncEngine", MagicMock(spec=AsyncEngine))
    database = Database(engine)

    def make_session() -> AsyncSession:
        return cast("AsyncSession", session)

    database.session_factory = cast("async_sessionmaker[AsyncSession]", make_session)
    app.state.database = database

    @app.get("/_test/transaction")
    async def transaction_probe(database_session: DatabaseSession) -> dict[str, str]:
        assert database_session is cast("AsyncSession", session)
        if endpoint_error is not None:
            raise endpoint_error
        return {"status": "committed"}

    return app


def test_successful_endpoint_commits_before_returning_success() -> None:
    """A 200 response is not sent until its use-case transaction commits."""
    session = TrackingSession()
    app = transaction_app(session)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/transaction")

    assert response.status_code == 200
    assert response.json() == {"status": "committed"}
    assert session.commit_calls == 1
    assert session.rollback_calls == 0
    assert session.close_calls == 1


def test_endpoint_exception_rolls_back_before_error_response() -> None:
    """An endpoint failure rolls back and remains inside the HTTP error boundary."""
    session = TrackingSession()
    app = transaction_app(session, endpoint_error=RuntimeError("endpoint failed"))

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/transaction")

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert session.commit_calls == 0
    assert session.rollback_calls == 1
    assert session.close_calls == 1


def test_commit_failure_becomes_error_instead_of_sending_stale_success() -> None:
    """Function scope lets a failed commit replace the pending 200 response."""
    session = TrackingSession(commit_error=RuntimeError("commit failed"))
    app = transaction_app(session)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_test/transaction")

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert session.commit_calls == 1
    assert session.rollback_calls == 1
    assert session.close_calls == 1
