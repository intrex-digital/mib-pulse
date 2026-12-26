"""Validated Redis Streams publishing for raw numeric telemetry samples."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from config.secrets import read_secret
from redis.asyncio import Redis

RAW_METRIC_STREAM = "mibpulse:metrics:raw"
_METRIC_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
_MAX_COUNTER_VALUE = (1 << 64) - 1
_MIN_GAUGE_VALUE = -(1 << 63)
_MAX_SYS_UPTIME = (1 << 32) - 1
_MAX_DATABASE_ID = (1 << 63) - 1


class StreamClient(Protocol):
    async def xadd(
        self,
        name: str,
        fields: Mapping[str, str],
    ) -> str | bytes: ...


@dataclass(frozen=True)
class RawMetricSample:
    device_id: int
    metric: str
    value: int
    observed_at: datetime
    interface_id: int | None = None
    counter_bits: int | None = None
    sys_uptime: int | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.device_id, int)
            or isinstance(self.device_id, bool)
            or not 1 <= self.device_id <= _MAX_DATABASE_ID
        ):
            raise ValueError("A positive device ID is required.")
        if self.interface_id is not None and (
            not isinstance(self.interface_id, int)
            or isinstance(self.interface_id, bool)
            or not 1 <= self.interface_id <= _MAX_DATABASE_ID
        ):
            raise ValueError("Interface IDs must be positive when provided.")
        if not isinstance(self.metric, str) or not _METRIC_PATTERN.fullmatch(
            self.metric
        ):
            raise ValueError("Metric names must use the supported identifier format.")
        if (
            not isinstance(self.value, int)
            or isinstance(self.value, bool)
            or not _MIN_GAUGE_VALUE <= self.value <= _MAX_COUNTER_VALUE
        ):
            raise ValueError(
                "Metric values must fit the supported signed/unsigned range."
            )
        if self.counter_bits is not None and (
            not isinstance(self.counter_bits, int)
            or isinstance(self.counter_bits, bool)
            or self.counter_bits not in (32, 64)
        ):
            raise ValueError("Counter width must be 32 or 64 bits.")
        if self.counter_bits is not None and not (
            0 <= self.value < 1 << self.counter_bits
        ):
            raise ValueError("Counter value does not fit its declared width.")
        if self.sys_uptime is not None and (
            not isinstance(self.sys_uptime, int)
            or isinstance(self.sys_uptime, bool)
            or not 0 <= self.sys_uptime <= _MAX_SYS_UPTIME
        ):
            raise ValueError("System uptime must fit an unsigned 32-bit value.")
        if (
            not isinstance(self.observed_at, datetime)
            or self.observed_at.tzinfo is None
            or self.observed_at.utcoffset() is None
        ):
            raise ValueError("Sample timestamps must be timezone-aware.")
        object.__setattr__(
            self,
            "observed_at",
            self.observed_at.astimezone(timezone.utc),
        )

    def as_stream_fields(self) -> dict[str, str]:
        return {
            "schema_version": "1",
            "device_id": str(self.device_id),
            "interface_id": str(
                self.interface_id if self.interface_id is not None else ""
            ),
            "metric": self.metric,
            "value": str(self.value),
            "observed_at": self.observed_at.isoformat(timespec="microseconds").replace(
                "+00:00", "Z"
            ),
            "counter_bits": str(
                self.counter_bits if self.counter_bits is not None else ""
            ),
            "sys_uptime": str(self.sys_uptime if self.sys_uptime is not None else ""),
        }


def create_durable_redis_client() -> Redis:
    host = os.environ.get("REDIS_DURABLE_HOST", "redis-durable").strip()
    if not host:
        raise ValueError("REDIS_DURABLE_HOST must not be blank.")
    try:
        port = int(os.environ.get("REDIS_DURABLE_PORT", "6379"))
    except ValueError as error:
        raise ValueError("REDIS_DURABLE_PORT must be a whole number.") from error
    if not 1 <= port <= 65535:
        raise ValueError("REDIS_DURABLE_PORT must be between 1 and 65535.")

    return Redis(
        host=host,
        port=port,
        password=read_secret("REDIS_DURABLE_PASSWORD"),
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=10,
        health_check_interval=30,
    )


class RedisStreamWriter:
    """Writes raw numeric samples to the non-evicting durable stream."""

    def __init__(self, client: StreamClient) -> None:
        self._client = client

    async def write(self, sample: RawMetricSample) -> str:
        entry_id = await self._client.xadd(
            RAW_METRIC_STREAM,
            sample.as_stream_fields(),
        )
        return entry_id.decode("ascii") if isinstance(entry_id, bytes) else entry_id
