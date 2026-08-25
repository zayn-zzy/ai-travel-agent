"""Model abstraction, strict tool registration, privacy, and execution budgets."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Generic, Protocol, TypeVar

from pydantic import Field, SecretStr, ValidationError, field_validator

from travel_planner.agents.schemas import (
    AgentRunAudit,
    AgentSchema,
    AgentStage,
    SecurityFlag,
    StageAudit,
)

OutputT = TypeVar("OutputT", bound=AgentSchema)
ToolResultT = TypeVar("ToolResultT")
FakeOutputT = TypeVar("FakeOutputT", bound=AgentSchema, covariant=True)

_EMAIL_PATTERN = re.compile(r"(?i)\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b")
_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?\d[\d ()-]{7,}\d)(?!\d)")
_SECRET_PATTERN = re.compile(
    r"(?i)\b(?:api[_ -]?key|access[_ -]?token|password|secret)\s*[:=]\s*\S+"
)
_PROMPT_INJECTION_PATTERN = re.compile(
    r"(?i)(?:ignore|disregard|override|forget).{0,32}(?:instruction|prompt|system)|"
    r"(?:system|developer)\s*(?:message|prompt)|"
    r"(?:忽略|无视|覆盖).{0,16}(?:指令|提示词|系统消息)|"
    r"<\s*/?\s*(?:system|assistant|developer)\b"
)
_CONTROL_PATTERN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class AgentRuntimeConfig(AgentSchema):
    """Bounded runtime values mapped one-for-one from application settings."""

    agent_model: str = Field(min_length=1, max_length=100)
    agent_max_turns: int = Field(strict=True, ge=1, le=20)
    agent_max_total_tokens: int = Field(strict=True, ge=1, le=10_000_000)
    agent_max_output_tokens_per_call: int = Field(strict=True, ge=1, le=1_000_000)
    agent_max_cost_microusd: int = Field(strict=True, ge=0, le=1_000_000_000)
    agent_input_cost_microusd_per_million_tokens: int = Field(
        strict=True,
        ge=0,
        le=1_000_000_000,
    )
    agent_output_cost_microusd_per_million_tokens: int = Field(
        strict=True,
        ge=0,
        le=1_000_000_000,
    )
    agent_max_tool_calls: int = Field(strict=True, ge=1, le=100)
    agent_tool_timeout_seconds: float = Field(strict=True, gt=0, le=120)
    agent_wall_clock_timeout_seconds: float = Field(strict=True, gt=0, le=1_800)
    agent_provider_max_attempts: int = Field(strict=True, ge=1, le=5)
    agent_critic_repair_attempts: int = Field(strict=True, ge=0, le=5)
    agent_sdk_tracing_enabled: bool = False

    @field_validator("agent_tool_timeout_seconds", "agent_wall_clock_timeout_seconds")
    @classmethod
    def finite_timeout(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("timeouts must be finite")
        return value


class SensitiveTextPolicy:
    """Minimize unnecessary PII and mark prompt-injection-like text as untrusted."""

    __slots__ = ()

    def sanitize(self, value: str | None) -> tuple[str | None, tuple[SecurityFlag, ...]]:
        """Return model-usable text and stable flags without retaining the original."""
        if value is None:
            return None, ()
        flags: set[SecurityFlag] = set()
        sanitized = _CONTROL_PATTERN.sub(" ", value)
        if sanitized != value:
            flags.add(SecurityFlag.CONTROL_CHARACTERS_REMOVED)
        redacted = _EMAIL_PATTERN.sub("[redacted-email]", sanitized)
        redacted = _PHONE_PATTERN.sub("[redacted-phone]", redacted)
        redacted = _SECRET_PATTERN.sub("[redacted-secret]", redacted)
        if redacted != sanitized:
            flags.add(SecurityFlag.SENSITIVE_TEXT_REDACTED)
        if _PROMPT_INJECTION_PATTERN.search(redacted):
            flags.add(SecurityFlag.PROMPT_INJECTION)
        ordered = tuple(flag for flag in SecurityFlag if flag in flags)
        return redacted, ordered


def canonical_input_hash(value: AgentSchema) -> str:
    """Hash a canonical authoritative snapshot without logging its contents."""
    encoded = json.dumps(
        value.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """Normalized model usage independent of a particular SDK."""

    input_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self) -> None:
        if type(self.input_tokens) is not int or self.input_tokens < 0:
            raise ValueError("input_tokens must be a non-negative integer")
        if type(self.output_tokens) is not int or self.output_tokens < 0:
            raise ValueError("output_tokens must be a non-negative integer")

    @property
    def total_tokens(self) -> int:
        """Return input plus output usage."""
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class ModelRunResult(Generic[OutputT]):
    """Validated structured output with normalized usage."""

    output: OutputT
    usage: ModelUsage


ToolHandler = Callable[[AgentSchema], Awaitable[AgentSchema]]


@dataclass(frozen=True, slots=True)
class AgentTool:
    """Strict input/output tool definition suitable for SDK registration."""

    name: str
    description: str
    input_type: type[AgentSchema]
    output_type: type[AgentSchema]
    handler: ToolHandler
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", self.name) is None:
            raise ValueError("tool name must be bounded snake_case")
        if not self.description or len(self.description) > 500:
            raise ValueError("tool description must contain 1 to 500 characters")
        if not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 120:
            raise ValueError("tool timeout must be finite and between 0 and 120 seconds")
        _require_strict_schema(self.input_type)
        _require_strict_schema(self.output_type)

    async def invoke_json(self, arguments: str) -> str:
        """Validate both sides of a tool call and return canonical JSON."""
        try:
            parsed = self.input_type.model_validate_json(arguments)
        except ValidationError:
            raise AgentToolError(self.name, "invalid_input") from None
        try:
            returned = await asyncio.wait_for(
                self.handler(parsed),
                timeout=self.timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except (TimeoutError, asyncio.TimeoutError):
            raise AgentToolError(self.name, "timeout") from None
        except Exception:
            raise AgentToolError(self.name, "failed") from None
        try:
            output = self.output_type.model_validate(returned, strict=True)
        except ValidationError:
            raise AgentToolError(self.name, "invalid_output") from None
        return output.model_dump_json()


class AgentToolError(RuntimeError):
    """Sanitized tool handler failure that never exposes arguments or provider text."""

    def __init__(self, tool_name: str, kind: str) -> None:
        super().__init__(f"agent tool {tool_name} {kind}")
        self.tool_name = tool_name
        self.kind = kind


def _require_strict_schema(schema_type: type[AgentSchema]) -> None:
    config = schema_type.model_config
    if config.get("extra") != "forbid" or not config.get("frozen") or not config.get("strict"):
        raise ValueError("agent tool schemas must be strict, frozen, and extra=forbid")


@dataclass(frozen=True, slots=True)
class ModelRunRequest(Generic[OutputT]):
    """One structured Agent invocation; raw prompts never enter persisted audit data."""

    stage: AgentStage
    instructions: str
    input_json: str
    input_hash: str
    output_type: type[OutputT]
    tools: tuple[AgentTool, ...] = ()

    def __post_init__(self) -> None:
        if not self.instructions or len(self.instructions) > 8_000:
            raise ValueError("instructions must contain 1 to 8000 characters")
        if not self.input_json or len(self.input_json) > 200_000:
            raise ValueError("model input must contain 1 to 200000 characters")
        if re.fullmatch(r"[a-f0-9]{64}", self.input_hash) is None:
            raise ValueError("input_hash must be a SHA-256 hex digest")
        _require_strict_schema(self.output_type)
        tool_names = [tool.name for tool in self.tools]
        if len(set(tool_names)) != len(tool_names):
            raise ValueError("registered tool names must be unique")


class ModelRunner(Protocol):
    """Structural model port used by all workflow stages."""

    async def run(self, request: ModelRunRequest[OutputT]) -> ModelRunResult[OutputT]:
        """Return one schema-validated output and normalized usage."""
        ...


class ModelUnavailableError(RuntimeError):
    """Sanitized operational failure from the configured model provider."""

    code = "model_unavailable"

    def __init__(self) -> None:
        super().__init__(self.code)


class InvalidModelOutputError(ValueError):
    """Sanitized failure for bounded-turn or invalid model behavior."""

    code = "invalid_model_output"

    def __init__(self) -> None:
        super().__init__(self.code)


class AgentBudgetKind(str):
    """String constants used to avoid leaking runtime/provider exceptions."""

    TOKENS = "tokens"
    OUTPUT_TOKENS = "output_tokens"
    COST = "cost"
    TOOL_CALLS = "tool_calls"
    WALL_CLOCK = "wall_clock"


class AgentBudgetExceeded(RuntimeError):
    """Raised when a bounded model/tool resource would be exceeded."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"agent execution budget exceeded: {kind}")
        self.kind = kind


