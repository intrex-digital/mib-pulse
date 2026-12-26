import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from apps.accounts.models import Site
from apps.alerts.models import Alert, AlertSeverity, AlertState
from apps.devices.models import Device, Interface
from apps.metrics.models import MetricSample
from redis.exceptions import ResponseError
from workers.metric_consumer import (
    MetricStreamConsumer,
    parse_raw_metric_sample,
)
from workers.metrics_stream import RAW_METRIC_STREAM, RawMetricSample

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _sample_fields(value: int, second: int, uptime: int) -> dict[str, str]:
    return RawMetricSample(
        device_id=5,
        interface_id=17,
        metric="ifHCInOctets",
        value=value,
        observed_at=BASE_TIME + timedelta(seconds=second),
        counter_bits=32,
        sys_uptime=uptime,
    ).as_stream_fields()


class FakePipeline:
    def __init__(self) -> None:
        self.acknowledged: list[str] = []
        self.deleted: list[str] = []

    def xack(self, _: str, __: str, *entry_ids: str) -> None:
        self.acknowledged.extend(entry_ids)

    def xdel(self, _: str, *entry_ids: str) -> None:
        self.deleted.extend(entry_ids)

    async def execute(self) -> list[int]:
        return [len(self.acknowledged), len(self.deleted)]


class FakeRedis:
    def __init__(self, batches: list[list[tuple[str, dict[str, str]]]]) -> None:
        self.batches = batches
        self.group_created = False
        self.pipeline_instance: FakePipeline | None = None

    async def xgroup_create(self, **_: Any) -> None:
        if self.group_created:
            raise ResponseError("BUSYGROUP Consumer Group name already exists")
        self.group_created = True

    async def xautoclaim(self, **_: Any) -> tuple[str, list[Any], list[Any]]:
        return "0-0", [], []

    async def xreadgroup(self, **_: Any) -> list[tuple[str, list[Any]]]:
        if not self.batches:
            return []
        return [(RAW_METRIC_STREAM, self.batches.pop(0))]

    def pipeline(self, *, transaction: bool) -> FakePipeline:
        assert transaction
        self.pipeline_instance = FakePipeline()
        return self.pipeline_instance


def test_parse_raw_metric_sample_round_trips_stream_schema() -> None:
    fields = _sample_fields(42, 3, 100)

    sample = parse_raw_metric_sample(fields)

    assert sample.device_id == 5
    assert sample.interface_id == 17
    assert sample.value == 42
    assert sample.counter_bits == 32


def test_parse_raw_metric_sample_rejects_unknown_schema() -> None:
    with pytest.raises(ValueError, match="schema version"):
        parse_raw_metric_sample({"schema_version": "2"})


def test_parse_raw_metric_sample_accepts_signed_temperature_gauge() -> None:
    sample = parse_raw_metric_sample(
        {
            "schema_version": "1",
            "device_id": "5",
            "interface_id": "",
            "metric": "temperatureMilliCelsius.1",
            "value": "-2500",
            "observed_at": "2026-01-01T00:00:00.000000Z",
            "counter_bits": "",
            "sys_uptime": "",
        }
    )

    assert sample.value == -2500


def test_parse_raw_metric_sample_rejects_negative_counter() -> None:
    with pytest.raises(ValueError, match="Counter value"):
        parse_raw_metric_sample(
            {
                "schema_version": "1",
                "device_id": "5",
                "interface_id": "17",
                "metric": "ifHCInOctets",
                "value": "-1",
                "observed_at": "2026-01-01T00:00:00.000000Z",
                "counter_bits": "64",
                "sys_uptime": "",
            }
        )


