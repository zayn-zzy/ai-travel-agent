"""Contract tests for the local Compose topology and security defaults."""

from pathlib import Path
from typing import cast

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]


def as_mapping(value: object) -> dict[str, object]:
    """Narrow decoded YAML values to the mapping shape under test."""
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def test_compose_defines_healthy_dependency_graph() -> None:
    """The API waits for healthy PostGIS and Redis services."""
    document: object = yaml.safe_load((REPOSITORY_ROOT / "compose.yaml").read_text())
    compose = as_mapping(document)
    services = as_mapping(compose["services"])

    assert set(services) == {"postgres", "redis", "api", "worker"}
    api = as_mapping(services["api"])
    depends_on = as_mapping(api["depends_on"])
    assert as_mapping(depends_on["postgres"])["condition"] == "service_healthy"
    assert as_mapping(depends_on["redis"])["condition"] == "service_healthy"

    for service_name in ("postgres", "redis", "api"):
        service = as_mapping(services[service_name])
        assert "healthcheck" in service
        ports = service["ports"]
        assert isinstance(ports, list)
        assert all(isinstance(port, str) and port.startswith("127.0.0.1:") for port in ports)

    worker = as_mapping(services["worker"])
    worker_depends_on = as_mapping(worker["depends_on"])
    assert as_mapping(worker_depends_on["postgres"])["condition"] == "service_healthy"
    assert as_mapping(worker_depends_on["redis"])["condition"] == "service_healthy"
    assert worker["profiles"] == ["planning"]
    assert "ports" not in worker


def test_compose_pins_images_and_persists_state() -> None:
    """Local state uses named volumes and avoids floating image tags."""
    document: object = yaml.safe_load((REPOSITORY_ROOT / "compose.yaml").read_text())
    compose = as_mapping(document)
    services = as_mapping(compose["services"])
    postgres = as_mapping(services["postgres"])
    redis = as_mapping(services["redis"])

    assert postgres["image"] == "postgis/postgis:17-3.5"
    assert redis["image"] == "redis:7.2.14-alpine3.21"
    assert postgres["volumes"] == ["postgres_data:/var/lib/postgresql/data"]
    assert redis["volumes"] == ["redis_data:/data"]
    assert set(as_mapping(compose["volumes"])) == {"postgres_data", "redis_data"}
    assert "POSTGRES_HOST_AUTH_METHOD" not in as_mapping(postgres["environment"])


def test_api_container_uses_restricted_runtime_defaults() -> None:
    """The API container is unprivileged and gets container-network URLs."""
    document: object = yaml.safe_load((REPOSITORY_ROOT / "compose.yaml").read_text())
    services = as_mapping(as_mapping(document)["services"])
    api = as_mapping(services["api"])
    environment = as_mapping(api["environment"])

    assert api["read_only"] is True
    assert api["cap_drop"] == ["ALL"]
    assert api["security_opt"] == ["no-new-privileges:true"]
    assert "@postgres:5432/" in cast("str", environment["TRAVEL_PLANNER_DATABASE_URL"])
    assert environment["TRAVEL_PLANNER_DATABASE_POOL_SIZE"] == (
        "${TRAVEL_PLANNER_DATABASE_POOL_SIZE:-5}"
    )
    assert environment["TRAVEL_PLANNER_DATABASE_MAX_OVERFLOW"] == (
        "${TRAVEL_PLANNER_DATABASE_MAX_OVERFLOW:-5}"
    )
    assert "@redis:6379/0" in cast("str", environment["TRAVEL_PLANNER_REDIS_URL"])


def test_worker_uses_the_same_restricted_image_and_explicit_factory() -> None:
    """The optional worker has no public port and owns a separate small pool."""
    document: object = yaml.safe_load((REPOSITORY_ROOT / "compose.yaml").read_text())
    services = as_mapping(as_mapping(document)["services"])
    worker = as_mapping(services["worker"])
    environment = as_mapping(worker["environment"])

    assert worker["command"] == ["python", "-m", "travel_planner.jobs.worker"]
    assert worker["read_only"] is True
    assert worker["cap_drop"] == ["ALL"]
    assert worker["security_opt"] == ["no-new-privileges:true"]
    assert environment["TRAVEL_PLANNER_SERVICE_NAME"] == "travel-planner-worker"
    assert environment["TRAVEL_PLANNER_WORKER_FACTORY"] == (
        "travel_planner.agents.worker_runtime:create_runtime"
    )
    assert environment["TRAVEL_PLANNER_DATABASE_POOL_SIZE"] == (
        "${TRAVEL_PLANNER_WORKER_DATABASE_POOL_SIZE:-2}"
    )
    assert "@postgres:5432/" in cast("str", environment["TRAVEL_PLANNER_DATABASE_URL"])
    assert "@redis:6379/0" in cast("str", environment["TRAVEL_PLANNER_REDIS_URL"])


def test_api_image_contains_migration_runtime_without_running_it_on_startup() -> None:
    """The deployment image can migrate explicitly but API replicas never race migrations."""
    dockerfile = (REPOSITORY_ROOT / "services" / "api" / "Dockerfile").read_text()

    assert "COPY alembic.ini ./" in dockerfile
    assert "COPY migrations ./migrations" in dockerfile
    assert "alembic" not in dockerfile.split("CMD", maxsplit=1)[1]
