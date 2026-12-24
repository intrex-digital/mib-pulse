"""Optional CPU, memory, and temperature collection using standard MIBs."""

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from workers.metrics_stream import RawMetricSample

from collectors.snmp_client import SNMPClient, SNMPError, SNMPValue

LOGGER = logging.getLogger(__name__)
MAX_HARDWARE_ROWS = 5000
MAX_CONCURRENT_HARDWARE_WALKS = 3
CPU_LOAD_OID = "1.3.6.1.2.1.25.3.3.1.2"
HR_STORAGE_TYPE_OID = "1.3.6.1.2.1.25.2.3.1.2"
HR_STORAGE_SIZE_OID = "1.3.6.1.2.1.25.2.3.1.5"
HR_STORAGE_USED_OID = "1.3.6.1.2.1.25.2.3.1.6"
HR_STORAGE_RAM_TYPE = "1.3.6.1.2.1.25.2.1.2"
ENTITY_SENSOR_TYPE_OID = "1.3.6.1.2.1.99.1.1.1.1"
ENTITY_SENSOR_SCALE_OID = "1.3.6.1.2.1.99.1.1.1.2"
ENTITY_SENSOR_PRECISION_OID = "1.3.6.1.2.1.99.1.1.1.3"
ENTITY_SENSOR_VALUE_OID = "1.3.6.1.2.1.99.1.1.1.4"
ENTITY_SENSOR_STATUS_OID = "1.3.6.1.2.1.99.1.1.1.5"
ENTITY_SENSOR_CELSIUS = 8
ENTITY_SENSOR_STATUS_OK = 1
_ROW_INDEX_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)$")
_MAX_UNSIGNED_32 = (1 << 32) - 1
_MIN_METRIC_VALUE = -(1 << 63)
_MAX_METRIC_VALUE = (1 << 64) - 1


async def collect_hardware_metrics(
    client: SNMPClient,
    *,
    device_id: int,
    observed_at: datetime,
) -> list[RawMetricSample]:
    walk_semaphore = asyncio.Semaphore(MAX_CONCURRENT_HARDWARE_WALKS)
    cpu_task = _walk_column(client, CPU_LOAD_OID, device_id, walk_semaphore)
    storage_types_task = _walk_column(
        client,
        HR_STORAGE_TYPE_OID,
        device_id,
        walk_semaphore,
    )
    storage_sizes_task = _walk_column(
        client,
        HR_STORAGE_SIZE_OID,
        device_id,
        walk_semaphore,
    )
    storage_used_task = _walk_column(
        client,
        HR_STORAGE_USED_OID,
        device_id,
        walk_semaphore,
    )
    sensor_types_task = _walk_column(
        client,
        ENTITY_SENSOR_TYPE_OID,
        device_id,
        walk_semaphore,
    )
    sensor_scales_task = _walk_column(
        client,
        ENTITY_SENSOR_SCALE_OID,
        device_id,
        walk_semaphore,
    )
    sensor_precisions_task = _walk_column(
        client,
        ENTITY_SENSOR_PRECISION_OID,
        device_id,
        walk_semaphore,
    )
    sensor_values_task = _walk_column(
        client,
        ENTITY_SENSOR_VALUE_OID,
        device_id,
        walk_semaphore,
    )
    sensor_statuses_task = _walk_column(
        client,
        ENTITY_SENSOR_STATUS_OID,
        device_id,
        walk_semaphore,
    )
    (
        cpu_rows,
        storage_type_rows,
        storage_size_rows,
        storage_used_rows,
        sensor_type_rows,
        sensor_scale_rows,
        sensor_precision_rows,
        sensor_value_rows,
        sensor_status_rows,
    ) = await asyncio.gather(
        cpu_task,
        storage_types_task,
        storage_sizes_task,
        storage_used_task,
        sensor_types_task,
        sensor_scales_task,
        sensor_precisions_task,
        sensor_values_task,
        sensor_statuses_task,
    )

    samples = _cpu_samples(cpu_rows, device_id, observed_at)
    memory_sample = _memory_sample(
        storage_type_rows,
        storage_size_rows,
        storage_used_rows,
        device_id,
        observed_at,
    )
    if memory_sample is not None:
        samples.append(memory_sample)
    samples.extend(
        _temperature_samples(
            sensor_type_rows,
            sensor_scale_rows,
            sensor_precision_rows,
            sensor_value_rows,
            sensor_status_rows,
            device_id,
            observed_at,
        )
    )
    return samples


