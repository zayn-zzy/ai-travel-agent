"""Static dependency guards for provider-neutral domain and contract layers."""

from __future__ import annotations

import ast
import re
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[3]
DOMAIN_ROOT = SERVICE_ROOT / "src" / "travel_planner" / "domains"
CONTRACT_ROOT = SERVICE_ROOT / "src" / "travel_planner" / "providers" / "contracts"

BANNED_DOMAIN_IMPORTS = (
    "aiohttp",
    "foursquare",
    "google",
    "googlemaps",
    "here",
    "httpcore",
    "httpx",
    "mapbox",
    "open_meteo",
    "openmeteo",
    "openweather",
    "osrm",
    "requests",
    "tomtom",
    "travel_planner.providers",
    "urllib3",
    "valhalla",
)
BANNED_CONTRACT_IMPORTS = tuple(
    module for module in BANNED_DOMAIN_IMPORTS if module != "travel_planner.providers"
)
BANNED_VENDOR_TOKENS = (
    "foursquare",
    "google",
    "googlemaps",
    "here",
    "mapbox",
    "open_meteo",
    "openmeteo",
    "openweather",
    "osrm",
    "tomtom",
    "valhalla",
)
BANNED_CONTRACT_NAMES = {"Any", "object", "raw_payload", "raw_response", "vendor_payload"}


def parsed_python_files(root: Path) -> list[tuple[Path, ast.Module]]:
    """Parse all tracked Python modules beneath one architecture boundary."""
    return [
        (path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        for path in sorted(root.rglob("*.py"))
    ]


def imported_modules(tree: ast.Module) -> set[str]:
    """Collect absolute import targets without executing application modules."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def declared_identifiers(tree: ast.Module) -> set[str]:
    """Collect code identifiers while deliberately ignoring strings and docstrings."""
    identifiers: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            identifiers.add(node.name)
        elif isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, ast.arg):
            identifiers.add(node.arg)
    return identifiers


def contains_vendor_token(identifier: str) -> bool:
    """Match vendor words on identifier boundaries, not substrings such as 'where'."""
    parts = [
        part.casefold()
        for segment in re.split(r"[^A-Za-z0-9]+", identifier)
        for part in re.findall(
            r"[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+",
            segment,
        )
    ]
    compact_vendor_tokens = {token.replace("_", "") for token in BANNED_VENDOR_TOKENS}
    return any(
        "".join(parts[start:end]) in compact_vendor_tokens
        for start in range(len(parts))
        for end in range(start + 1, len(parts) + 1)
    )


def is_forbidden_contract_import(module: str) -> bool:
    """Allow sibling contracts while rejecting adapters and external SDKs."""
    if module == "travel_planner.providers":
        return True
    if module.startswith("travel_planner.providers."):
        return not (
            module == "travel_planner.providers.contracts"
            or module.startswith("travel_planner.providers.contracts.")
        )
    return any(
        module == banned or module.startswith(f"{banned}.") for banned in BANNED_CONTRACT_IMPORTS
    )


def test_vendor_identifier_guard_handles_snake_case_and_camel_case() -> None:
    """Supplier names cannot evade the boundary through identifier casing."""
    assert contains_vendor_token("OpenMeteoResponse")
    assert contains_vendor_token("open_meteo_response")
    assert contains_vendor_token("HereRoutingClient")
    assert not contains_vendor_token("somewhere_result")


def test_contract_import_guard_allows_only_the_contract_subpackage() -> None:
    """Contracts cannot import a future adapter under an innocuous alias."""
    assert is_forbidden_contract_import("travel_planner.providers.some_adapter")
    assert not is_forbidden_contract_import("travel_planner.providers.contracts.common")


def test_domains_do_not_import_provider_adapters_or_http_sdks() -> None:
    """Domain modules cannot acquire an outward dependency on adapters or SDKs."""
    violations: list[str] = []
    for path, tree in parsed_python_files(DOMAIN_ROOT):
        for module in imported_modules(tree):
            if any(
                module == banned or module.startswith(f"{banned}.")
                for banned in BANNED_DOMAIN_IMPORTS
            ):
                violations.append(f"{path.relative_to(SERVICE_ROOT)} imports {module}")

    assert violations == []


def test_contracts_do_not_import_vendor_or_http_sdk_types() -> None:
    """Only future adapter modules may depend on transport and supplier packages."""
    violations: list[str] = []
    for path, tree in parsed_python_files(CONTRACT_ROOT):
        for module in imported_modules(tree):
            if is_forbidden_contract_import(module):
                violations.append(f"{path.relative_to(SERVICE_ROOT)} imports {module}")

    assert violations == []


def test_domains_and_contracts_have_no_vendor_specific_identifiers() -> None:
    """Chosen suppliers may appear in adapters and docs, never public domain types."""
    violations = [
        f"{path.relative_to(SERVICE_ROOT)} declares {identifier}"
        for root in (DOMAIN_ROOT, CONTRACT_ROOT)
        for path, tree in parsed_python_files(root)
        for identifier in declared_identifiers(tree)
        if contains_vendor_token(identifier)
    ]
    assert violations == []


def test_contracts_cannot_hide_untyped_raw_provider_payloads() -> None:
    """Provider DTOs remain closed schemas instead of Any/object escape hatches."""
    violations = [
        f"{path.relative_to(SERVICE_ROOT)} declares {identifier}"
        for path, tree in parsed_python_files(CONTRACT_ROOT)
        for identifier in declared_identifiers(tree)
        if identifier in BANNED_CONTRACT_NAMES
    ]
    assert violations == []
