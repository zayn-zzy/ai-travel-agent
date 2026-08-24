"""Contract tests for required pull-request CI and its security properties."""

import re
from pathlib import Path
from typing import cast

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
CI_WORKFLOW = REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml"
FULL_COMMIT_SHA = re.compile(r"^[^@]+@[0-9a-f]{40}$")
PINNED_CONTAINER = re.compile(r"ghcr\.io/gitleaks/gitleaks:v\d+\.\d+\.\d+@sha256:[0-9a-f]{64}")


def as_mapping(value: object) -> dict[str, object]:
    """Narrow decoded YAML values to the mapping shape under test."""
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def as_list(value: object) -> list[object]:
    """Narrow decoded YAML values to the list shape under test."""
    assert isinstance(value, list)
    return cast("list[object]", value)


def load_workflow(path: Path) -> dict[str, object]:
    """Load workflow YAML without YAML 1.1 coercing the `on` key to a boolean."""
    document: object = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    return as_mapping(document)


def job_steps(job: dict[str, object]) -> list[dict[str, object]]:
    """Return a job's steps as typed mappings."""
    return [as_mapping(step) for step in as_list(job["steps"])]


def combined_run_commands(job: dict[str, object]) -> str:
    """Combine all shell commands in a job for focused contract assertions."""
    return "\n".join(cast("str", step["run"]) for step in job_steps(job) if "run" in step)


def test_ci_runs_for_every_pr_master_push_and_merge_queue() -> None:
    """Required checks must never disappear because of path filtering."""
    workflow = load_workflow(CI_WORKFLOW)
    triggers = as_mapping(workflow["on"])

    assert set(triggers) == {"merge_group", "pull_request", "push", "workflow_dispatch"}
    assert triggers["pull_request"] == ""
    assert "paths" not in triggers
    assert as_mapping(workflow["permissions"]) == {"contents": "read"}


def test_ci_covers_frontend_backend_and_full_history_secret_scan() -> None:
    """Each T006 quality gate is explicit and backed by a frozen input."""
    jobs = as_mapping(load_workflow(CI_WORKFLOW)["jobs"])
    frontend = as_mapping(jobs["frontend"])
    backend = as_mapping(jobs["backend"])
    secret_scan = as_mapping(jobs["secret_scan"])

    frontend_commands = combined_run_commands(frontend)
    assert "pnpm install --frozen-lockfile" in frontend_commands
    assert all(
        command in frontend_commands for command in ("pnpm lint", "pnpm typecheck", "pnpm test")
    )
    assert any(
        "actions/cache@" in cast("str", step.get("uses", "")) for step in job_steps(frontend)
    )

    backend_commands = combined_run_commands(backend)
    assert "uv sync --directory services/api --frozen --extra dev" in backend_commands
    assert "make VENV=services/api/.venv check-api" in backend_commands
    assert any("enable-cache" in as_mapping(step.get("with", {})) for step in job_steps(backend))
    backend_services = as_mapping(backend["services"])
    postgres = as_mapping(backend_services["postgres"])
    assert postgres["image"] == "postgis/postgis:17-3.5"
    assert "pg_isready" in cast("str", postgres["options"])
    backend_environment = as_mapping(backend["env"])
    assert "TRAVEL_PLANNER_MIGRATION_TEST_DATABASE_URL" in backend_environment

    secret_steps = job_steps(secret_scan)
    checkout = next(
        step for step in secret_steps if "actions/checkout@" in cast("str", step.get("uses", ""))
    )
    assert as_mapping(checkout["with"])["fetch-depth"] == "0"
    assert PINNED_CONTAINER.search(combined_run_commands(secret_scan))


def test_required_checks_fails_closed() -> None:
    """The stable aggregate check rejects failed, cancelled, or skipped prerequisites."""
    jobs = as_mapping(load_workflow(CI_WORKFLOW)["jobs"])
    required = as_mapping(jobs["required_checks"])

    assert required["name"] == "Required checks"
    assert required["if"] == "always()"
    assert set(cast("list[str]", as_list(required["needs"]))) == {
        "frontend",
        "backend",
        "secret_scan",
    }
    command = combined_run_commands(required)
    assert '[ "$result" != "success" ]' in command
    assert "exit 1" in command


def test_all_workflow_actions_are_pinned_to_commit_shas() -> None:
    """Mutable action tags cannot silently change executable CI code."""
    workflow_paths = sorted((REPOSITORY_ROOT / ".github" / "workflows").glob("*.yml"))
    action_uses: list[str] = []

    for workflow_path in workflow_paths:
        jobs = as_mapping(load_workflow(workflow_path)["jobs"])
        for job_value in jobs.values():
            for step in job_steps(as_mapping(job_value)):
                if "uses" in step:
                    action_uses.append(cast("str", step["uses"]))

    assert action_uses
    assert all(FULL_COMMIT_SHA.fullmatch(action) for action in action_uses)
