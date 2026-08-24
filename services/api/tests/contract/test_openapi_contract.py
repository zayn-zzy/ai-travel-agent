"""Committed OpenAPI drift, security, and error-contract tests."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.observability.runtime import ObservabilityState
from travel_planner.persistence.database import Database

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
SNAPSHOT_PATH = REPOSITORY_ROOT / "services" / "api" / "openapi.json"
EXPORT_SCRIPT = REPOSITORY_ROOT / "scripts" / "export-openapi.py"
PROBLEM_MEDIA_TYPE = "application/problem+json"

TRIP_OPERATIONS = {
    ("/api/v1/trips", "post"): ("create_trip", "201"),
    ("/api/v1/trips", "get"): ("list_trips", "200"),
    ("/api/v1/trips/{trip_id}", "get"): ("get_trip", "200"),
    ("/api/v1/trips/{trip_id}", "patch"): ("update_trip", "200"),
    ("/api/v1/trips/{trip_id}", "delete"): ("archive_trip", "204"),
}


def test_committed_snapshot_exactly_matches_application_schema() -> None:
    """Any backend contract change requires regenerating the committed bytes."""
    live_schema = _live_schema()
    snapshot = _load_snapshot()

    assert snapshot == live_schema
    assert SNAPSHOT_PATH.read_bytes() == _canonical_json(live_schema)


def test_trip_operations_have_stable_ids_bearer_security_and_problem_details() -> None:
    """Generated clients retain stable Trip names, auth, and RFC 9457 failures."""
    schema = _load_snapshot()
    paths = _as_mapping(schema["paths"])
    components = _as_mapping(schema["components"])
    security_schemes = _as_mapping(components["securitySchemes"])

    assert security_schemes["CognitoBearer"] == {
        "type": "http",
        "description": "Amazon Cognito access token",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    assert "/metrics" not in paths

    reference_problem: dict[str, object] | None = None
    for (path, method), (operation_id, success_status) in TRIP_OPERATIONS.items():
        operation = _as_mapping(_as_mapping(paths[path])[method])
        responses = _as_mapping(operation["responses"])

        assert operation["operationId"] == operation_id
        assert operation["security"] == [{"CognitoBearer": []}]
        assert success_status in responses
        assert {"4XX", "422", "500"}.issubset(responses)

        for status in ("4XX", "422", "500"):
            problem = _problem_schema(responses, status)
            if reference_problem is None:
                reference_problem = problem
            else:
                assert problem == reference_problem

    assert reference_problem is not None
    assert reference_problem["title"] == "ProblemDetails"
    assert reference_problem["type"] == "object"
    assert reference_problem["additionalProperties"] is False
    assert set(_string_list(reference_problem["required"])) == {
        "code",
        "detail",
        "instance",
        "request_id",
        "status",
        "title",
        "trace_id",
    }
    properties = _as_mapping(reference_problem["properties"])
    assert {"type", "title", "status", "detail", "instance"}.issubset(properties)
    assert {"code", "request_id", "trace_id", "errors"}.issubset(properties)
    assert "$ref" not in json.dumps(reference_problem)

    errors = _as_mapping(properties["errors"])
    error_variants = _as_list(errors["anyOf"])
    validation_array = _as_mapping(error_variants[0])
    validation_issue = _as_mapping(validation_array["items"])
    assert validation_issue["additionalProperties"] is False
    assert set(_string_list(validation_issue["required"])) == {
        "error_type",
        "location",
        "message",
    }


def test_snapshot_contains_no_runtime_database_or_cognito_configuration() -> None:
    """Public schemas cannot expose dependency URLs or identity-provider metadata."""
    document = SNAPSHOT_PATH.read_text(encoding="utf-8")
    forbidden_values = {
        "TRAVEL_PLANNER_",
        "database_url",
        "cognito_issuer",
        "cognito_audience",
        "local_postgres_change_me",
        "local_redis_change_me",
        "postgresql://",
        "redis://",
        "127.0.0.1:5432",
        "ap-northeast-1_LOCALTEST",
        "localpublicappclientid",
        "/.well-known/jwks.json",
    }

    assert all(value not in document for value in forbidden_values)


def test_exporter_is_environment_independent_atomic_and_checkable(tmp_path: Path) -> None:
    """Hostile runtime settings cannot affect output and stale bytes fail `--check`."""
    output = tmp_path / "nested" / "openapi.json"
    hostile_environment = os.environ.copy()
    hostile_environment.update(
        {
            "TRAVEL_PLANNER_APP_NAME": "never-export-this-app-name",
            "TRAVEL_PLANNER_API_PREFIX": "/never-export-this-prefix",
            "TRAVEL_PLANNER_DATABASE_URL": (
                "postgresql://api:never-export-database-password@invalid.example/travel"
            ),
            "TRAVEL_PLANNER_COGNITO_ISSUER": "https://never-contact-this-host.example/pool",
            "TRAVEL_PLANNER_COGNITO_AUDIENCE": "neverexportclientid",
            "TRAVEL_PLANNER_ENVIRONMENT": "production",
        }
    )

    output.parent.mkdir(parents=True)
    output.write_text("{}\n", encoding="utf-8")
    stale = _run_exporter("--check", "--output", str(output), env=hostile_environment)
    assert stale.returncode == 1
    assert "stale" in stale.stderr

    exported = _run_exporter("--output", str(output), env=hostile_environment)
    assert exported.returncode == 0, exported.stderr
    assert output.read_bytes() == SNAPSHOT_PATH.read_bytes()
    first_stat = output.stat()
    assert not list(output.parent.glob(".openapi.json.*.tmp"))

    unchanged = _run_exporter("--output", str(output), env=hostile_environment)
    assert unchanged.returncode == 0, unchanged.stderr
    assert "Unchanged" in unchanged.stdout
    second_stat = output.stat()
    assert (second_stat.st_ino, second_stat.st_mtime_ns) == (
        first_stat.st_ino,
        first_stat.st_mtime_ns,
    )

    current = _run_exporter("--check", "--output", str(output), env=hostile_environment)
    assert current.returncode == 0, current.stderr
    combined_output = "\n".join(
        (
            stale.stdout,
            stale.stderr,
            exported.stdout,
            exported.stderr,
            current.stdout,
            current.stderr,
        )
    )
    assert "never-export" not in combined_output
    assert "never-contact" not in combined_output


def _live_schema() -> dict[str, object]:
    settings = Settings(environment="test", metrics_enabled=False)
    application = create_app(settings)
    try:
        schema: object = application.openapi()
        return _as_mapping(schema)
    finally:
        database = getattr(application.state, "database", None)
        assert isinstance(database, Database)
        asyncio.run(database.dispose())
        observability = getattr(application.state, "observability", None)
        assert isinstance(observability, ObservabilityState)
        observability.tracer_provider.shutdown()


def _load_snapshot() -> dict[str, object]:
    document: object = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    return _as_mapping(document)


def _canonical_json(schema: dict[str, object]) -> bytes:
    document = json.dumps(
        schema,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
        separators=(",", ": "),
    )
    return f"{document}\n".encode()


def _problem_schema(responses: dict[str, object], status: str) -> dict[str, object]:
    response = _as_mapping(responses[status])
    content = _as_mapping(response["content"])
    media_type = _as_mapping(content[PROBLEM_MEDIA_TYPE])
    return _as_mapping(media_type["schema"])


def _run_exporter(
    *arguments: str,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(EXPORT_SCRIPT), *arguments],
        cwd=REPOSITORY_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _as_mapping(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def _as_list(value: object) -> list[object]:
    assert isinstance(value, list)
    return cast("list[object]", value)


def _string_list(value: object) -> list[str]:
    items = _as_list(value)
    assert all(isinstance(item, str) for item in items)
    return cast("list[str]", items)
