"""Deterministic tests for the Open-Meteo Commercial weather adapter."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import anyio
import httpx
import pytest
from pydantic import SecretStr

from travel_planner.providers.contracts import (
    GeoPoint,
    ProviderError,
    ProviderErrorKind,
    WeatherCondition,
    WeatherDataKind,
    WeatherRequest,
    WeatherResult,
    WeatherUnavailableReason,
)
from travel_planner.providers.rate_limit import RateLimitDecision
from travel_planner.providers.weather.cache import RedisWeatherCache
from travel_planner.providers.weather.open_meteo import (
    OPEN_METEO_PROVIDER_ID,
    OpenMeteoWeatherAdapter,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from travel_planner.providers.rate_limit import WeightedProviderRateLimiter
    from travel_planner.providers.weather.cache import WeatherCache

NOW = datetime(2026, 8, 25, 0, 0, tzinfo=timezone.utc)
API_KEY_VALUE = "test-open-meteo-key-123456"


class FakeCache:
    """In-memory cache double with explicit failures."""

    def __init__(self, value: WeatherResult | None = None, *, fail: bool = False) -> None:
        self.value = value
        self.fail = fail
        self.get_calls: list[str] = []
        self.set_calls: list[tuple[str, WeatherResult, int]] = []
        self.delete_calls: list[str] = []

    async def get(self, cache_digest: str) -> WeatherResult | None:
        self.get_calls.append(cache_digest)
        if self.fail:
            raise RuntimeError("secret coordinate cache failure")
        return self.value

    async def set(
        self,
        cache_digest: str,
        result: WeatherResult,
        *,
        ttl_seconds: int,
    ) -> None:
        if self.fail:
            raise RuntimeError("secret cache write failure")
        self.set_calls.append((cache_digest, result, ttl_seconds))
        self.value = result

    async def delete(self, cache_digest: str) -> None:
        self.delete_calls.append(cache_digest)
        self.value = None


class FakeLimiter:
    """Admission double for one supplier operation."""

    def __init__(
        self,
        decision: RateLimitDecision | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.decision = decision or RateLimitDecision(allowed=True)
        self.error = error
        self.calls = 0
        self.costs: list[int] = []

    async def acquire(self, *, cost: int) -> RateLimitDecision:
        self.calls += 1
        self.costs.append(cost)
        if self.error is not None:
            raise self.error
        return self.decision


class Responder:
    """Capture requests and serve one bounded response."""

    def __init__(
        self,
        payload: object,
        *,
        status_code: int = 200,
        content_type: str = "application/json; charset=utf-8",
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
    """Cancelable response used to prove the total timeout."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await anyio.sleep(1)
        return httpx.Response(200, json=_forecast_payload(), request=request)


class FakeRedis:
    """String-command double for normalized cache serialization."""

    def __init__(self) -> None:
        self.value: object = None
        self.set_calls: list[tuple[str, str, int]] = []

    async def get(self, name: str) -> object:
        return self.value

    async def set(self, name: str, value: str, *, ex: int) -> object:
        self.set_calls.append((name, value, ex))
        self.value = value
        return True

    async def delete(self, *names: str) -> object:
        self.value = None
        return len(names)


def _request(
    *,
    start_date: date = date(2026, 8, 25),
    end_date: date = date(2026, 8, 26),
) -> WeatherRequest:
    return WeatherRequest(
        location=GeoPoint(latitude=35.6762, longitude=139.6503),
        start_date=start_date,
        end_date=end_date,
        timezone="Asia/Tokyo",
    )