async def _walk_column(
    client: SNMPClient,
    oid: str,
    device_id: int,
    semaphore: asyncio.Semaphore,
) -> dict[int, str]:
    try:
        async with semaphore:
            rows = await client.walk(oid, max_rows=MAX_HARDWARE_ROWS)
    except SNMPError as error:
        LOGGER.debug(
            "Optional hardware metric column is unavailable",
            extra={
                "device_id": device_id,
                "metric_oid": oid,
                "failure_type": type(error).__name__,
            },
        )
        return {}
    return _index_rows(rows, oid, device_id)


def _index_rows(
    rows: Sequence[SNMPValue],
    column_oid: str,
    device_id: int,
) -> dict[int, str]:
    prefix = f"{column_oid}."
    indexed = {}
    for row in rows:
        suffix = row.oid.removeprefix(prefix) if row.oid.startswith(prefix) else ""
        if not _ROW_INDEX_PATTERN.fullmatch(suffix):
            LOGGER.warning(
                "Hardware metric column returned an invalid row index",
                extra={"device_id": device_id, "metric_oid": column_oid},
            )
            continue
        index = int(suffix)
        if index < 1 or index > _MAX_UNSIGNED_32 or index in indexed:
            LOGGER.warning(
                "Hardware metric column returned an invalid row index",
                extra={"device_id": device_id, "metric_oid": column_oid},
            )
            continue
        indexed[index] = row.value
    return indexed


def _cpu_samples(
    rows: Mapping[int, str],
    device_id: int,
    observed_at: datetime,
) -> list[RawMetricSample]:
    values = []
    for index, value in rows.items():
        parsed = _parse_integer(value)
        if parsed is None or not 0 <= parsed <= 100:
            LOGGER.warning(
                "CPU load returned an invalid percentage",
                extra={"device_id": device_id, "processor_index": index},
            )
            continue
        values.append(parsed)
    if not values:
        return []
    return [
        RawMetricSample(
            device_id=device_id,
            metric="cpuUsagePercent",
            value=(sum(values) + len(values) // 2) // len(values),
            observed_at=observed_at,
        )
    ]


def _memory_sample(
    types: Mapping[int, str],
    sizes: Mapping[int, str],
    used_values: Mapping[int, str],
    device_id: int,
    observed_at: datetime,
) -> RawMetricSample | None:
    ram_indexes = [
        index
        for index, storage_type in types.items()
        if storage_type.removeprefix(".") == HR_STORAGE_RAM_TYPE
    ]
    total_size = 0
    total_used = 0
    for index in ram_indexes:
        size = _parse_integer(sizes.get(index, ""))
        used = _parse_integer(used_values.get(index, ""))
        if size is None or used is None or size <= 0 or used < 0 or used > size:
            LOGGER.warning(
                "RAM storage returned invalid size or usage",
                extra={"device_id": device_id, "storage_index": index},
            )
            continue
        total_size += size
        total_used += used
    if total_size == 0:
        return None
    percentage = (total_used * 100 + total_size // 2) // total_size
    return RawMetricSample(
        device_id=device_id,
        metric="memoryUsagePercent",
        value=percentage,
        observed_at=observed_at,
    )


def _temperature_samples(
    types: Mapping[int, str],
    scales: Mapping[int, str],
    precisions: Mapping[int, str],
    values: Mapping[int, str],
    statuses: Mapping[int, str],
    device_id: int,
    observed_at: datetime,
) -> list[RawMetricSample]:
    samples = []
    for index, sensor_type in types.items():
        if _parse_integer(sensor_type) != ENTITY_SENSOR_CELSIUS:
            continue
        if _parse_integer(statuses.get(index, "")) != ENTITY_SENSOR_STATUS_OK:
            continue
        raw_value = _parse_integer(values.get(index, ""))
        scale = _parse_integer(scales.get(index, ""))
        precision = _parse_integer(precisions.get(index, ""))
        if (
            raw_value is None
            or scale is None
            or precision is None
            or scale not in range(1, 18)
            or precision not in range(-8, 10)
            or abs(raw_value) >= 1_000_000_000
        ):
            LOGGER.warning(
                "Temperature sensor returned invalid value metadata",
                extra={"device_id": device_id, "sensor_index": index},
            )
            continue

        exponent = (scale - 9) * 3 - max(precision, 0) + 3
        milli_celsius = Decimal(raw_value).scaleb(exponent)
        milli_celsius = milli_celsius.to_integral_value(rounding=ROUND_HALF_UP)
        if not _MIN_METRIC_VALUE <= milli_celsius <= _MAX_METRIC_VALUE:
            LOGGER.warning(
                "Temperature sensor value is outside the supported numeric range",
                extra={"device_id": device_id, "sensor_index": index},
            )
            continue
        samples.append(
            RawMetricSample(
                device_id=device_id,
                metric=f"temperatureMilliCelsius.{index}",
                value=int(milli_celsius),
                observed_at=observed_at,
            )
        )
    return samples


def _parse_integer(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
