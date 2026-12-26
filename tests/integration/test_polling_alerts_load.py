import asyncio
import json
import math
import os
import time
from collections.abc import Mapping
from typing import Any

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts import email_delivery, telegram_delivery
from apps.alerts.email_delivery import process_alert_email_deliveries
from apps.alerts.models import (
    Alert,
    AlertEmailDelivery,
    AlertEmailEvent,
    AlertEmailStatus,
    AlertHistory,
    AlertState,
    AlertTelegramDelivery,
    AlertTelegramEvent,
    AlertTelegramStatus,
)
from apps.alerts.telegram_delivery import process_telegram_deliveries
from apps.devices.models import Device
from apps.metrics.models import MetricSample
from asgiref.sync import sync_to_async
from collectors.poller import PollCycleResult, PollerService, load_active_devices
from collectors.snmp_client import SNMPTimeoutError
from django.conf import settings
from django.utils import timezone
from workers.metric_consumer import METRIC_WRITER_GROUP, MetricStreamConsumer
from workers.metrics_stream import (
    RAW_METRIC_STREAM,
    RawMetricSample,
    RedisStreamWriter,
    create_durable_redis_client,
)

DEVICE_COUNT = 1000
ALERT_DEADLINE_SECONDS = 120


class _MemoryPipeline:
    def __init__(self, client: "_MemoryMetricStream") -> None:
        self._client = client
        self._deleted_ids: list[str] = []

    def xack(self, _: str, __: str, *entry_ids: str) -> None:
        return None

    def xdel(self, _: str, *entry_ids: str) -> None:
        self._deleted_ids.extend(entry_ids)

    async def execute(self) -> list[int]:
        removed = set(self._deleted_ids)
        original_count = len(self._client.entries)
        self._client.entries = [
            entry for entry in self._client.entries if entry[0] not in removed
        ]
        return [0, original_count - len(self._client.entries)]


class _MemoryMetricStream:
    def __init__(self) -> None:
        self.entries: list[tuple[str, Mapping[str, str]]] = []
        self._sequence = 0
        self._group_created = False

    async def xadd(
        self,
        name: str,
        fields: Mapping[str, str],
    ) -> str:
        if name != RAW_METRIC_STREAM:
            raise AssertionError(f"Unexpected Redis stream: {name}")
        self._sequence += 1
        entry_id = f"{int(time.time() * 1000)}-{self._sequence}"
        self.entries.append((entry_id, dict(fields)))
        return entry_id

    async def xgroup_create(self, **_: Any) -> None:
        self._group_created = True

    async def xautoclaim(self, **_: Any) -> tuple[str, list[Any], list[Any]]:
        return "0-0", [], []

    async def xreadgroup(
        self,
        *,
        streams: Mapping[str, str],
        count: int,
        **_: Any,
    ) -> list[tuple[str, list[tuple[str, Mapping[str, str]]]]]:
        if not self._group_created:
            raise AssertionError("The metric consumer must create its group first.")
        name = next(iter(streams))
        return [(name, self.entries[:count])] if self.entries else []

    def pipeline(self, *, transaction: bool) -> _MemoryPipeline:
        if not transaction:
            raise AssertionError("Metric acknowledgements must be transactional.")
        return _MemoryPipeline(self)

    async def xlen(self, _: str) -> int:
        return len(self.entries)

    async def xpending(self, *_: str) -> dict[str, int]:
        return {"pending": 0}


class _CountingPipeline:
    def __init__(
        self,
        pipeline: Any,
        stream: "_CountingStreamClient",
    ) -> None:
        self._pipeline = pipeline
        self._stream = stream

    def xack(self, name: str, group: str, *entry_ids: str) -> None:
        self._stream.acknowledged_count += len(entry_ids)
        self._pipeline.xack(name, group, *entry_ids)

    def xdel(self, name: str, *entry_ids: str) -> None:
        self._pipeline.xdel(name, *entry_ids)

    async def execute(self) -> Any:
        return await self._pipeline.execute()


