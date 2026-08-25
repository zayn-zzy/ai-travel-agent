"""Privacy and validation boundaries for durable planning job values."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from travel_planner.jobs.models import JobEventPayload


def test_event_payload_accepts_only_stable_question_codes() -> None:
    payload = JobEventPayload(
        code="planning_needs_input",
        question_codes=("confirm_destination",),
    )

    assert payload.model_dump(mode="json") == {
        "code": "planning_needs_input",
        "version_no": None,
        "retry_after_seconds": None,
        "attempt": None,
        "warning_codes": [],
        "question_codes": ["confirm_destination"],
    }


@pytest.mark.parametrize(
    "value",
    [
        {"questions": ("Which Kyoto did the user mean?",)},
        {"question_codes": ("Tokyo Station",)},
        {"question_codes": ("confirm_destination", "confirm_destination")},
    ],
)
def test_event_payload_rejects_text_and_noncanonical_question_values(
    value: dict[str, tuple[str, ...]],
) -> None:
    with pytest.raises(ValidationError):
        JobEventPayload.model_validate(value)
