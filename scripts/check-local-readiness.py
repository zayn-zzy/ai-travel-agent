#!/usr/bin/env python3
"""Validate the running local API readiness contract without extra packages."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

EXPECTED_CHECKS = {"postgresql": "ready", "redis": "ready"}


def parse_arguments() -> argparse.Namespace:
    """Parse the readiness endpoint supplied by the Make target."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000/health/ready")
    return parser.parse_args()


def fetch_json(url: str) -> dict[str, Any]:
    """Fetch and decode one readiness response."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError("readiness response is not a JSON object")
    return payload


def main() -> int:
    """Return non-zero unless both real infrastructure probes are ready."""
    arguments = parse_arguments()
    try:
        payload = fetch_json(arguments.url)
    except (OSError, ValueError, urllib.error.URLError) as error:
        print(f"readiness request failed: {type(error).__name__}", file=sys.stderr)
        return 1

    if payload != {"status": "ready", "checks": EXPECTED_CHECKS}:
        print(f"unexpected readiness response: {payload!r}", file=sys.stderr)
        return 1

    print("API readiness passed: PostgreSQL/PostGIS and Redis are ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