class _CountingStreamClient:
    def __init__(self, client: Any) -> None:
        self._client = client
        self.added_count = 0
        self.acknowledged_count = 0

    async def xadd(self, name: str, fields: Mapping[str, str]) -> str:
        entry_id = await self._client.xadd(name, fields)
        self.added_count += 1
        return entry_id

    def pipeline(self, *, transaction: bool) -> _CountingPipeline:
        return _CountingPipeline(
            self._client.pipeline(transaction=transaction),
            self,
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def _positive_float(name: str, default: float) -> float:
    raw_value = os.environ.get(name)
    try:
        value = float(raw_value) if raw_value is not None else default
    except ValueError as error:
        raise ValueError(f"{name} must be a positive number.") from error
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number.")
    return value


def _load_profile() -> tuple[float, float | None, int | None]:
    duration_value = os.environ.get("MIBPULSE_LOAD_TEST_DURATION_SECONDS")
    if duration_value is None:
        interval = _positive_float("MIBPULSE_LOAD_TEST_INTERVAL_SECONDS", 0.01)
        try:
            cycles = int(os.environ.get("MIBPULSE_LOAD_TEST_CYCLES", "3"))
        except ValueError as error:
            raise ValueError(
                "MIBPULSE_LOAD_TEST_CYCLES must be a positive integer."
            ) from error
        if cycles < 1:
            raise ValueError("MIBPULSE_LOAD_TEST_CYCLES must be a positive integer.")
        return interval, None, cycles

    interval = _positive_float("MIBPULSE_LOAD_TEST_INTERVAL_SECONDS", 30.0)
    try:
        duration = float(duration_value)
    except ValueError as error:
        raise ValueError(
            "MIBPULSE_LOAD_TEST_DURATION_SECONDS must be a positive number."
        ) from error
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(
            "MIBPULSE_LOAD_TEST_DURATION_SECONDS must be a positive number."
        )
    return interval, duration, None


def _create_load_devices() -> list[Device]:
    sites = Site.objects.bulk_create(
        [Site(name=f"Task 037 load site {index:04d}") for index in range(DEVICE_COUNT)],
        batch_size=500,
    )
    devices = [
        Device(
            site=site,
            name=f"Load device {index:04d}",
            management_address="127.0.0.1",
        )
        for index, site in enumerate(sites)
    ]
    return Device.objects.bulk_create(devices, batch_size=500)


@pytest.mark.django_db(transaction=True)
def test_1000_simulated_devices_poll_and_deliver_alerts_without_lost_samples(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interval, duration, cycle_limit = _load_profile()
    devices = _create_load_devices()
    recipient = User.objects.create(
        username="task037-load-recipient",
        email="task037-load@example.test",
        role=UserRole.NOC_LEAD,
        telegram_chat_id="123456789",
        telegram_linked_at=timezone.now(),
    )
    recipient.sites.add(devices[-1].site)
    monkeypatch.setattr(
        settings,
        "EMAIL_BACKEND",
        "django.core.mail.backends.locmem.EmailBackend",
    )
    monkeypatch.setattr(email_delivery, "send_mail", lambda **_: 1)
    monkeypatch.setattr(
        telegram_delivery,
        "send_telegram_alert_message",
        lambda **_: 123456,
    )
    real_redis = os.environ.get("MIBPULSE_LOAD_TEST_REAL_REDIS") == "1"
    redis_client = (
        create_durable_redis_client() if real_redis else _MemoryMetricStream()
    )
    stream = _CountingStreamClient(redis_client)
    consumer = MetricStreamConsumer(
        stream,
        consumer_name="task037-load-test",
    )
    results: list[PollCycleResult] = []
    cycle_durations: list[float] = []
    processed_per_cycle: list[int] = []
    stop_event = asyncio.Event()
    run_started = 0.0
    first_alert_latency: float | None = None
    stream_entries_remaining: int | None = None
    stream_entries_pending: int | None = None

    async def poll_reachability(
        device: Device,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> list[RawMetricSample]:
        assert isinstance(collect_traffic, bool)
        assert isinstance(collect_hardware, bool)
        await asyncio.sleep(0.005)
        if device.pk == devices[-1].pk:
            raise SNMPTimeoutError("Simulated unreachable device.")
        return [
            RawMetricSample(
                device_id=device.pk,
                metric="deviceUp",
                value=1,
                observed_at=timezone.now(),
            )
        ]

    class LoadPoller(PollerService):
        async def poll_once(self) -> PollCycleResult:
            nonlocal first_alert_latency
            cycle_started = time.monotonic()
            starting_count = stream.added_count
            result = await super().poll_once()
            processed = 0
            for _ in range(math.ceil(result.device_count / consumer.batch_size)):
                batch_count = await consumer.process_once()
                if batch_count == 0:
                    break
                processed += batch_count
            results.append(result)
            processed_per_cycle.append(processed)
            cycle_durations.append(time.monotonic() - cycle_started)
            if first_alert_latency is None:
                has_alert = await sync_to_async(
                    Alert.objects.filter(
                        device_id=devices[-1].pk,
                        state=AlertState.OPEN,
                    ).exists,
                    thread_sensitive=True,
                )()
                if has_alert:
                    await sync_to_async(
                        process_alert_email_deliveries,
                        thread_sensitive=True,
                    )()
                    await sync_to_async(
                        process_telegram_deliveries,
                        thread_sensitive=True,
                    )()
                    first_alert_latency = time.monotonic() - run_started
            if cycle_limit is not None and len(results) >= cycle_limit:
                stop_event.set()
            if stream.added_count - starting_count != result.device_count:
                raise AssertionError(
                    "A poll cycle did not publish one status per device."
                )
            return result

    poller = LoadPoller(
        interval_seconds=interval,
        max_concurrent_polls=100,
        device_loader=load_active_devices,
        device_poll=poll_reachability,
        sample_writer=RedisStreamWriter(stream),
    )

    async def run_load() -> None:
        nonlocal run_started, stream_entries_pending, stream_entries_remaining
        loop = asyncio.get_running_loop()
        timeout_handle = None
        if duration is not None:
            timeout_handle = loop.call_later(duration, stop_event.set)
        run_started = time.monotonic()
        try:
            await poller.run(stop_event)
            stream_entries_remaining = await stream.xlen(RAW_METRIC_STREAM)
            pending = await stream.xpending(
                RAW_METRIC_STREAM,
                METRIC_WRITER_GROUP,
            )
            stream_entries_pending = int(pending["pending"])
        finally:
            if timeout_handle is not None:
                timeout_handle.cancel()
            if real_redis:
                await redis_client.aclose()

    asyncio.run(run_load())

    assert results
    assert all(result.device_count == DEVICE_COUNT for result in results)
    assert all(result.succeeded == DEVICE_COUNT - 1 for result in results)
    assert all(result.failed == 1 for result in results)
    assert processed_per_cycle == [DEVICE_COUNT] * len(results)
    assert stream_entries_remaining == 0
    assert stream_entries_pending == 0
    assert stream.acknowledged_count == DEVICE_COUNT * len(results)
    assert first_alert_latency is not None
    assert first_alert_latency < ALERT_DEADLINE_SECONDS
    assert Alert.objects.filter(state=AlertState.OPEN).count() == 1
    assert AlertHistory.objects.filter(to_state=AlertState.OPEN).count() == 1
    assert (
        AlertEmailDelivery.objects.filter(
            event=AlertEmailEvent.OPENED,
            status=AlertEmailStatus.SENT,
        ).count()
        == 1
    )
    assert (
        AlertTelegramDelivery.objects.filter(
            event=AlertTelegramEvent.OPENED,
            status=AlertTelegramStatus.SENT,
        ).count()
        == 1
    )
    assert MetricSample.objects.count() == DEVICE_COUNT * len(results)
    if duration is None:
        assert len(results) == cycle_limit
    else:
        assert len(results) >= math.ceil(duration / interval)
        assert max(cycle_durations) <= interval

    print(
        json.dumps(
            {
                "devices": DEVICE_COUNT,
                "cycles": len(results),
                "poll_interval_seconds": interval,
                "max_cycle_seconds": round(max(cycle_durations), 3),
                "alert_latency_seconds": round(first_alert_latency, 3),
                "samples_persisted": MetricSample.objects.count(),
                "stream_entries_acknowledged": stream.acknowledged_count,
                "stream_entries_pending": stream_entries_pending,
            },
            sort_keys=True,
        )
    )
