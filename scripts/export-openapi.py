#!/usr/bin/env python3
"""Export the FastAPI OpenAPI contract as stable, deterministic JSON."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
API_SOURCE = REPOSITORY_ROOT / "services" / "api" / "src"
DEFAULT_OUTPUT = REPOSITORY_ROOT / "services" / "api" / "openapi.json"
RUNTIME_ENV_PREFIX = "TRAVEL_PLANNER_"


def generate_openapi_schema() -> dict[str, Any]:
    """Build the application contract without starting a lifespan or external client."""
    _ignore_runtime_environment()
    sys.path.insert(0, str(API_SOURCE))

    from travel_planner.core.config import Settings
    from travel_planner.main import create_app
    from travel_planner.observability.runtime import ObservabilityState
    from travel_planner.persistence.database import Database

    settings = Settings(environment="test", metrics_enabled=False)
    application = create_app(settings)
    try:
        schema = application.openapi()
    finally:
        database = getattr(application.state, "database", None)
        if isinstance(database, Database):
            asyncio.run(database.dispose())
        observability = getattr(application.state, "observability", None)
        if isinstance(observability, ObservabilityState):
            observability.tracer_provider.shutdown()
    return schema


def serialize_openapi(schema: dict[str, Any]) -> bytes:
    """Serialize recursively sorted UTF-8 JSON with one trailing newline."""
    document = json.dumps(
        schema,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
        separators=(",", ": "),
    )
    return f"{document}\n".encode()


def write_atomically(destination: Path, content: bytes) -> bool:
    """Replace the destination atomically, unless its bytes are already current."""
    try:
        if destination.read_bytes() == content:
            return False
    except FileNotFoundError:
        pass

    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent,
        prefix=f".{destination.name}.",
        suffix=".tmp",
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        temporary_path.chmod(0o644)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Export or verify the committed OpenAPI snapshot."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="OpenAPI JSON destination (default: services/api/openapi.json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail when the destination differs instead of writing it",
    )
    arguments = parser.parse_args(argv)
    content = serialize_openapi(generate_openapi_schema())
    destination = arguments.output.resolve()

    if arguments.check:
        try:
            current = destination.read_bytes()
        except FileNotFoundError:
            current = None
        if current != content:
            print(
                f"OpenAPI snapshot is stale: {destination}",
                file=sys.stderr,
            )
            return 1
        print(f"OpenAPI snapshot is current: {destination}")
        return 0

    changed = write_atomically(destination, content)
    action = "Updated" if changed else "Unchanged"
    print(f"{action} OpenAPI snapshot: {destination}")
    return 0


def _ignore_runtime_environment() -> None:
    """Prevent local/deployment configuration from changing or entering the contract."""
    for name in tuple(os.environ):
        if name.startswith(RUNTIME_ENV_PREFIX):
            del os.environ[name]


if __name__ == "__main__":
    raise SystemExit(main())
