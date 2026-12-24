import asyncio
from datetime import datetime, timezone

import pytest
from collectors.hardware_metrics import (
    CPU_LOAD_OID,
    ENTITY_SENSOR_PRECISION_OID,
    ENTITY_SENSOR_SCALE_OID,
    ENTITY_SENSOR_STATUS_OID,
    ENTITY_SENSOR_TYPE_OID,
    ENTITY_SENSOR_VALUE_OID,
    HR_STORAGE_SIZE_OID,
    HR_STORAGE_TYPE_OID,
    HR_STORAGE_USED_OID,
    _index_rows,
    collect_hardware_metrics,
)
from collectors.snmp_client import SNMPValue

OBSERVED_AT = datetime(2026, 12, 25, tzinfo=timezone.utc)


def test_collect_hardware_metrics_normalizes_cpu_memory_and_temperature() -> None:
    columns = {
        CPU_LOAD_OID: [(1, "42"), (2, "60"), (3, "101")],
        HR_STORAGE_TYPE_OID: [
            (1, "1.3.6.1.2.1.25.2.1.2"),
            (2, "1.3.6.1.2.1.25.2.1.2"),
            (3, "1.3.6.1.2.1.25.2.1.3"),
        ],
        HR_STORAGE_SIZE_OID: [(1, "1000"), (2, "400"), (3, "500")],
        HR_STORAGE_USED_OID: [(1, "500"), (2, "200"), (3, "450")],
        ENTITY_SENSOR_TYPE_OID: [(1, "8"), (2, "8"), (3, "3"), (4, "8")],
        ENTITY_SENSOR_SCALE_OID: [(1, "9"), (2, "9"), (3, "9"), (4, "8")],
        ENTITY_SENSOR_PRECISION_OID: [
            (1, "1"),
            (2, "0"),
            (3, "0"),
            (4, "0"),
        ],
        ENTITY_SENSOR_VALUE_OID: [
            (1, "295"),
            (2, "-1000000000"),
            (3, "120"),
            (4, "29500"),
        ],
        ENTITY_SENSOR_STATUS_OID: [(1, "1"), (2, "1"), (3, "1"), (4, "1")],
    }

    class FakeSNMPClient:
        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            assert max_rows > 0
            return [
                SNMPValue(f"{oid}.{index}", value)
                for index, value in columns.get(oid, [])
            ]

    samples = asyncio.run(
        collect_hardware_metrics(
            FakeSNMPClient(),
            device_id=17,
            observed_at=OBSERVED_AT,
        )
    )

    values = {sample.metric: sample.value for sample in samples}
    assert values == {
        "cpuUsagePercent": 51,
        "memoryUsagePercent": 50,
        "temperatureMilliCelsius.1": 29500,
        "temperatureMilliCelsius.4": 29500,
    }
    assert all(sample.observed_at == OBSERVED_AT for sample in samples)


def test_temperature_sensor_preserves_negative_celsius_reading() -> None:
    columns = {
        ENTITY_SENSOR_TYPE_OID: [(1, "8")],
        ENTITY_SENSOR_SCALE_OID: [(1, "9")],
        ENTITY_SENSOR_PRECISION_OID: [(1, "1")],
        ENTITY_SENSOR_VALUE_OID: [(1, "-25")],
        ENTITY_SENSOR_STATUS_OID: [(1, "1")],
    }

    class FakeSNMPClient:
        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            return [
                SNMPValue(f"{oid}.{index}", value)
                for index, value in columns.get(oid, [])
            ]

    samples = asyncio.run(
        collect_hardware_metrics(
            FakeSNMPClient(),
            device_id=17,
            observed_at=OBSERVED_AT,
        )
    )

    assert [
        (sample.metric, sample.value)
        for sample in samples
        if sample.metric.startswith("temperature")
    ] == [("temperatureMilliCelsius.1", -2500)]


def test_unavailable_optional_mibs_do_not_create_zero_samples() -> None:
    class FakeSNMPClient:
        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            return []

    samples = asyncio.run(
        collect_hardware_metrics(
            FakeSNMPClient(),
            device_id=17,
            observed_at=OBSERVED_AT,
        )
    )

    assert samples == []


def test_hardware_column_walks_have_bounded_concurrency() -> None:
    active = 0
    peak_active = 0

    class FakeSNMPClient:
        async def walk(self, oid: str, *, max_rows: int) -> list[SNMPValue]:
            nonlocal active, peak_active
            active += 1
            peak_active = max(peak_active, active)
            try:
                await asyncio.sleep(0)
                return []
            finally:
                active -= 1

    asyncio.run(
        collect_hardware_metrics(
            FakeSNMPClient(),
            device_id=17,
            observed_at=OBSERVED_AT,
        )
    )

    assert peak_active <= 3


@pytest.mark.parametrize("index_oid", ["1.2.3.4.0", "1.2.3.4.1.2", "1.2.3.4.-1"])
def test_invalid_hardware_row_indexes_are_ignored(index_oid: str) -> None:
    assert _index_rows([SNMPValue(index_oid, "99")], "1.2.3.4", 17) == {}
