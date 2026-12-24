import json
import logging
import math
import sys

from config.logging import JsonFormatter


def test_json_formatter_emits_context_and_redacts_sensitive_fields() -> None:
    record = logging.LogRecord(
        "mibpulse.test",
        logging.INFO,
        __file__,
        1,
        "request handled",
        (),
        None,
    )
    record.request_id = "request-123"
    record.password = "never-print-this"
    record.context = {
        "device_id": 42,
        "api_token": "also-never-print-this",
        "access_key": "do-not-print-this-either",
        "measurement": math.inf,
    }

    output = JsonFormatter().format(record)
    payload = json.loads(output)

    assert payload["level"] == "INFO"
    assert payload["message"] == "request handled"
    assert payload["timestamp"].endswith("Z")
    assert payload["request_id"] == "request-123"
    assert payload["password"] == "[REDACTED]"
    assert payload["context"] == {
        "device_id": 42,
        "api_token": "[REDACTED]",
        "access_key": "[REDACTED]",
    }
    assert "never-print-this" not in output
    assert "also-never-print-this" not in output
    assert "do-not-print-this-either" not in output


def test_json_formatter_includes_exception_details() -> None:
    try:
        raise RuntimeError("request failed")
    except RuntimeError:
        exception_info = sys.exc_info()

    record = logging.LogRecord(
        "mibpulse.test",
        logging.ERROR,
        __file__,
        1,
        "request failed",
        (),
        exception_info,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert "RuntimeError: request failed" in payload["exception"]
