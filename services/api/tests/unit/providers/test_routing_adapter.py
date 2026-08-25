"""Deterministic tests for the Google Routes matrix adapter."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, cast

import anyio
import httpx
import pytest
from pydantic import SecretStr

from travel_planner.providers.contracts import (
    GeoPoint,
    ProviderError,
    ProviderErrorKind,
    RouteElementStatus,
    RouteMatrixRequest,
    RouteMatrixResult,
    RouteNotice,
    RouteWaypoint,
    RoutingCapabilities,
    TravelMode,
)
from travel_planner.providers.rate_limit import (
    RateLimitBucket,
    RateLimitDecision,
    RedisTokenBucketRateLimiter,
)
from travel_planner.providers.routing.google import GoogleRoutingAdapter

if TYPE_CHECKING:
    from collections.abc import Callable

NOW = datetime(2026, 8, 25, 8, 0, tzinfo=timezone.utc)
API_KEY_VALUE = "test-google-maps-api-key-123456"


class FakeWeightedLimiter:
    """Record element costs while serving deterministic admission decisions."""

    def __init__(
        self,
        decision: RateLimitDecision | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.decision = decision or RateLimitDecision(allowed=True)
        self.error = error
        self.costs: list[int] = []

    async def acquire(self, *, cost: int) -> RateLimitDecision:
        self.costs.append(cost)
        if self.error is not None:
            raise self.error
        return self.decision


class MatrixResponder:
    """Generate a complete response for each requested supplier tile."""

    def __init__(self, *, reverse: bool = True) -> None:
        self.reverse = reverse
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = cast("dict[str, object]", json.loads(request.content))
        origins = cast("list[object]", body["origins"])
        destinations = cast("list[object]", body["destinations"])
        elements = [
            {
                "originIndex": origin_index,
                "destinationIndex": destination_index,
                "status": {},
                "condition": "ROUTE_EXISTS",
                "distanceMeters": 1_000 + origin_index * 100 + destination_index,
                "duration": f"{120 + origin_index * 10 + destination_index}.2s",
            }
            for origin_index in range(len(origins))
            for destination_index in range(len(destinations))
        ]
        if self.reverse:
            elements.reverse()
        return httpx.Response(
            200,
            json=elements,
            headers={"content-type": "application/json"},
            request=request,
        )


class StaticResponder:
    """Serve one explicit status/payload response."""

    def __init__(
        self,
        payload: object,
        *,
        status_code: int = 200,
        content_type: str = "application/json",
        retry_after: str | None = None,
    ) -> None:
        self.payload = payload
        self.status_code = status_code
        self.content_type = content_type
        self.retry_after = retry_after
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        headers = {"content-type": self.content_type}
        if self.retry_after is not None:
            headers["retry-after"] = self.retry_after
        return httpx.Response(
            self.status_code,
            json=self.payload,
            headers=headers,
            request=request,
        )


class SlowResponder:
    """Cancelable transport handler for total-timeout coverage."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await anyio.sleep(1)
        return httpx.Response(200, json=[], request=request)


class DelayedMatrixResponder:
    """Return valid tiles slowly enough to prove one deadline spans all tiles."""

    def __init__(self, delay_seconds: float) -> None:
        self.delay_seconds = delay_seconds
        self.attempts: list[httpx.Request] = []
        self.completed = MatrixResponder()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.attempts.append(request)
        await anyio.sleep(self.delay_seconds)
        return await self.completed.handle(request)


class FakeRedisScriptClient:
    """Capture weighted Lua arguments."""

    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[tuple[str, int, tuple[str | int, ...]]] = []

    async def eval(
        self,
        script: str,
        numkeys: int,
        *keys_and_args: str | int,
    ) -> object:
        self.calls.append((script, numkeys, keys_and_args))
        return self.response


def _waypoint(identifier: str, latitude: float, longitude: float) -> RouteWaypoint:
    return RouteWaypoint(
        waypoint_id=identifier,
        location=GeoPoint(latitude=latitude, longitude=longitude),
    )


def _request(
    *,
    mode: TravelMode = TravelMode.DRIVING,
    origins: tuple[RouteWaypoint, ...] | None = None,
    destinations: tuple[RouteWaypoint, ...] | None = None,
    departure_at: datetime | None = None,
) -> RouteMatrixRequest:
    return RouteMatrixRequest(
        origins=origins or (_waypoint("o1", 35.0, 135.0), _waypoint("o2", 35.1, 135.1)),
        destinations=destinations or (_waypoint("d1", 35.2, 135.2), _waypoint("d2", 35.3, 135.3)),
        mode=mode,
        departure_at=departure_at,
        locale="zh-CN",
    )


