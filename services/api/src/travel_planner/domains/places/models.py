"""Provider-neutral values returned by the canonical place catalog."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from uuid import UUID


@dataclass(frozen=True, slots=True, kw_only=True)
class GeoCoordinate:
    """One validated WGS84 point without an external SDK type."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if isinstance(self.latitude, bool) or not math.isfinite(self.latitude):
            raise ValueError("latitude must be finite")
        if isinstance(self.longitude, bool) or not math.isfinite(self.longitude):
            raise ValueError("longitude must be finite")
        if not -90 <= self.latitude <= 90:
            raise ValueError("latitude must be between -90 and 90")
        if not -180 <= self.longitude <= 180:
            raise ValueError("longitude must be between -180 and 180")


@dataclass(frozen=True, slots=True, kw_only=True)
class NearbyPlace:
    """A canonical place paired with its measured spheroidal distance."""

    MAX_DISTANCE_METERS: ClassVar[float] = 50_000.0

    place_id: UUID
    canonical_name: str
    coordinate: GeoCoordinate
    distance_meters: float

    def __post_init__(self) -> None:
        if not self.canonical_name.strip():
            raise ValueError("canonical place name cannot be blank")
        if (
            not math.isfinite(self.distance_meters)
            or not 0 <= self.distance_meters <= self.MAX_DISTANCE_METERS
        ):
            raise ValueError("nearby distance must be between 0 and 50000 meters")


__all__ = ["GeoCoordinate", "NearbyPlace"]