@pytest.mark.django_db(transaction=True)
def test_consumer_persists_counter_delta_before_acknowledging() -> None:
    entries = [
        ("1700000000000-0", _sample_fields(100, 1, 100)),
        ("1700000001000-0", _sample_fields(145, 2, 101)),
    ]
    client = FakeRedis([[entries[0]], [entries[1]]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    assert asyncio.run(consumer.process_once()) == 1
    assert asyncio.run(consumer.process_once()) == 1

    samples = list(MetricSample.objects.order_by("observed_at"))
    assert len(samples) == 2
    assert samples[0].delta_value is None
    assert samples[1].delta_value == Decimal("45")
    assert not samples[1].counter_reset
    assert not samples[1].counter_wrapped
    assert client.pipeline_instance is not None
    assert client.pipeline_instance.acknowledged == ["1700000001000-0"]
    assert client.pipeline_instance.deleted == ["1700000001000-0"]


@pytest.mark.django_db(transaction=True)
def test_consumer_records_reset_without_delta() -> None:
    entries = [
        ("1700000000000-0", _sample_fields(100, 1, 100)),
        ("1700000001000-0", _sample_fields(145, 2, 2)),
    ]
    client = FakeRedis([[entries[0]], [entries[1]]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    asyncio.run(consumer.process_once())
    asyncio.run(consumer.process_once())

    samples = list(MetricSample.objects.order_by("observed_at"))
    assert samples[1].delta_value is None
    assert samples[1].counter_reset
    assert not samples[1].counter_wrapped


@pytest.mark.django_db(transaction=True)
def test_consumer_evaluates_device_down_before_acknowledging() -> None:
    site = Site.objects.create(name="North")
    device = Device.objects.create(
        site=site,
        name="Core Router",
        management_address="192.0.2.50",
    )
    entry = (
        "1700000000000-0",
        RawMetricSample(
            device_id=device.pk,
            metric="deviceUp",
            value=0,
            observed_at=BASE_TIME,
        ).as_stream_fields(),
    )
    client = FakeRedis([[entry]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    assert asyncio.run(consumer.process_once()) == 1

    alert = Alert.objects.get(device=device, state=AlertState.OPEN)
    assert alert.severity == "critical"
    assert client.pipeline_instance is not None
    assert client.pipeline_instance.acknowledged == [entry[0]]
    assert client.pipeline_instance.deleted == [entry[0]]


@pytest.mark.django_db(transaction=True)
def test_consumer_evaluates_interface_down_before_acknowledging() -> None:
    site = Site.objects.create(name="North")
    device = Device.objects.create(
        site=site,
        name="Core Router",
        management_address="192.0.2.50",
    )
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    entry = (
        "1700000000000-0",
        RawMetricSample(
            device_id=device.pk,
            interface_id=interface.pk,
            metric="ifOperStatus",
            value=0,
            observed_at=BASE_TIME,
        ).as_stream_fields(),
    )
    client = FakeRedis([[entry]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    assert asyncio.run(consumer.process_once()) == 1

    alert = Alert.objects.get(interface=interface, state=AlertState.OPEN)
    assert alert.severity == AlertSeverity.MAJOR
    assert client.pipeline_instance is not None
    assert client.pipeline_instance.acknowledged == [entry[0]]


@pytest.mark.django_db(transaction=True)
def test_consumer_deduplicates_redelivered_stream_entries() -> None:
    entry = ("1700000000000-0", _sample_fields(100, 1, 100))
    client = FakeRedis([[entry], [entry]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    asyncio.run(consumer.process_once())
    asyncio.run(consumer.process_once())

    assert MetricSample.objects.count() == 1


def test_consumer_does_not_ack_when_database_persistence_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_persist(_: object) -> None:
        raise OSError("database unavailable")

    monkeypatch.setattr("workers.metric_consumer.persist_metric_entries", fail_persist)
    entry = ("1700000000000-0", _sample_fields(100, 1, 100))
    client = FakeRedis([[entry]])
    consumer = MetricStreamConsumer(client, consumer_name="unit-test")

    with pytest.raises(OSError, match="database unavailable"):
        asyncio.run(consumer.process_once())

    assert client.pipeline_instance is None
