"""Open-Meteo Commercial forecast and long-range climate adapter."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import TYPE_CHECKING, Annotated
from zoneinfo import ZoneInfo

import anyio
import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, ValidationError

from travel_planner.providers.contracts import (
    Attribution,
    DailyWeather,
    ProviderError,
    ProviderErrorKind,
    ProviderService,
    SourceMetadata,
    WeatherCondition,
    WeatherDataKind,
    WeatherRequest,
    WeatherResult,
    WeatherUnavailableReason,
)
from travel_planner.providers.telemetry import (
    NOOP_PROVIDER_TELEMETRY,
    ProviderCacheOutcome,
    ProviderCallOutcome,
    ProviderOperation,
    ProviderRateLimitOutcome,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from travel_planner.providers.rate_limit import WeightedProviderRateLimiter
    from travel_planner.providers.telemetry import ProviderTelemetry
    from travel_planner.providers.weather.cache import WeatherCache

logger = logging.getLogger(__name__)

OPEN_METEO_PROVIDER_ID = "open_meteo"
_FORECAST_URL = "https://customer-api.open-meteo.com/v1/forecast"
_CLIMATE_URL = "https://customer-api.open-meteo.com/v1/climate"
_FORECAST_SOURCE_URL = HttpUrl("https://open-meteo.com/en/docs")
_CLIMATE_SOURCE_URL = HttpUrl("https://open-meteo.com/en/docs/climate-api")
_OPEN_METEO_ATTRIBUTION_URL = HttpUrl("https://open-meteo.com/")
_CC_BY_4_LICENSE_URL = HttpUrl("https://creativecommons.org/licenses/by/4.0/")
_CMIP6_ATTRIBUTION_URL = HttpUrl("https://www.wcrp-climate.org/wgcm-cmip/wgcm-cmip6")
_MAX_RESPONSE_BYTES = 1024 * 1024
_CLIMATE_LAST_DATE = date(2050, 1, 1)
_CLIMATE_MODEL = "MRI_AGCM3_2_S"
_CACHE_KEY_DOMAIN = b"ai-travel-planner:weather-cache:v1\x00"
_DAYS_PER_BILLED_CALL = 14
_FORECAST_DAILY = (
    "weather_code,temperature_2m_min,temperature_2m_max,"
    "precipitation_probability_max,precipitation_sum,wind_speed_10m_max"
)
_CLIMATE_DAILY = (
    "temperature_2m_min,temperature_2m_max,precipitation_sum,"
    "snowfall_sum,cloud_cover_mean,wind_speed_10m_max"
)


class _WeatherMode(str, Enum):
    FORECAST = "forecast"
    CLIMATE = "climate"


class _SupplierModel(BaseModel):
    """Strict bounded schema for supplier response fields only."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
OptionalValues = Annotated[list[FiniteFloat | None], Field(max_length=31)]


class _ForecastDaily(_SupplierModel):
    time: Annotated[
        list[Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]],
        Field(max_length=31),
    ]
    weather_code: Annotated[list[int | None], Field(max_length=31)]
    temperature_2m_min: OptionalValues
    temperature_2m_max: OptionalValues
    precipitation_probability_max: OptionalValues
    precipitation_sum: OptionalValues
    wind_speed_10m_max: OptionalValues


class _ClimateDaily(_SupplierModel):
    time: Annotated[
        list[Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]],
        Field(max_length=31),
    ]
    temperature_2m_min: OptionalValues
    temperature_2m_max: OptionalValues
    precipitation_sum: OptionalValues
    snowfall_sum: OptionalValues
    cloud_cover_mean: OptionalValues
    wind_speed_10m_max: OptionalValues


class _ForecastPayload(_SupplierModel):
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    daily_units: dict[str, Annotated[str, Field(min_length=1, max_length=32)]]
    daily: _ForecastDaily


class _ClimatePayload(_SupplierModel):
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    daily_units: dict[str, Annotated[str, Field(min_length=1, max_length=32)]]
    daily: _ClimateDaily


