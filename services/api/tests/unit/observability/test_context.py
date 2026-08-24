"""Tests for request and queue correlation context."""

import asyncio

import pytest
from pydantic import ValidationError

from travel_planner.observability.context import (
    CorrelationCarrier,
    LogContext,
    bind_log_context,
    get_log_context,
    new_request_id,
)

VALID_TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def test_new_request_id_keeps_only_safe_bounded_values() -> None:
    """Caller IDs cannot inject log lines or unbounded values."""
    assert new_request_id("request-123") == "request-123"

    generated_for_spaces = new_request_id("unsafe request")
    generated_for_length = new_request_id("a" * 65)

    assert len(generated_for_spaces) == 32
    assert len(generated_for_length) == 32
    assert generated_for_spaces != generated_for_length


@pytest.mark.parametrize(
    "traceparent",
    [
        "00-00000000000000000000000000000000-00f067aa0ba902b7-01",
        "00-4bf92f3577b34da6a3ce929d0e0e4736-0000000000000000-01",
        "00-4BF92F3577B34DA6A3CE929D0E0E4736-00f067aa0ba902b7-01",
        "ff-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        "malformed",
    ],
)
def test_correlation_carrier_rejects_invalid_traceparent(traceparent: str) -> None:
    """Invalid W3C identifiers cannot enter the worker boundary."""
    with pytest.raises(ValidationError):
        CorrelationCarrier(request_id="request-123", traceparent=traceparent)


def test_correlation_carrier_round_trips_through_json() -> None:
    """The queue metadata contract survives process-neutral JSON serialization."""
    carrier = CorrelationCarrier(
        request_id="request-123",
        traceparent=VALID_TRACEPARENT,
    )

    restored = CorrelationCarrier.model_validate_json(carrier.model_dump_json())

    assert restored == carrier
    with pytest.raises(ValidationError):
        CorrelationCarrier.model_validate(
            {
                **carrier.model_dump(),
                "unexpected": "not-allowed",
            }
        )
    with pytest.raises(ValidationError):
        CorrelationCarrier.model_validate(
            {
                **carrier.model_dump(),
                "tracestate": "vendor=untrusted-value",
            }
        )


def test_nested_log_context_is_restored_after_errors() -> None:
    """ContextVar tokens prevent correlation leakage between executions."""
    outer = LogContext(request_id="outer", component="api")
    inner = LogContext(request_id="inner", component="worker", job_id="job-1")

    with bind_log_context(outer):
        assert get_log_context() == outer
        with pytest.raises(RuntimeError, match="probe"), bind_log_context(inner):
            assert get_log_context() == inner
            raise RuntimeError("probe")
        assert get_log_context() == outer

    assert get_log_context() is None


def test_concurrent_log_contexts_do_not_cross_contaminate() -> None:
    """Concurrent async work retains its own request identifier."""

    async def exercise() -> list[str]:
        both_bound = asyncio.Event()
        bound_count = 0
        bound_lock = asyncio.Lock()

        async def observe(request_id: str) -> str:
            nonlocal bound_count
            with bind_log_context(LogContext(request_id=request_id, component="api")):
                async with bound_lock:
                    bound_count += 1
                    if bound_count == 2:
                        both_bound.set()
                await both_bound.wait()
                context = get_log_context()
                assert context is not None
                return context.request_id

        return list(await asyncio.gather(observe("request-a"), observe("request-b")))

    assert asyncio.run(exercise()) == ["request-a", "request-b"]
    assert get_log_context() is None