def _adapter(
    *,
    client: httpx.AsyncClient,
    limiter: FakeWeightedLimiter,
    max_elements: int = 100,
    max_request_elements: int = 100,
    timeout_seconds: float = 0.2,
    clock: Callable[[], datetime] = lambda: NOW,
) -> GoogleRoutingAdapter:
    return GoogleRoutingAdapter(
        api_key=SecretStr(API_KEY_VALUE),
        http_client=client,
        rate_limiter=limiter,
        timeout_seconds=timeout_seconds,
        result_freshness_seconds=300,
        max_elements_per_http_call=max_elements,
        max_elements_per_request=max_request_elements,
        clock=clock,
    )


def _run(
    request: RouteMatrixRequest,
    responder: MatrixResponder | StaticResponder | SlowResponder | DelayedMatrixResponder,
    *,
    limiter: FakeWeightedLimiter | None = None,
    max_elements: int = 100,
    timeout_seconds: float = 0.2,
) -> tuple[RouteMatrixResult, FakeWeightedLimiter]:
    actual_limiter = limiter or FakeWeightedLimiter()

    async def exercise() -> RouteMatrixResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                client=client,
                limiter=actual_limiter,
                max_elements=max_elements,
                timeout_seconds=timeout_seconds,
            ).compute_route_matrix(request)

    return asyncio.run(exercise()), actual_limiter


def test_capabilities_are_provider_neutral_and_bounded() -> None:
    async def exercise() -> RoutingCapabilities:
        async with httpx.AsyncClient() as client:
            return await _adapter(client=client, limiter=FakeWeightedLimiter()).get_capabilities()

    capabilities = asyncio.run(exercise())
    assert capabilities.supported_modes == (
        TravelMode.WALKING,
        TravelMode.DRIVING,
        TravelMode.TRANSIT,
    )
    assert capabilities.max_origins == capabilities.max_destinations == 10
    assert capabilities.max_elements == 100


def test_capabilities_and_admission_respect_local_atomic_burst_capacity() -> None:
    responder = MatrixResponder()
    limiter = FakeWeightedLimiter()

    async def exercise() -> tuple[RoutingCapabilities, ProviderError]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(
                client=client,
                limiter=limiter,
                max_elements=4,
                max_request_elements=4,
            )
            capabilities = await adapter.get_capabilities()
            with pytest.raises(ProviderError) as captured:
                await adapter.compute_route_matrix(
                    _request(
                        origins=tuple(
                            _waypoint(f"o{index}", 35.0 + index / 100, 135.0) for index in range(3)
                        ),
                        destinations=tuple(
                            _waypoint(f"d{index}", 35.5 + index / 100, 135.5) for index in range(2)
                        ),
                    )
                )
            return capabilities, captured.value

    capabilities, error = asyncio.run(exercise())

    assert capabilities.max_elements == 4
    assert error.kind is ProviderErrorKind.INVALID_REQUEST
    assert limiter.costs == []
    assert responder.requests == []
    assert capabilities.supports_departure_time is True


def test_driving_matrix_normalizes_unordered_response_and_fixed_request() -> None:
    responder = MatrixResponder()
    request = _request(departure_at=NOW + timedelta(hours=1))

    result, limiter = _run(request, responder)

    assert result.mode is TravelMode.DRIVING
    assert result.origin_ids == ("o1", "o2")
    assert result.destination_ids == ("d1", "d2")
    assert [(item.origin_id, item.destination_id) for item in result.elements] == [
        ("o1", "d1"),
        ("o1", "d2"),
        ("o2", "d1"),
        ("o2", "d2"),
    ]
    assert result.elements[0].duration_seconds == 121
    assert result.elements[0].distance_meters == 1_000
    assert result.source.provider_id == "google_maps"
    assert result.source.expires_at == NOW + timedelta(seconds=300)
    assert result.notices == ()
    assert limiter.costs == [4]

    sent = responder.requests[0]
    assert sent.method == "POST"
    assert sent.url.host == "routes.googleapis.com"
    assert sent.url.path == "/distanceMatrix/v2:computeRouteMatrix"
    assert sent.headers["x-goog-api-key"] == API_KEY_VALUE
    assert sent.headers["x-goog-fieldmask"] == (
        "originIndex,destinationIndex,status,condition,distanceMeters,duration"
    )
    body = cast("dict[str, object]", json.loads(sent.content))
    assert body["travelMode"] == "DRIVE"
    assert body["routingPreference"] == "TRAFFIC_UNAWARE"
    assert body["departureTime"] == "2026-08-25T09:00:00Z"
    assert body["languageCode"] == "zh-CN"


