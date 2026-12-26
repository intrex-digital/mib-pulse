import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from workers.counters import counter_delta
from workers.metric_consumer import READ_BLOCK_MILLISECONDS
from workers.metrics_stream import (
    RAW_METRIC_STREAM,
    RawMetricSample,
    RedisStreamWriter,
    create_durable_redis_client,
)

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _counter_sample(
    value: int,
    *,
    second: int,
    bits: int = 32,
    uptime: int | None = 100,
) -> RawMetricSample:
    return RawMetricSample(
        device_id=7,
        interface_id=12,
        metric="ifHCInOctets",
        value=value,
        observed_at=BASE_TIME + timedelta(seconds=second),
        counter_bits=bits,
        sys_uptime=uptime,
    )


def test_counter_delta_for_increasing_counter() -> None:
    result = counter_delta(
        _counter_sample(100, second=1),
        _counter_sample(145, second=2),
    )

    assert result.value == 45
    assert not result.wrapped
    assert not result.reset


@pytest.mark.parametrize("bits", [32, 64])
def test_counter_delta_detects_boundary_wrap(bits: int) -> None:
    modulus = 1 << bits
    result = counter_delta(
        _counter_sample(modulus - 4, second=1, bits=bits),
        _counter_sample(7, second=2, bits=bits, uptime=101),
    )

    assert result.value == 11
    assert result.wrapped
    assert not result.reset


def test_counter_reset_on_device_reboot_has_no_delta() -> None:
    result = counter_delta(
        _counter_sample(500, second=1, uptime=200),
        _counter_sample(700, second=2, uptime=10),
    )

    assert result.value is None
    assert result.reset
    assert not result.wrapped


def test_non_boundary_decrease_is_a_reset_not_a_wrap() -> None:
    result = counter_delta(
        _counter_sample(800, second=1, uptime=200),
        _counter_sample(30, second=2, uptime=201),
    )

    assert result.value is None
    assert result.reset
    assert not result.wrapped


def test_counter_delta_rejects_mismatched_metrics() -> None:
    current = RawMetricSample(
        device_id=7,
        interface_id=13,
        metric="ifHCInOctets",
        value=10,
        observed_at=BASE_TIME + timedelta(seconds=2),
        counter_bits=32,
    )

    with pytest.raises(ValueError, match="same metric"):
        counter_delta(_counter_sample(5, second=1), current)


def test_raw_sample_serializes_numeric_fields_and_normalizes_timestamp() -> None:
    sample = RawMetricSample(
        device_id=7,
        interface_id=12,
        metric="sysUpTime",
        value=0,
        observed_at=datetime(2026, 1, 1, 6, tzinfo=timezone(timedelta(hours=6))),
        sys_uptime=0,
    )

    assert sample.as_stream_fields() == {
        "schema_version": "1",
        "device_id": "7",
        "interface_id": "12",
        "metric": "sysUpTime",
        "value": "0",
        "observed_at": "2026-01-01T00:00:00.000000Z",
        "counter_bits": "",
        "sys_uptime": "0",
    }


def test_raw_sample_rejects_naive_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        RawMetricSample(
            device_id=7,
            metric="sysUpTime",
            value=0,
            observed_at=datetime(2026, 1, 1),
        )


def test_raw_sample_rejects_value_outside_declared_counter_width() -> None:
    with pytest.raises(ValueError, match="does not fit"):
        RawMetricSample(
            device_id=7,
            metric="ifInOctets",
            value=1 << 32,
            observed_at=BASE_TIME,
            counter_bits=32,
        )


def test_signed_gauge_values_are_accepted_but_counters_remain_unsigned() -> None:
    sample = RawMetricSample(
        device_id=7,
        metric="temperatureMilliCelsius.1",
        value=-2500,
        observed_at=BASE_TIME,
    )
    assert sample.value == -2500

    with pytest.raises(ValueError, match="Counter value"):
        RawMetricSample(
            device_id=7,
            metric="ifHCInOctets",
            value=-1,
            observed_at=BASE_TIME,
            counter_bits=64,
        )
    with pytest.raises(ValueError, match="supported signed/unsigned range"):
        RawMetricSample(
            device_id=7,
            metric="temperatureMilliCelsius.1",
            value=-(1 << 63) - 1,
            observed_at=BASE_TIME,
        )


def test_durable_redis_client_uses_mounted_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_DURABLE_HOST", "redis.example.internal")
    monkeypatch.setenv("REDIS_DURABLE_PORT", "6380")
    monkeypatch.setattr("workers.metrics_stream.read_secret", lambda _: "secret")

    client = create_durable_redis_client()
    connection = client.connection_pool.connection_kwargs
    try:
        assert connection["host"] == "redis.example.internal"
        assert connection["port"] == 6380
        assert connection["password"] == "secret"
        assert connection["decode_responses"]
        assert connection["socket_timeout"] > READ_BLOCK_MILLISECONDS / 1000
    finally:
        asyncio.run(client.aclose())


def test_stream_writer_appends_to_the_shared_raw_stream() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.key: str | None = None
            self.fields: dict[str, str] | None = None

        async def xadd(
            self,
            key: str,
            fields: dict[str, str],
        ) -> str:
            self.key = key
            self.fields = fields
            return "1700000000000-0"

    client = FakeRedis()
    writer = RedisStreamWriter(client)
    sample = RawMetricSample(
        device_id=7,
        metric="sysUpTime",
        value=42,
        observed_at=BASE_TIME,
    )

    entry_id = asyncio.run(writer.write(sample))

    assert entry_id == "1700000000000-0"
    assert client.key == RAW_METRIC_STREAM
    assert client.fields is not None
    assert client.fields["value"] == "42"
