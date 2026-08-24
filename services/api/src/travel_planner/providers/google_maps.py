"""Stable identity shared by Google Maps Platform adapter capabilities."""

from typing import Final

from travel_planner.providers.contracts import Attribution

GOOGLE_MAPS_PROVIDER_ID: Final = "google_maps"
GOOGLE_MAPS_ATTRIBUTION: Final = Attribution(text="Google Maps")

__all__ = ["GOOGLE_MAPS_ATTRIBUTION", "GOOGLE_MAPS_PROVIDER_ID"]