@pytest.mark.parametrize(
    ("mode", "supplier_mode"),
    [(TravelMode.WALKING, "WALK"), (TravelMode.TRANSIT, "TRANSIT")],
)
def test_walking_and_transit_modes_have_explicit_capability_behavior(
    mode: TravelMode,
    supplier_mode: str,
) -> None:
    responder = MatrixResponder()

    result, _ = _run(_request(mode=mode), responder)

    body = cast("dict[str, object]", json.loads(responder.requests[0].content))
    assert body["travelMode"] == supplier_mode
    assert "routingPreference" not in body
    expected_notices = (RouteNotice.WALKING_ROUTE_CAUTION,) if mode is TravelMode.WALKING else ()
    assert result.notices == expected_notices


def test_element_outcomes_distinguish_no_route_and_degraded_pair() -> None:
    payload = [
        {
            "originIndex": 0,
            "destinationIndex": 0,
            "status": {},
            "condition": "ROUTE_EXISTS",
            "distanceMeters": 10,
            "duration": "0.001s",
        },
        {
            "originIndex": 0,
            "destinationIndex": 1,
            "status": {},
            "condition": "ROUTE_NOT_FOUND",
        },
        {
            "originIndex": 1,
            "destinationIndex": 0,
            "status": {"code": 13},
        },
        {
            "originIndex": 1,
            "destinationIndex": 1,
            "status": {},
            "condition": "ROUTE_EXISTS",
            "distanceMeters": 0,
            "duration": "0s",
        },
    ]

    result, _ = _run(_request(), StaticResponder(payload))

    assert [item.status for item in result.elements] == [
        RouteElementStatus.ROUTE_FOUND,
        RouteElementStatus.NO_ROUTE,
        RouteElementStatus.UNAVAILABLE,
        RouteElementStatus.ROUTE_FOUND,
    ]
    assert result.elements[0].duration_seconds == 1
    assert result.elements[1].duration_seconds is None


def test_matrix_above_http_cap_is_tiled_and_reassembled_completely() -> None:
    origins = tuple(_waypoint(f"o{index}", 35.0 + index / 100, 135.0) for index in range(3))
    destinations = tuple(_waypoint(f"d{index}", 35.5 + index / 100, 135.5) for index in range(3))
    responder = MatrixResponder()

    result, limiter = _run(
        _request(origins=origins, destinations=destinations),
        responder,
        max_elements=4,
    )

    assert len(responder.requests) == 3
    assert limiter.costs == [9]
    assert len(result.elements) == 9
    assert {(item.origin_id, item.destination_id) for item in result.elements} == {
        (origin.waypoint_id, destination.waypoint_id)
        for origin in origins
        for destination in destinations
    }


def test_duplicate_coordinates_are_deduplicated_only_within_one_request() -> None:
    origins = (_waypoint("o1", 35.0, 135.0), _waypoint("o2", 35.0, 135.0))
    destinations = (_waypoint("d1", 35.2, 135.2), _waypoint("d2", 35.2, 135.2))
    responder = MatrixResponder()

    result, limiter = _run(
        _request(origins=origins, destinations=destinations),
        responder,
    )

    assert len(responder.requests) == 1
    body = cast("dict[str, object]", json.loads(responder.requests[0].content))
    assert len(cast("list[object]", body["origins"])) == 1
    assert len(cast("list[object]", body["destinations"])) == 1
    assert limiter.costs == [1]
    assert len(result.elements) == 4
    assert len({(item.distance_meters, item.duration_seconds) for item in result.elements}) == 1


