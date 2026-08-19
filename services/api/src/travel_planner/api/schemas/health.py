"""Response schemas for process health endpoints."""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field


class LivenessResponse(BaseModel):
    """Response returned while the API process is alive."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: Literal["alive"] = "alive"


class ReadinessResponse(BaseModel):
    """Response returned when configured dependencies can serve traffic."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: Literal["ready"] = "ready"
    checks: dict[str, Literal["ready"]] = Field(default_factory=dict)