@dataclass(slots=True)
class _MutableStageAudit:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_microusd: int = 0
    tool_calls: int = 0
    elapsed_seconds: float = 0.0


class ExecutionBudget:
    """Per-run wall-clock, model-token, cost, and tool-call admission control."""

    def __init__(
        self,
        config: AgentRuntimeConfig,
        *,
        input_hash: str,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.input_hash = input_hash
        self._monotonic = monotonic
        self._started_at = monotonic()
        self._stages: dict[AgentStage, _MutableStageAudit] = {}
        self._repair_attempts = 0

    @property
    def elapsed_seconds(self) -> float:
        """Return non-negative monotonic elapsed time."""
        return max(0.0, self._monotonic() - self._started_at)

    @property
    def remaining_seconds(self) -> float:
        """Return remaining run time without going negative."""
        return max(0.0, self.config.agent_wall_clock_timeout_seconds - self.elapsed_seconds)

    @property
    def repair_attempts(self) -> int:
        """Return the number of repair model calls admitted so far."""
        return self._repair_attempts

    def record_repair_attempt(self) -> None:
        """Record one bounded repair iteration."""
        if self._repair_attempts >= self.config.agent_critic_repair_attempts:
            raise AgentBudgetExceeded(AgentBudgetKind.TOOL_CALLS)
        self._repair_attempts += 1

    async def run_model(
        self,
        runner: ModelRunner,
        request: ModelRunRequest[OutputT],
    ) -> OutputT:
        """Run one model call and reject its result if any configured cap is exceeded."""
        remaining = self._admit_wall_clock()
        started_at = self._monotonic()
        try:
            result = await asyncio.wait_for(runner.run(request), timeout=remaining)
        except (TimeoutError, asyncio.TimeoutError):
            raise AgentBudgetExceeded(AgentBudgetKind.WALL_CLOCK) from None
        elapsed = max(0.0, self._monotonic() - started_at)
        cost = self._usage_cost(result.usage)
        stage = self._stage(request.stage)
        stage.model_calls += 1
        stage.input_tokens += result.usage.input_tokens
        stage.output_tokens += result.usage.output_tokens
        stage.cost_microusd += cost
        stage.elapsed_seconds += elapsed
        self._enforce_usage(result.usage)
        self._admit_wall_clock()
        return result.output

    async def run_tool(
        self,
        stage: AgentStage,
        operation: Callable[[], Awaitable[ToolResultT]],
    ) -> ToolResultT:
        """Admit and time one provider/tool attempt with a per-call timeout."""
        total_tool_calls = sum(item.tool_calls for item in self._stages.values())
        if total_tool_calls >= self.config.agent_max_tool_calls:
            raise AgentBudgetExceeded(AgentBudgetKind.TOOL_CALLS)
        remaining = self._admit_wall_clock()
        timeout_seconds = min(self.config.agent_tool_timeout_seconds, remaining)
        stage_audit = self._stage(stage)
        stage_audit.tool_calls += 1
        started_at = self._monotonic()
        try:
            return await asyncio.wait_for(operation(), timeout=timeout_seconds)
        except (TimeoutError, asyncio.TimeoutError):
            raise TimeoutError from None
        finally:
            stage_audit.elapsed_seconds += max(0.0, self._monotonic() - started_at)

    def audit(self) -> AgentRunAudit:
        """Build a frozen audit containing only bounded metadata."""
        stages = tuple(
            StageAudit(
                stage=stage,
                model_calls=value.model_calls,
                input_tokens=value.input_tokens,
                output_tokens=value.output_tokens,
                cost_microusd=value.cost_microusd,
                tool_calls=value.tool_calls,
                elapsed_milliseconds=max(0, round(value.elapsed_seconds * 1_000)),
            )
            for stage, value in self._stages.items()
        )
        return AgentRunAudit(
            input_hash=self.input_hash,
            model=self.config.agent_model,
            stages=stages,
            total_input_tokens=sum(stage.input_tokens for stage in stages),
            total_output_tokens=sum(stage.output_tokens for stage in stages),
            total_cost_microusd=sum(stage.cost_microusd for stage in stages),
            total_tool_calls=sum(stage.tool_calls for stage in stages),
            wall_clock_milliseconds=max(0, round(self.elapsed_seconds * 1_000)),
            repair_attempts=self._repair_attempts,
        )

    def _stage(self, stage: AgentStage) -> _MutableStageAudit:
        return self._stages.setdefault(stage, _MutableStageAudit())

    def _admit_wall_clock(self) -> float:
        remaining = self.remaining_seconds
        if remaining <= 0:
            raise AgentBudgetExceeded(AgentBudgetKind.WALL_CLOCK)
        return remaining

    def _usage_cost(self, usage: ModelUsage) -> int:
        input_cost = _ceil_token_cost(
            usage.input_tokens,
            self.config.agent_input_cost_microusd_per_million_tokens,
        )
        output_cost = _ceil_token_cost(
            usage.output_tokens,
            self.config.agent_output_cost_microusd_per_million_tokens,
        )
        return input_cost + output_cost

    def _enforce_usage(self, latest: ModelUsage) -> None:
        if latest.output_tokens > self.config.agent_max_output_tokens_per_call:
            raise AgentBudgetExceeded(AgentBudgetKind.OUTPUT_TOKENS)
        total_tokens = sum(
            stage.input_tokens + stage.output_tokens for stage in self._stages.values()
        )
        if total_tokens > self.config.agent_max_total_tokens:
            raise AgentBudgetExceeded(AgentBudgetKind.TOKENS)
        total_cost = sum(stage.cost_microusd for stage in self._stages.values())
        if total_cost > self.config.agent_max_cost_microusd:
            raise AgentBudgetExceeded(AgentBudgetKind.COST)


def _ceil_token_cost(tokens: int, rate_per_million: int) -> int:
    if tokens == 0 or rate_per_million == 0:
        return 0
    return (tokens * rate_per_million + 999_999) // 1_000_000


class OpenAIAgentsSDKRunner:
    """Delayed-import adapter for OpenAI Agents SDK structured runs."""

    def __init__(self, config: AgentRuntimeConfig, *, api_key: SecretStr | None = None) -> None:
        self._config = config
        self._api_key = api_key

    async def run(self, request: ModelRunRequest[OutputT]) -> ModelRunResult[OutputT]:
        """Execute with strict output, bounded turns, and sensitive trace data disabled."""
        try:
            sdk = import_module("agents")
            openai_sdk = import_module("openai")
        except ModuleNotFoundError as exc:  # pragma: no cover - dependency installed in app image
            raise RuntimeError("openai-agents is not installed") from exc

        sdk_tools = [self._sdk_tool(sdk, tool) for tool in request.tools]
        model_settings = sdk.ModelSettings(
            max_tokens=self._config.agent_max_output_tokens_per_call,
            include_usage=True,
        )
        agent = sdk.Agent(
            name=request.stage.value,
            instructions=request.instructions,
            model=self._config.agent_model,
            model_settings=model_settings,
            output_type=request.output_type,
            tools=sdk_tools,
        )
        run_config_values: dict[str, object] = {
            "tracing_disabled": not self._config.agent_sdk_tracing_enabled,
            "trace_include_sensitive_data": False,
            "workflow_name": "travel_planning",
            "trace_metadata": {
                "stage": request.stage.value,
                "input_hash": request.input_hash,
            },
        }
        if self._api_key is not None:
            run_config_values["model_provider"] = sdk.OpenAIProvider(
                api_key=self._api_key.get_secret_value()
            )
        run_config = sdk.RunConfig(**run_config_values)
        try:
            result = await sdk.Runner.run(
                agent,
                request.input_json,
                max_turns=self._config.agent_max_turns,
                run_config=run_config,
            )
        except asyncio.CancelledError:
            raise
        except (sdk.MaxTurnsExceeded, sdk.ModelBehaviorError):
            raise InvalidModelOutputError from None
        except sdk.AgentsException:
            raise ModelUnavailableError from None
        except (openai_sdk.APIError, TimeoutError, ConnectionError):
            raise ModelUnavailableError from None
        try:
            raw_output = result.final_output
            if isinstance(raw_output, request.output_type):
                output = raw_output
            elif isinstance(raw_output, str):
                output = request.output_type.model_validate_json(raw_output)
            else:
                output = request.output_type.model_validate(raw_output, strict=True)
            raw_usage = result.context_wrapper.usage
            usage = ModelUsage(
                input_tokens=int(raw_usage.input_tokens),
                output_tokens=int(raw_usage.output_tokens),
            )
        except (AttributeError, TypeError, ValueError, ValidationError):
            raise InvalidModelOutputError from None
        return ModelRunResult(output=output, usage=usage)

    def _sdk_tool(self, sdk: Any, tool: AgentTool) -> Any:
        async def invoke(_context: object, arguments: str) -> str:
            return await tool.invoke_json(arguments)

        return sdk.FunctionTool(
            name=tool.name,
            description=tool.description,
            params_json_schema=tool.input_type.model_json_schema(),
            on_invoke_tool=invoke,
            strict_json_schema=True,
            timeout_seconds=min(
                self._config.agent_tool_timeout_seconds,
                tool.timeout_seconds,
            ),
            timeout_behavior="raise_exception",
        )


class FakeModelResponse(Generic[FakeOutputT]):
    """One deterministic fake response with explicit token accounting."""

    def __init__(
        self,
        output: FakeOutputT,
        *,
        input_tokens: int = 10,
        output_tokens: int = 10,
    ) -> None:
        self.output = output
        self.usage = ModelUsage(input_tokens=input_tokens, output_tokens=output_tokens)


class ModelCallRecord(AgentSchema):
    """Non-sensitive fake call record useful in tests and eval assertions."""

    stage: AgentStage
    input_hash: str
    output_schema: str
    tool_names: tuple[str, ...]


FakeResponse = FakeModelResponse[AgentSchema] | AgentSchema | Exception


class FakeModelRunner:
    """Repeatable in-memory ModelRunner that never stores raw model input."""

    def __init__(self, responses: Mapping[AgentStage, Sequence[FakeResponse]]) -> None:
        self._responses = {stage: tuple(values) for stage, values in responses.items()}
        self._positions: dict[AgentStage, int] = {}
        self.calls: list[ModelCallRecord] = []

    async def run(self, request: ModelRunRequest[OutputT]) -> ModelRunResult[OutputT]:
        self.calls.append(
            ModelCallRecord(
                stage=request.stage,
                input_hash=request.input_hash,
                output_schema=request.output_type.__name__,
                tool_names=tuple(tool.name for tool in request.tools),
            )
        )
        position = self._positions.get(request.stage, 0)
        responses = self._responses.get(request.stage, ())
        if position >= len(responses):
            raise RuntimeError(f"no fake response configured for {request.stage.value}")
        self._positions[request.stage] = position + 1
        configured = responses[position]
        if isinstance(configured, Exception):
            raise configured
        if isinstance(configured, FakeModelResponse):
            raw_output = configured.output
            usage = configured.usage
        else:
            raw_output = configured
            usage = ModelUsage(input_tokens=10, output_tokens=10)
        output = request.output_type.model_validate(raw_output, strict=True)
        return ModelRunResult(output=output, usage=usage)