def test_identical_calls_do_not_share_distance_or_duration_cache() -> None:
    responder = MatrixResponder()
    limiter = FakeWeightedLimiter()

    async def exercise() -> tuple[RouteMatrixResult, RouteMatrixResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(client=client, limiter=limiter)
            return (
                await adapter.compute_route_matrix(_request()),
                await adapter.compute_route_matrix(_request()),
            )

    first, second = asyncio.run(exercise())
    assert first == second
    assert len(responder.requests) == 2
    assert limiter.costs == [4, 4]


@pytest.mark.parametrize(
    ("mode", "departure_at"),
    [
        (TravelMode.DRIVING, NOW - timedelta(seconds=1)),
        (TravelMode.WALKING, NOW - timedelta(seconds=1)),
        (TravelMode.TRANSIT, NOW - timedelta(days=7, seconds=1)),
        (TravelMode.TRANSIT, NOW + timedelta(days=100, seconds=1)),
    ],
)
def test_invalid_departure_window_is_rejected_before_limiter_and_network(
    mode: TravelMode,
    departure_at: datetime,
) -> None:
    responder = MatrixResponder()
    limiter = FakeWeightedLimiter()

    with pytest.raises(ProviderError) as captured:
        _run(_request(mode=mode, departure_at=departure_at), responder, limiter=limiter)

    assert captured.value.kind is ProviderErrorKind.INVALID_REQUEST
    assert responder.requests == []
    assert limiter.costs == []


def test_limiter_rejection_and_failure_are_fail_closed() -> None:
    limiters = (
        FakeWeightedLimiter(RateLimitDecision(allowed=False, retry_after_seconds=11)),
        FakeWeightedLimiter(error=RuntimeError("redis down")),
    )
    for limiter in limiters:
        responder = MatrixResponder()
        with pytest.raises(ProviderError) as captured:
            _run(_request(), responder, limiter=limiter)
        assert captured.value.kind is (
            ProviderErrorKind.RATE_LIMITED
            if limiter.error is None
            else ProviderErrorKind.UNAVAILABLE
        )
        assert responder.requests == []
        assert limiter.costs == [4]


@pytest.mark.parametrize(
    ("status_code", "kind"),
    [
        (400, ProviderErrorKind.INVALID_REQUEST),
        (401, ProviderErrorKind.AUTHENTICATION),
        (403, ProviderErrorKind.PERMISSION_DENIED),
        (409, ProviderErrorKind.QUOTA_EXHAUSTED),
        (429, ProviderErrorKind.RATE_LIMITED),
        (503, ProviderErrorKind.UNAVAILABLE),
    ],
)
def test_http_errors_are_sanitized_and_stably_classified(
    status_code: int,
    kind: ProviderErrorKind,
) -> None:
    responder = StaticResponder(
        {"error": {"message": f"secret {API_KEY_VALUE}"}},
        status_code=status_code,
        retry_after="8",
    )

    with pytest.raises(ProviderError) as captured:
        _run(_request(), responder)

    assert captured.value.kind is kind
    assert API_KEY_VALUE not in str(captured.value)
    assert "secret" not in str(captured.value)
    if status_code == 429:
        assert captured.value.retry_after_seconds == 8


@pytest.mark.parametrize(
    "payload",
    [
        [],
        [
            {
                "originIndex": 0,
                "destinationIndex": 0,
                "condition": "ROUTE_EXISTS",
                "distanceMeters": 1,
                "duration": "1s",
            }
        ]
        * 4,
        [
            {
                "originIndex": 9,
                "destinationIndex": 0,
                "condition": "ROUTE_EXISTS",
                "distanceMeters": 1,
                "duration": "1s",
            }
        ]
        * 4,
        [
            {
                "originIndex": 0,
                "destinationIndex": 0,
                "condition": "ROUTE_EXISTS",
                "distanceMeters": 1,
                "duration": "not-seconds",
            },
            {
                "originIndex": 0,
                "destinationIndex": 1,
                "condition": "ROUTE_NOT_FOUND",
            },
            {"originIndex": 1, "destinationIndex": 0, "status": {"code": 13}},
            {"originIndex": 1, "destinationIndex": 1, "status": {"code": 13}},
        ],
    ],
)
def test_missing_duplicate_out_of_range_or_malformed_elements_are_invalid(payload: object) -> None:
    with pytest.raises(ProviderError) as captured:
        _run(_request(), StaticResponder(payload))
    assert captured.value.kind is ProviderErrorKind.INVALID_RESPONSE


def test_total_timeout_is_enforced() -> None:
    responder = SlowResponder()
    with pytest.raises(ProviderError) as captured:
        _run(_request(), responder, timeout_seconds=0.01)
    assert captured.value.kind is ProviderErrorKind.TIMEOUT
    assert len(responder.requests) == 1


def test_one_total_timeout_covers_every_http_tile() -> None:
    responder = DelayedMatrixResponder(delay_seconds=0.015)
    origins = (_waypoint("o1", 35.0, 135.0), _waypoint("o2", 35.1, 135.1))
    destinations = (_waypoint("d1", 35.2, 135.2), _waypoint("d2", 35.3, 135.3))

    with pytest.raises(ProviderError) as captured:
        _run(
            _request(origins=origins, destinations=destinations),
            responder,
            max_elements=1,
            timeout_seconds=0.025,
        )

    assert captured.value.kind is ProviderErrorKind.TIMEOUT
    assert len(responder.completed.requests) == 1
    assert 1 < len(responder.attempts) < 4


def test_redis_limiter_atomically_spends_weighted_matrix_elements() -> None:
    redis = FakeRedisScriptClient([1, 0])
    limiter = RedisTokenBucketRateLimiter(
        redis,
        requests_per_window=1_000,
        window_seconds=60,
        burst_capacity=100,
        bucket=RateLimitBucket.ROUTING_MATRIX,
    )

    decision = asyncio.run(limiter.acquire(cost=37))

    assert decision == RateLimitDecision(allowed=True)
    script, numkeys, arguments = redis.calls[0]
    assert "tokens >= cost" in script
    assert numkeys == 1
    assert arguments == ("provider:routing:matrix:rate:v1", 1_000, 60, 100, 37)
