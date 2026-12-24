import json
import logging
import math
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Final

_REDACTED: Final = "[REDACTED]"
_OMIT: Final = object()
_SENSITIVE_FIELD = re.compile(
    r"password|passwd|secret|token|credential|authorization|"
    r"access[_-]?key|api[_-]?key|private[_-]?key",
    re.IGNORECASE,
)
_OUTPUT_FIELDS = frozenset(
    {"timestamp", "level", "logger", "message", "exception", "stack_info"}
)
_STANDARD_FIELDS = frozenset(logging.makeLogRecord({}).__dict__)


def _json_value(value: object) -> object:
    if isinstance(value, float) and not math.isfinite(value):
        return _OMIT
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        result = {}
        for key, nested_value in value.items():
            name = str(key)
            if _SENSITIVE_FIELD.search(name):
                result[name] = _REDACTED
                continue
            safe_value = _json_value(nested_value)
            if safe_value is not _OMIT:
                result[name] = safe_value
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            safe_item = _json_value(item)
            if safe_item is not _OMIT:
                result.append(safe_item)
        return result
    return _OMIT


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for name, value in record.__dict__.items():
            if name in _STANDARD_FIELDS or name in _OUTPUT_FIELDS:
                continue
            payload[name] = (
                _REDACTED if _SENSITIVE_FIELD.search(name) else _json_value(value)
            )
            if payload[name] is _OMIT:
                del payload[name]

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)
        return json.dumps(payload, ensure_ascii=False)