def _forecast_payload(
    dates: tuple[str, ...] = ("2026-08-25", "2026-08-26"),
) -> dict[str, object]:
    count = len(dates)
    repeat = (count // 2) + 1
    return {
        "timezone": "Asia/Tokyo",
        "daily_units": {
            "weather_code": "wmo code",
            "temperature_2m_min": "°C",
            "temperature_2m_max": "°C",
            "precipitation_probability_max": "%",
            "precipitation_sum": "mm",
            "wind_speed_10m_max": "km/h",
        },
        "daily": {
            "time": list(dates),
            "weather_code": ([0, 61] * repeat)[:count],
            "temperature_2m_min": ([20.0, 21.0] * repeat)[:count],
            "temperature_2m_max": ([30.0, 29.0] * repeat)[:count],
            "precipitation_probability_max": ([10.0, 80.0] * repeat)[:count],
            "precipitation_sum": ([0.0, 4.5] * repeat)[:count],
            "wind_speed_10m_max": ([12.0, 18.0] * repeat)[:count],
        },
    }


def _climate_payload(
    dates: tuple[str, ...] = ("2026-09-20", "2026-09-21"),
) -> dict[str, object]:
    count = len(dates)
    repeat = (count // 2) + 1
    return {
        "timezone": "Asia/Tokyo",
        "daily_units": {
            "temperature_2m_min": "°C",
            "temperature_2m_max": "°C",
            "precipitation_sum": "mm",
            "snowfall_sum": "cm",
            "cloud_cover_mean": "%",
            "wind_speed_10m_max": "km/h",
        },
        "daily": {
            "time": list(dates),
            "temperature_2m_min": ([17.0, 18.0] * repeat)[:count],
            "temperature_2m_max": ([25.0, 26.0] * repeat)[:count],
            "precipitation_sum": ([0.0, 2.0] * repeat)[:count],
            "snowfall_sum": ([0.0, 0.0] * repeat)[:count],
            "cloud_cover_mean": ([10.0, 90.0] * repeat)[:count],
            "wind_speed_10m_max": ([15.0, 20.0] * repeat)[:count],
        },
    }


def _adapter(
    *,
    http_client: httpx.AsyncClient,
    cache: WeatherCache,
    forecast_limiter: WeightedProviderRateLimiter,
    climate_limiter: WeightedProviderRateLimiter,
    clock: Callable[[], datetime] = lambda: NOW,
    timeout_seconds: float = 0.2,
) -> OpenMeteoWeatherAdapter:
    return OpenMeteoWeatherAdapter(
        api_key=SecretStr(API_KEY_VALUE),
        http_client=http_client,
        cache=cache,
        forecast_rate_limiter=forecast_limiter,
        climate_rate_limiter=climate_limiter,
        timeout_seconds=timeout_seconds,
        forecast_horizon_days=16,
        forecast_cache_ttl_seconds=1_800,
        climate_cache_ttl_seconds=2_592_000,
        negative_cache_ttl_seconds=300,
        clock=clock,
    )


def _run(
    request: WeatherRequest,
    responder: Responder | SlowResponder,
    *,
    cache: FakeCache | None = None,
    forecast_limiter: FakeLimiter | None = None,
    climate_limiter: FakeLimiter | None = None,
    timeout_seconds: float = 0.2,
) -> tuple[WeatherResult, FakeCache, FakeLimiter, FakeLimiter]:
    actual_cache = cache or FakeCache()
    actual_forecast_limiter = forecast_limiter or FakeLimiter()
    actual_climate_limiter = climate_limiter or FakeLimiter()

    async def exercise() -> WeatherResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=actual_cache,
                forecast_limiter=actual_forecast_limiter,
                climate_limiter=actual_climate_limiter,
                timeout_seconds=timeout_seconds,
            ).get_weather(request)

    return (
        asyncio.run(exercise()),
        actual_cache,
        actual_forecast_limiter,
        actual_climate_limiter,
    )


def test_forecast_normalizes_daily_values_and_uses_commercial_endpoint() -> None:
    responder = Responder(_forecast_payload())

    result, cache, forecast_limiter, climate_limiter = _run(_request(), responder)

    assert result.kind is WeatherDataKind.FORECAST
    assert [day.condition for day in result.days] == [WeatherCondition.CLEAR, WeatherCondition.RAIN]
    assert result.days[1].precipitation_probability_percent == 80.0
    assert result.source is not None
    assert result.source.provider_id == OPEN_METEO_PROVIDER_ID
    assert result.source.expires_at == NOW + timedelta(seconds=1_800)
    assert "Open-Meteo" in result.source.attributions[0].text
    assert str(result.source.attributions[1].url) == (
        "https://creativecommons.org/licenses/by/4.0/"
    )
    assert forecast_limiter.calls == 1
    assert forecast_limiter.costs == [1]
    assert climate_limiter.calls == 0
    assert cache.set_calls[0][2] == 1_800

    sent = responder.requests[0]
    assert sent.url.host == "customer-api.open-meteo.com"
    assert sent.url.path == "/v1/forecast"
    assert sent.url.params["apikey"] == API_KEY_VALUE
    assert sent.url.params["timezone"] == "Asia/Tokyo"
    assert sent.url.params["start_date"] == "2026-08-25"
    assert "weather_code" in sent.url.params["daily"]


def test_far_future_window_uses_climate_projection_without_mixing_kinds() -> None:
    responder = Responder(_climate_payload())
    request = _request(start_date=date(2026, 9, 20), end_date=date(2026, 9, 21))

    result, cache, forecast_limiter, climate_limiter = _run(request, responder)

    assert result.kind is WeatherDataKind.CLIMATE_NORMAL
    assert [day.condition for day in result.days] == [WeatherCondition.CLEAR, WeatherCondition.RAIN]
    assert all(day.precipitation_probability_percent is None for day in result.days)
    assert result.source is not None
    assert tuple(item.text for item in result.source.attributions)[2].startswith(
        "Climate projection"
    )
    assert cache.set_calls[0][2] == 2_592_000
    assert forecast_limiter.calls == 0
    assert climate_limiter.calls == 1
    assert climate_limiter.costs == [1]
    sent = responder.requests[0]
    assert sent.url.path == "/v1/climate"
    assert sent.url.params["models"] == "MRI_AGCM3_2_S"


def test_long_window_atomically_reserves_commercial_billable_call_blocks() -> None:
    start_date = date(2026, 9, 1)
    dates = tuple((start_date + timedelta(days=offset)).isoformat() for offset in range(31))
    request = _request(start_date=start_date, end_date=start_date + timedelta(days=30))

    result, _, _, climate_limiter = _run(request, Responder(_climate_payload(dates)))

    assert result.kind is WeatherDataKind.CLIMATE_NORMAL
    assert len(result.days) == 31
    assert climate_limiter.costs == [3]


def test_window_crossing_forecast_boundary_uses_climate_for_every_day() -> None:
    dates = tuple((date(2026, 9, 8) + timedelta(days=offset)).isoformat() for offset in range(3))
    payload = _climate_payload(dates)
    request = _request(start_date=date(2026, 9, 8), end_date=date(2026, 9, 10))

    result, _, forecast_limiter, climate_limiter = _run(request, Responder(payload))

    assert result.kind is WeatherDataKind.CLIMATE_NORMAL
    assert len(result.days) == 3
    assert forecast_limiter.calls == 0
    assert climate_limiter.calls == 1


@pytest.mark.parametrize(
    ("start_date", "end_date"),
    [
        (date(2026, 8, 24), date(2026, 8, 25)),
        (date(2050, 1, 2), date(2050, 1, 3)),
    ],
)
def test_unsupported_windows_are_local_results_without_network(
    start_date: date,
    end_date: date,
) -> None:
    responder = Responder(_forecast_payload())

    result, cache, forecast_limiter, climate_limiter = _run(
        _request(start_date=start_date, end_date=end_date),
        responder,
    )

    assert result.kind is WeatherDataKind.UNAVAILABLE
    assert result.unavailable_reason is WeatherUnavailableReason.OUTSIDE_SUPPORTED_WINDOW
    assert result.source is None
    assert responder.requests == []
    assert cache.get_calls == []
    assert forecast_limiter.calls == climate_limiter.calls == 0


def test_empty_supplier_daily_data_is_explicit_attributed_no_coverage() -> None:
    payload = _forecast_payload(())

    result, cache, _, _ = _run(_request(), Responder(payload))

    assert result.kind is WeatherDataKind.UNAVAILABLE
    assert result.unavailable_reason is WeatherUnavailableReason.NO_COVERAGE
    assert result.source is not None
    assert result.source.provider_id == OPEN_METEO_PROVIDER_ID
    assert cache.set_calls[0][2] == 300


def test_valid_cache_hit_skips_limiter_and_network() -> None:
    first_result, _, _, _ = _run(_request(), Responder(_forecast_payload()))
    cache = FakeCache(first_result)
    responder = Responder(_forecast_payload())

    second_result, _, forecast_limiter, climate_limiter = _run(
        _request(),
        responder,
        cache=cache,
    )

    assert second_result == first_result
    assert responder.requests == []
    assert forecast_limiter.calls == climate_limiter.calls == 0


def test_cache_failure_fails_open_without_disclosing_location(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    cache = FakeCache(fail=True)

    result, _, forecast_limiter, _ = _run(
        _request(),
        Responder(_forecast_payload()),
        cache=cache,
    )

    assert result.kind is WeatherDataKind.FORECAST
    assert forecast_limiter.calls == 1
    logged = caplog.text
    assert "35.6762" not in logged
    assert API_KEY_VALUE not in logged
    assert "secret coordinate" not in logged


def test_rate_limit_rejection_and_failure_are_fail_closed() -> None:
    for limiter in (
        FakeLimiter(RateLimitDecision(allowed=False, retry_after_seconds=7)),
        FakeLimiter(error=RuntimeError("redis unavailable")),
    ):
        responder = Responder(_forecast_payload())
        with pytest.raises(ProviderError) as captured:
            _run(_request(), responder, forecast_limiter=limiter)
        expected = (
            ProviderErrorKind.RATE_LIMITED
            if limiter.error is None
            else ProviderErrorKind.UNAVAILABLE
        )
        assert captured.value.kind is expected
        assert responder.requests == []


@pytest.mark.parametrize(
    ("status_code", "expected_kind"),
    [
        (400, ProviderErrorKind.INVALID_REQUEST),
        (401, ProviderErrorKind.AUTHENTICATION),
        (403, ProviderErrorKind.PERMISSION_DENIED),
        (402, ProviderErrorKind.QUOTA_EXHAUSTED),
        (429, ProviderErrorKind.RATE_LIMITED),
        (503, ProviderErrorKind.UNAVAILABLE),
    ],
)
def test_http_failures_map_to_sanitized_error_kinds(
    status_code: int,
    expected_kind: ProviderErrorKind,
) -> None:
    responder = Responder(
        {"error": True, "reason": f"secret {API_KEY_VALUE}"},
        status_code=status_code,
        retry_after="9",
    )

    with pytest.raises(ProviderError) as captured:
        _run(_request(), responder)

    assert captured.value.kind is expected_kind
    assert API_KEY_VALUE not in str(captured.value)
    assert "secret" not in str(captured.value)
    if status_code == 429:
        assert captured.value.retry_after_seconds == 9


def test_timeout_is_bounded_and_sanitized() -> None:
    responder = SlowResponder()

    with pytest.raises(ProviderError) as captured:
        _run(_request(), responder, timeout_seconds=0.01)

    assert captured.value.kind is ProviderErrorKind.TIMEOUT
    assert len(responder.requests) == 1


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.update({"timezone": "UTC"}),
        lambda payload: payload["daily_units"].update({"temperature_2m_min": "°F"}),
        lambda payload: payload["daily"].update({"time": ["2026-08-26", "2026-08-25"]}),
        lambda payload: payload["daily"].update({"temperature_2m_max": [30.0]}),
        lambda payload: payload["daily"].update({"temperature_2m_min": [40.0, 40.0]}),
    ],
)
def test_malformed_or_inconsistent_payload_is_invalid_response(
    mutate: Callable[[dict[str, object]], object],
) -> None:
    payload = _forecast_payload()
    mutate(payload)

    with pytest.raises(ProviderError) as captured:
        _run(_request(), Responder(payload))

    assert captured.value.kind is ProviderErrorKind.INVALID_RESPONSE


def test_redis_cache_round_trip_contains_only_normalized_result() -> None:
    result, _, _, _ = _run(_request(), Responder(_forecast_payload()))
    redis = FakeRedis()
    cache = RedisWeatherCache(redis)
    digest = "a" * 64

    async def exercise() -> WeatherResult | None:
        await cache.set(digest, result, ttl_seconds=1_800)
        return await cache.get(digest)

    restored = asyncio.run(exercise())
    assert restored == result
    key, serialized, ttl = redis.set_calls[0]
    assert key.endswith(digest)
    assert ttl == 1_800
    assert API_KEY_VALUE not in serialized
    assert "generationtime_ms" not in serialized