class OpenMeteoWeatherAdapter:
    """Return one semantically uniform forecast or climate-estimate window."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        http_client: httpx.AsyncClient,
        cache: WeatherCache,
        forecast_rate_limiter: WeightedProviderRateLimiter,
        climate_rate_limiter: WeightedProviderRateLimiter,
        timeout_seconds: float,
        forecast_horizon_days: int,
        forecast_cache_ttl_seconds: int,
        climate_cache_ttl_seconds: int,
        negative_cache_ttl_seconds: int,
        clock: Callable[[], datetime] | None = None,
        telemetry: ProviderTelemetry | None = None,
    ) -> None:
        raw_key = api_key.get_secret_value()
        if not 8 <= len(raw_key) <= 255 or any(ord(character) < 33 for character in raw_key):
            raise ValueError("Open-Meteo API key has an invalid format")
        if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= 15:
            raise ValueError("weather timeout must be between 0 and 15 seconds")
        if isinstance(forecast_horizon_days, bool) or not 1 <= forecast_horizon_days <= 16:
            raise ValueError("forecast horizon must be between 1 and 16 days")
        _validate_ttl(forecast_cache_ttl_seconds, minimum=30, maximum=86_400)
        _validate_ttl(climate_cache_ttl_seconds, minimum=86_400, maximum=31_536_000)
        _validate_ttl(negative_cache_ttl_seconds, minimum=30, maximum=3_600)
        self._api_key = api_key
        self._http_client = http_client
        self._cache = cache
        self._rate_limiters = {
            _WeatherMode.FORECAST: forecast_rate_limiter,
            _WeatherMode.CLIMATE: climate_rate_limiter,
        }
        self._timeout_seconds = timeout_seconds
        self._forecast_horizon_days = forecast_horizon_days
        self._forecast_cache_ttl_seconds = forecast_cache_ttl_seconds
        self._climate_cache_ttl_seconds = climate_cache_ttl_seconds
        self._negative_cache_ttl_seconds = negative_cache_ttl_seconds
        self._clock = clock if clock is not None else _utc_now
        self._telemetry = telemetry if telemetry is not None else NOOP_PROVIDER_TELEMETRY

    async def get_weather(self, request: WeatherRequest) -> WeatherResult:
        """Resolve the whole local-date window without mixing semantic kinds."""
        now = _require_utc(self._clock())
        mode = self._select_mode(request, now)
        if mode is None:
            self._record_cache(_WeatherMode.CLIMATE, ProviderCacheOutcome.BYPASSED)
            return WeatherResult(
                kind=WeatherDataKind.UNAVAILABLE,
                unavailable_reason=WeatherUnavailableReason.OUTSIDE_SUPPORTED_WINDOW,
            )

        cache_digest = _cache_digest(request, mode, self._api_key)
        cached = await self._read_cache(cache_digest, request, mode, now)
        if cached is not None:
            return cached
        await self._require_rate_limit_capacity(mode, request)
        result = await self._resolve_observed(request, mode)
        await self._write_cache(cache_digest, result, mode)
        return result

    def _select_mode(self, request: WeatherRequest, now: datetime) -> _WeatherMode | None:
        local_today = now.astimezone(ZoneInfo(request.timezone)).date()
        if request.start_date < local_today:
            return None
        forecast_last_date = local_today + timedelta(days=self._forecast_horizon_days - 1)
        if request.end_date <= forecast_last_date:
            return _WeatherMode.FORECAST
        if request.end_date <= _CLIMATE_LAST_DATE:
            return _WeatherMode.CLIMATE
        return None

    async def _read_cache(
        self,
        cache_digest: str,
        request: WeatherRequest,
        mode: _WeatherMode,
        now: datetime,
    ) -> WeatherResult | None:
        try:
            cached = await self._cache.get(cache_digest)
        except Exception as error:
            self._record_cache(mode, ProviderCacheOutcome.ERROR)
            _log_cache_failure("read", error)
            return None
        if cached is None:
            self._record_cache(mode, ProviderCacheOutcome.MISS)
            return None
        if not _valid_cached_result(cached, request, mode, now):
            self._record_cache(mode, ProviderCacheOutcome.STALE)
            try:
                await self._cache.delete(cache_digest)
            except Exception as error:
                _log_cache_failure("delete", error)
            return None
        self._record_cache(mode, ProviderCacheOutcome.HIT)
        return cached

    async def _write_cache(
        self,
        cache_digest: str,
        result: WeatherResult,
        mode: _WeatherMode,
    ) -> None:
        ttl_seconds = self._ttl_for_result(result, mode)
        try:
            await self._cache.set(cache_digest, result, ttl_seconds=ttl_seconds)
        except Exception as error:
            self._record_cache(mode, ProviderCacheOutcome.ERROR)
            _log_cache_failure("write", error)
            return
        self._record_cache(mode, ProviderCacheOutcome.WRITE_SUCCESS)

    def _ttl_for_result(self, result: WeatherResult, mode: _WeatherMode) -> int:
        if result.kind is WeatherDataKind.UNAVAILABLE:
            return self._negative_cache_ttl_seconds
        if mode is _WeatherMode.FORECAST:
            return self._forecast_cache_ttl_seconds
        return self._climate_cache_ttl_seconds

    async def _require_rate_limit_capacity(
        self,
        mode: _WeatherMode,
        request: WeatherRequest,
    ) -> None:
        operation = _operation(mode)
        day_count = (request.end_date - request.start_date).days + 1
        billable_calls = (day_count + _DAYS_PER_BILLED_CALL - 1) // _DAYS_PER_BILLED_CALL
        try:
            decision = await self._rate_limiters[mode].acquire(cost=billable_calls)
        except Exception:
            self._record_rate_limit(operation, ProviderRateLimitOutcome.ERROR)
            raise _provider_error(operation, ProviderErrorKind.UNAVAILABLE) from None
        if not decision.allowed:
            self._record_rate_limit(operation, ProviderRateLimitOutcome.REJECTED)
            raise _provider_error(
                operation,
                ProviderErrorKind.RATE_LIMITED,
                retry_after_seconds=decision.retry_after_seconds,
            )
        self._record_rate_limit(operation, ProviderRateLimitOutcome.ALLOWED)

    async def _resolve_observed(
        self,
        request: WeatherRequest,
        mode: _WeatherMode,
    ) -> WeatherResult:
        operation = _operation(mode)
        started_at = time.monotonic()
        try:
            payload = await self._fetch(request, mode, operation)
            retrieved_at = _require_utc(self._clock())
            result = self._normalize(payload, request, mode, retrieved_at)
        except ProviderError as error:
            self._record_call(
                operation,
                ProviderCallOutcome(error.kind.value),
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        except Exception:
            self._record_call(
                operation,
                ProviderCallOutcome.INTERNAL_ERROR,
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        self._record_call(
            operation,
            ProviderCallOutcome.SUCCESS,
            duration_seconds=max(0.0, time.monotonic() - started_at),
        )
        return result

    async def _fetch(
        self,
        request: WeatherRequest,
        mode: _WeatherMode,
        operation: ProviderOperation,
    ) -> object:
        url = _FORECAST_URL if mode is _WeatherMode.FORECAST else _CLIMATE_URL
        params = _request_parameters(request, mode, self._api_key)
        try:
            with anyio.fail_after(self._timeout_seconds):
                async with self._http_client.stream(
                    "GET",
                    url,
                    params=params,
                    headers={"Accept": "application/json"},
                    timeout=httpx.Timeout(self._timeout_seconds),
                ) as response:
                    if response.status_code >= 300:
                        raise _http_error(response, operation)
                    content_type = response.headers.get("content-type", "")
                    if not content_type.casefold().startswith("application/json"):
                        raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > _MAX_RESPONSE_BYTES:
                            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE)
        except ProviderError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise _provider_error(operation, ProviderErrorKind.TIMEOUT) from None
        except httpx.HTTPError:
            raise _provider_error(operation, ProviderErrorKind.UNAVAILABLE) from None
        try:
            return json.loads(bytes(body))
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE) from None

    def _normalize(
        self,
        payload: object,
        request: WeatherRequest,
        mode: _WeatherMode,
        retrieved_at: datetime,
    ) -> WeatherResult:
        operation = _operation(mode)
        try:
            if mode is _WeatherMode.FORECAST:
                forecast_response = _ForecastPayload.model_validate(payload)
                _validate_forecast_units(forecast_response.daily_units)
                days = _forecast_days(forecast_response, request)
                response_timezone = forecast_response.timezone
            else:
                climate_response = _ClimatePayload.model_validate(payload)
                _validate_climate_units(climate_response.daily_units)
                days = _climate_days(climate_response, request)
                response_timezone = climate_response.timezone
            if response_timezone != request.timezone:
                raise ValueError("weather timezone mismatch")
        except (TypeError, ValidationError, ValueError):
            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE) from None

        if days is None:
            return WeatherResult(
                kind=WeatherDataKind.UNAVAILABLE,
                source=_source_metadata(
                    mode,
                    retrieved_at,
                    ttl_seconds=self._negative_cache_ttl_seconds,
                ),
                unavailable_reason=WeatherUnavailableReason.NO_COVERAGE,
            )
        return WeatherResult(
            kind=(
                WeatherDataKind.FORECAST
                if mode is _WeatherMode.FORECAST
                else WeatherDataKind.CLIMATE_NORMAL
            ),
            days=days,
            source=_source_metadata(
                mode,
                retrieved_at,
                ttl_seconds=(
                    self._forecast_cache_ttl_seconds
                    if mode is _WeatherMode.FORECAST
                    else self._climate_cache_ttl_seconds
                ),
            ),
        )

    def _record_call(
        self,
        operation: ProviderOperation,
        outcome: ProviderCallOutcome,
        *,
        duration_seconds: float,
    ) -> None:
        try:
            self._telemetry.record_provider_call(
                service=ProviderService.WEATHER,
                operation=operation,
                outcome=outcome,
                duration_seconds=duration_seconds,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_cache(self, mode: _WeatherMode, outcome: ProviderCacheOutcome) -> None:
        try:
            self._telemetry.record_provider_cache(
                service=ProviderService.WEATHER,
                operation=_operation(mode),
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_rate_limit(
        self,
        operation: ProviderOperation,
        outcome: ProviderRateLimitOutcome,
    ) -> None:
        try:
            self._telemetry.record_provider_rate_limit(
                service=ProviderService.WEATHER,
                operation=operation,
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)


def _request_parameters(
    request: WeatherRequest,
    mode: _WeatherMode,
    api_key: SecretStr,
) -> dict[str, str]:
    params = {
        "latitude": str(request.location.latitude),
        "longitude": str(request.location.longitude),
        "start_date": request.start_date.isoformat(),
        "end_date": request.end_date.isoformat(),
        "timezone": request.timezone,
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
        "timeformat": "iso8601",
        "apikey": api_key.get_secret_value(),
        "daily": _FORECAST_DAILY if mode is _WeatherMode.FORECAST else _CLIMATE_DAILY,
    }
    if mode is _WeatherMode.CLIMATE:
        params["models"] = _CLIMATE_MODEL
    return params


def _forecast_days(
    response: _ForecastPayload,
    request: WeatherRequest,
) -> tuple[DailyWeather, ...] | None:
    daily = response.daily
    local_dates = _parse_dates(daily.time)
    arrays: tuple[Sequence[object], ...] = (
        daily.weather_code,
        daily.temperature_2m_min,
        daily.temperature_2m_max,
        daily.precipitation_probability_max,
        daily.precipitation_sum,
        daily.wind_speed_10m_max,
    )
    if not daily.time:
        if any(values for values in arrays):
            raise ValueError("weather arrays disagree")
        return None
    _require_complete_dates(local_dates, request)
    _require_parallel_arrays(local_dates, arrays)
    if any(
        value is None
        for values in (
            daily.temperature_2m_min,
            daily.temperature_2m_max,
            daily.weather_code,
        )
        for value in values
    ):
        return None
    return tuple(
        DailyWeather(
            local_date=local_date,
            condition=_wmo_condition(_required_int(daily.weather_code[index])),
            temperature_min_celsius=_required_float(daily.temperature_2m_min[index]),
            temperature_max_celsius=_required_float(daily.temperature_2m_max[index]),
            precipitation_probability_percent=daily.precipitation_probability_max[index],
            precipitation_millimeters=daily.precipitation_sum[index],
            wind_speed_kph=daily.wind_speed_10m_max[index],
        )
        for index, local_date in enumerate(local_dates)
    )


def _climate_days(
    response: _ClimatePayload,
    request: WeatherRequest,
) -> tuple[DailyWeather, ...] | None:
    daily = response.daily
    local_dates = _parse_dates(daily.time)
    arrays: tuple[Sequence[object], ...] = (
        daily.temperature_2m_min,
        daily.temperature_2m_max,
        daily.precipitation_sum,
        daily.snowfall_sum,
        daily.cloud_cover_mean,
        daily.wind_speed_10m_max,
    )
    if not daily.time:
        if any(values for values in arrays):
            raise ValueError("weather arrays disagree")
        return None
    _require_complete_dates(local_dates, request)
    _require_parallel_arrays(local_dates, arrays)
    if any(
        value is None
        for values in (daily.temperature_2m_min, daily.temperature_2m_max)
        for value in values
    ):
        return None
    return tuple(
        DailyWeather(
            local_date=local_date,
            condition=_climate_condition(
                snowfall=daily.snowfall_sum[index],
                precipitation=daily.precipitation_sum[index],
                cloud_cover=daily.cloud_cover_mean[index],
            ),
            temperature_min_celsius=_required_float(daily.temperature_2m_min[index]),
            temperature_max_celsius=_required_float(daily.temperature_2m_max[index]),
            precipitation_millimeters=daily.precipitation_sum[index],
            wind_speed_kph=daily.wind_speed_10m_max[index],
        )
        for index, local_date in enumerate(local_dates)
    )


def _require_complete_dates(values: list[date], request: WeatherRequest) -> None:
    expected = [
        request.start_date + timedelta(days=offset)
        for offset in range((request.end_date - request.start_date).days + 1)
    ]
    if values != expected:
        raise ValueError("weather dates are incomplete or unordered")


def _parse_dates(values: list[str]) -> list[date]:
    try:
        return [date.fromisoformat(value) for value in values]
    except ValueError:
        raise ValueError("weather dates are invalid") from None


def _require_parallel_arrays(
    dates: list[date],
    arrays: tuple[Sequence[object], ...],
) -> None:
    if any(len(values) != len(dates) for values in arrays):
        raise ValueError("weather arrays have inconsistent lengths")


def _wmo_condition(code: int) -> WeatherCondition:
    if code == 0:
        return WeatherCondition.CLEAR
    if code in {1, 2}:
        return WeatherCondition.PARTLY_CLOUDY
    if code == 3:
        return WeatherCondition.CLOUDY
    if code in {45, 48}:
        return WeatherCondition.FOG
    if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}:
        return WeatherCondition.RAIN
    if code in {71, 73, 75, 77, 85, 86}:
        return WeatherCondition.SNOW
    if code in {95, 96, 99}:
        return WeatherCondition.THUNDERSTORM
    return WeatherCondition.UNKNOWN


def _climate_condition(
    *,
    snowfall: float | None,
    precipitation: float | None,
    cloud_cover: float | None,
) -> WeatherCondition:
    if snowfall is not None and snowfall > 0:
        return WeatherCondition.SNOW
    if precipitation is not None and precipitation > 0.1:
        return WeatherCondition.RAIN
    if cloud_cover is None:
        return WeatherCondition.UNKNOWN
    if cloud_cover >= 80:
        return WeatherCondition.CLOUDY
    if cloud_cover >= 20:
        return WeatherCondition.PARTLY_CLOUDY
    return WeatherCondition.CLEAR


def _validate_forecast_units(units: dict[str, str]) -> None:
    _require_units(
        units,
        {
            "weather_code": "wmo code",
            "temperature_2m_min": "°C",
            "temperature_2m_max": "°C",
            "precipitation_probability_max": "%",
            "precipitation_sum": "mm",
            "wind_speed_10m_max": "km/h",
        },
    )


def _validate_climate_units(units: dict[str, str]) -> None:
    _require_units(
        units,
        {
            "temperature_2m_min": "°C",
            "temperature_2m_max": "°C",
            "precipitation_sum": "mm",
            "snowfall_sum": "cm",
            "cloud_cover_mean": "%",
            "wind_speed_10m_max": "km/h",
        },
    )


def _require_units(actual: dict[str, str], expected: dict[str, str]) -> None:
    if any(actual.get(name) != unit for name, unit in expected.items()):
        raise ValueError("weather units are invalid")


def _source_metadata(
    mode: _WeatherMode,
    retrieved_at: datetime,
    *,
    ttl_seconds: int,
) -> SourceMetadata:
    attributions = [
        Attribution(
            text="Weather data by Open-Meteo.com; normalized by AI Travel Planner",
            url=_OPEN_METEO_ATTRIBUTION_URL,
        ),
        Attribution(
            text="Licensed under Creative Commons Attribution 4.0 International",
            url=_CC_BY_4_LICENSE_URL,
        ),
    ]
    if mode is _WeatherMode.CLIMATE:
        attributions.append(
            Attribution(
                text="Climate projection data from the CMIP6 programme",
                url=_CMIP6_ATTRIBUTION_URL,
            )
        )
    return SourceMetadata(
        provider_id=OPEN_METEO_PROVIDER_ID,
        retrieved_at=retrieved_at,
        expires_at=retrieved_at + timedelta(seconds=ttl_seconds),
        source_url=_FORECAST_SOURCE_URL if mode is _WeatherMode.FORECAST else _CLIMATE_SOURCE_URL,
        attributions=tuple(attributions),
    )


def _valid_cached_result(
    result: WeatherResult,
    request: WeatherRequest,
    mode: _WeatherMode,
    now: datetime,
) -> bool:
    source = result.source
    if source is None or source.provider_id != OPEN_METEO_PROVIDER_ID or source.expires_at <= now:
        return False
    expected_kind = (
        WeatherDataKind.FORECAST
        if mode is _WeatherMode.FORECAST
        else WeatherDataKind.CLIMATE_NORMAL
    )
    if result.kind is WeatherDataKind.UNAVAILABLE:
        return result.unavailable_reason is WeatherUnavailableReason.NO_COVERAGE
    if result.kind is not expected_kind:
        return False
    return [day.local_date for day in result.days] == [
        request.start_date + timedelta(days=offset)
        for offset in range((request.end_date - request.start_date).days + 1)
    ]


def _cache_digest(request: WeatherRequest, mode: _WeatherMode, api_key: SecretStr) -> str:
    canonical = json.dumps(
        {"mode": mode.value, "request": request.model_dump(mode="json")},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hmac.new(
        api_key.get_secret_value().encode("utf-8"),
        _CACHE_KEY_DOMAIN + canonical,
        hashlib.sha256,
    ).hexdigest()


def _operation(mode: _WeatherMode) -> ProviderOperation:
    if mode is _WeatherMode.FORECAST:
        return ProviderOperation.GET_WEATHER_FORECAST
    return ProviderOperation.GET_WEATHER_CLIMATE


def _http_error(response: httpx.Response, operation: ProviderOperation) -> ProviderError:
    status = response.status_code
    retry_after = _retry_after_seconds(response.headers.get("retry-after"))
    if status in {400, 422}:
        kind = ProviderErrorKind.INVALID_REQUEST
    elif status == 401:
        kind = ProviderErrorKind.AUTHENTICATION
    elif status == 403:
        kind = ProviderErrorKind.PERMISSION_DENIED
    elif status == 402:
        kind = ProviderErrorKind.QUOTA_EXHAUSTED
    elif status == 429:
        kind = ProviderErrorKind.RATE_LIMITED
    else:
        kind = ProviderErrorKind.UNAVAILABLE
    return _provider_error(
        operation,
        kind,
        retry_after_seconds=retry_after if kind is ProviderErrorKind.RATE_LIMITED else None,
    )


def _retry_after_seconds(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if 1 <= parsed <= 86_400 else None


def _provider_error(
    operation: ProviderOperation,
    kind: ProviderErrorKind,
    *,
    retry_after_seconds: int | None = None,
) -> ProviderError:
    return ProviderError(
        service=ProviderService.WEATHER,
        operation=operation.value,
        kind=kind,
        retry_after_seconds=retry_after_seconds,
    )


def _validate_ttl(value: int, *, minimum: int, maximum: int) -> None:
    if isinstance(value, bool) or not minimum <= value <= maximum:
        raise ValueError("weather cache TTL is outside the supported range")


def _required_float(value: float | None) -> float:
    if value is None:
        raise ValueError("required weather value is absent")
    return value


def _required_int(value: int | None) -> int:
    if value is None:
        raise ValueError("required weather value is absent")
    return value


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("weather clock must return an aware UTC datetime")
    return value


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _log_cache_failure(action: str, error: Exception) -> None:
    logger.warning(
        "weather cache operation failed",
        extra={
            "error_code": "provider_cache_unavailable",
            "error_type": type(error).__name__,
            "cache_action": action,
        },
    )


def _log_telemetry_failure(error: Exception) -> None:
    logger.warning(
        "provider telemetry recording failed",
        extra={"error_code": "provider_telemetry_unavailable", "error_type": type(error).__name__},
    )


__all__ = ["OPEN_METEO_PROVIDER_ID", "OpenMeteoWeatherAdapter"]
