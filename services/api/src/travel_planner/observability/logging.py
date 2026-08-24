"""Single-line JSON logging for API and worker processes."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import IO, TYPE_CHECKING

from travel_planner import __version__
from travel_planner.observability.context import get_log_context, get_trace_identifiers

if TYPE_CHECKING:
    from travel_planner.core.config import Settings

_HANDLER_NAME = "travel_planner_json"
_EXTRA_FIELDS = (
    "duration_seconds",
    "error_code",
    "error_type",
    "http_method",
    "http_route",
    "operation",
    "outcome",
    "status_code",
    "status_class",
)
_JSON_VALUE_TYPES = (str, int, float, bool)


class JsonLogFormatter(logging.Formatter):
    """Render a stable, deliberately allowlisted JSON log schema."""

    def __init__(self, *, service_name: str, environment: str) -> None:
        super().__init__()
        self._service_name = service_name
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        """Format one record without serializing arbitrary extras or exception text."""
        log_context = get_log_context()
        trace_id, span_id = get_trace_identifiers()
        payload: dict[str, str | int | float | bool] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "event": _safe_text(getattr(record, "event", record.name)),
            "message": _safe_message(record),
            "logger": record.name,
            "service": self._service_name,
            "service_version": __version__,
            "environment": self._environment,
            "component": log_context.component if log_context is not None else "process",
        }
        if log_context is not None:
            payload["request_id"] = log_context.request_id
            if log_context.job_id is not None:
                payload["job_id"] = log_context.job_id
            if log_context.parent_span_id is not None:
                payload["parent_span_id"] = log_context.parent_span_id
        if trace_id is not None and span_id is not None:
            payload["trace_id"] = trace_id
            payload["span_id"] = span_id

        for field_name in _EXTRA_FIELDS:
            value = getattr(record, field_name, None)
            if isinstance(value, _JSON_VALUE_TYPES):
                payload[field_name] = value

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class ApplicationLogFilter(logging.Filter):
    """Keep third-party client messages and their URLs out of application logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Allow project records and Uvicorn lifecycle records only."""
        return record.name == "travel_planner" or record.name.startswith(
            ("travel_planner.", "uvicorn")
        )


def _safe_text(value: object) -> str:
    """Keep the event field scalar even when an external logger misuses extras."""
    return value if isinstance(value, str) else "log.record"


def _safe_message(record: logging.LogRecord) -> str:
    """Prevent Uvicorn lifecycle failures from serializing traceback text."""
    if record.name == "uvicorn" or record.name.startswith("uvicorn."):
        return "Uvicorn process event"
    return record.getMessage()


def configure_logging(settings: Settings, *, stream: IO[str] | None = None) -> None:
    """Install or update the one process-owned JSON handler without duplication."""
    root_logger = logging.getLogger()
    output = stream if stream is not None else sys.stdout
    for existing in tuple(root_logger.handlers):
        if existing.get_name() == _HANDLER_NAME:
            root_logger.removeHandler(existing)
            existing.close()
    handler = logging.StreamHandler(output)
    handler.set_name(_HANDLER_NAME)
    handler.addFilter(ApplicationLogFilter())
    root_logger.addHandler(handler)

    log_level = getattr(logging, settings.log_level)
    handler.setLevel(log_level)
    handler.setFormatter(
        JsonLogFormatter(
            service_name=settings.service_name,
            environment=settings.environment,
        )
    )
    root_logger.setLevel(log_level)

    # Uvicorn's access line would duplicate the middleware completion event. Its
    # lifecycle/error records propagate through the same JSON handler instead.
    logging.getLogger("uvicorn.access").disabled = True
    for logger_name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        logger.propagate = True
