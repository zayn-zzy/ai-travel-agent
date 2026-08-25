"""Open-Meteo weather provider implementation."""

from travel_planner.providers.weather.factory import (
    WeatherConfigurationError,
    create_weather_provider,
)
from travel_planner.providers.weather.open_meteo import (
    OPEN_METEO_PROVIDER_ID,
    OpenMeteoWeatherAdapter,
)

__all__ = [
    "OPEN_METEO_PROVIDER_ID",
    "OpenMeteoWeatherAdapter",
    "WeatherConfigurationError",
    "create_weather_provider",
]
