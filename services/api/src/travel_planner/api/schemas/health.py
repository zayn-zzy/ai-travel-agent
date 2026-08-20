"""Response schemas for process health endpoints."""

from typing import ClassVar, Final, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

ReadinessStatus: TypeAlias = Literal["ready", "not_ready"]
ReadinessChecks: TypeAlias = dict[str, ReadinessStatus]
REQUIRED_READINESS_CHECKS: Final = frozenset({"postgresql", "redis"})


class LivenessResponse(BaseModel):
    """Response returned while the API process is alive."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: Literal["alive"] = "alive"


class ReadinessResponse(BaseModel):
    """Response returned when configured dependencies can serve traffic."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    status: ReadinessStatus = "ready"
    checks: ReadinessChecks = Field(default_factory=dict)
