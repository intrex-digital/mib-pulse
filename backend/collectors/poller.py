"""Scheduled, concurrent SNMP reachability polling."""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from apps.devices.models import Device, Interface
from asgiref.sync import sync_to_async
from django.db import close_old_connections
from workers.metrics_stream import RawMetricSample

from collectors.hardware_metrics import collect_hardware_metrics
from collectors.snmp_client import SNMPClient, SNMPError, SNMPTimeoutError

LOGGER = logging.getLogger(__name__)
SYS_UPTIME_OID = "1.3.6.1.2.1.1.3.0"
IF_OPER_STATUS_OID = "1.3.6.1.2.1.2.2.1.8"
DEVICE_UP_METRIC = "deviceUp"
INTERFACE_OPER_STATUS_METRIC = "ifOperStatus"
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_TRAFFIC_POLL_INTERVAL_SECONDS = 60.0
DEFAULT_HARDWARE_POLL_INTERVAL_SECONDS = 300.0
DEFAULT_MAX_CONCURRENT_POLLS = 100
MAX_CONCURRENT_POLLS = 1000
MAX_INTERFACE_STATUS_ROWS = 5000
_INTERFACE_INDEX_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)$")
_HIGH_CAPACITY_COUNTERS = {
    "ifHCInOctets": "1.3.6.1.2.1.31.1.1.1.6",
    "ifHCOutOctets": "1.3.6.1.2.1.31.1.1.1.10",
}
_OCTET_COUNTER_PAIRS = (
    ("ifHCInOctets", "ifInOctets"),
    ("ifHCOutOctets", "ifOutOctets"),
)
_COUNTER_COLUMNS = {
    "ifInErrors": "1.3.6.1.2.1.2.2.1.14",
    "ifOutErrors": "1.3.6.1.2.1.2.2.1.20",
    "ifInDiscards": "1.3.6.1.2.1.2.2.1.13",
    "ifOutDiscards": "1.3.6.1.2.1.2.2.1.19",
}
_LOW_CAPACITY_OCTET_COUNTERS = {
    "ifInOctets": "1.3.6.1.2.1.2.2.1.10",
    "ifOutOctets": "1.3.6.1.2.1.2.2.1.16",
}

DeviceLoader = Callable[[], Awaitable[Sequence[Device]]]


class DevicePoll(Protocol):
    async def __call__(
        self,
        device: Device,
        *,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> Sequence[RawMetricSample] | None: ...


class MetricSampleWriter(Protocol):
    async def write(self, sample: RawMetricSample) -> str: ...


@dataclass(frozen=True)
class PollCycleResult:
    device_count: int
    succeeded: int
    failed: int
    load_failed: bool = False


async def load_active_devices() -> list[Device]:
    return await sync_to_async(_load_active_devices, thread_sensitive=True)()


def _load_active_devices() -> list[Device]:
    close_old_connections()
    try:
        return list(
            Device.objects.filter(is_active=True, site__is_active=True)
            .select_related("site")
            .prefetch_related("interfaces")
            .order_by("pk")
        )
    finally:
        close_old_connections()


async def poll_device(
    device: Device,
    *,
    collect_traffic: bool = True,
    collect_hardware: bool = True,
) -> list[RawMetricSample]:
    async with SNMPClient(device) as client:
        uptime_response = await client.get(SYS_UPTIME_OID)
        sys_uptime = _parse_sys_uptime(uptime_response.value, device.pk)
        samples = [_device_status_sample(device, 1)]
        interfaces = {
            interface.if_index: interface for interface in device.interfaces.all()
        }
        try:
            statuses = await client.walk(
                IF_OPER_STATUS_OID,
                max_rows=MAX_INTERFACE_STATUS_ROWS,
            )
        except SNMPError as error:
            LOGGER.warning(
                "Interface status poll failed",
                extra={
                    "device_id": device.pk,
                    "failure_type": type(error).__name__,
                },
            )
            statuses = []

        observed_at = datetime.now(timezone.utc)
        for status in statuses:
            interface = _interface_for_status(status.oid, interfaces)
            if interface is None:
                continue
            try:
                oper_status = int(status.value)
            except ValueError:
                LOGGER.warning(
                    "Interface returned an invalid operational status",
                    extra={
                        "device_id": device.pk,
                        "interface_index": interface.if_index,
                    },
                )
                continue
            if not 1 <= oper_status <= 7 or oper_status == 4:
                continue
            samples.append(
                RawMetricSample(
                    device_id=device.pk,
                    interface_id=interface.pk,
                    metric=INTERFACE_OPER_STATUS_METRIC,
                    value=1 if oper_status == 1 else 0,
                    observed_at=observed_at,
                )
            )
        if collect_traffic:
            samples.extend(
                await _collect_interface_counters(
                    client,
                    interfaces,
                    sys_uptime=sys_uptime,
                    device_id=device.pk,
                    observed_at=observed_at,
                )
            )
        if collect_hardware:
            samples.extend(
                await collect_hardware_metrics(
                    client,
                    device_id=device.pk,
                    observed_at=observed_at,
                )
            )
        return samples


async def _collect_interface_counters(
    client: SNMPClient,
    interfaces: dict[int, Interface],
    *,
    sys_uptime: int | None,
    device_id: int,
    observed_at: datetime,
) -> list[RawMetricSample]:
    if not interfaces:
        return []

    counter_values: dict[str, dict[int, int]] = {}
    for metric, oid in _HIGH_CAPACITY_COUNTERS.items():
        counter_values[metric] = await _walk_counter_column(
            client,
            oid,
            interfaces,
            width=64,
            device_id=device_id,
        )

    if any(
        if_index not in counter_values[metric]
        for if_index in interfaces
        for metric in _HIGH_CAPACITY_COUNTERS
    ):
        for metric, oid in _LOW_CAPACITY_OCTET_COUNTERS.items():
            counter_values[metric] = await _walk_counter_column(
                client,
                oid,
                interfaces,
                width=32,
                device_id=device_id,
            )

    for metric, oid in _COUNTER_COLUMNS.items():
        counter_values[metric] = await _walk_counter_column(
            client,
            oid,
            interfaces,
            width=32,
            device_id=device_id,
        )

    samples = []
    for if_index, interface in interfaces.items():
        for high_metric, low_metric in _OCTET_COUNTER_PAIRS:
            value = counter_values[high_metric].get(if_index)
            metric, width = high_metric, 64
            if value is None:
                value = counter_values.get(low_metric, {}).get(if_index)
                metric, width = low_metric, 32
            if value is not None:
                samples.append(
                    RawMetricSample(
                        device_id=device_id,
                        interface_id=interface.pk,
                        metric=metric,
                        value=value,
                        observed_at=observed_at,
                        counter_bits=width,
                        sys_uptime=sys_uptime,
                    )
                )
        for metric in _COUNTER_COLUMNS:
            value = counter_values[metric].get(if_index)
            if value is None:
                continue
            samples.append(
                RawMetricSample(
                    device_id=device_id,
                    interface_id=interface.pk,
                    metric=metric,
                    value=value,
                    observed_at=observed_at,
                    counter_bits=32,
                    sys_uptime=sys_uptime,
                )
            )
    return samples


async def _walk_counter_column(
    client: SNMPClient,
    oid: str,
    interfaces: dict[int, Interface],
    *,
    width: int,
    device_id: int,
) -> dict[int, int]:
    try:
        rows = await client.walk(oid, max_rows=MAX_INTERFACE_STATUS_ROWS)
    except SNMPError as error:
        LOGGER.warning(
            "Interface counter poll failed",
            extra={
                "device_id": device_id,
                "metric_oid": oid,
                "failure_type": type(error).__name__,
            },
        )
        return {}

    values = {}
    for row in rows:
        interface = _interface_for_status(row.oid, interfaces, column_oid=oid)
        if interface is None:
            continue
        try:
            value = int(row.value)
        except ValueError:
            value = -1
        if not 0 <= value < 1 << width:
            LOGGER.warning(
                "Interface counter returned an invalid value",
                extra={
                    "device_id": device_id,
                    "interface_index": interface.if_index,
                    "metric_oid": oid,
                },
            )
            continue
        values[interface.if_index] = value
    return values


def _parse_sys_uptime(value: str, device_id: int) -> int | None:
    try:
        uptime = int(value)
    except ValueError:
        uptime = -1
    if 0 <= uptime <= (1 << 32) - 1:
        return uptime
    LOGGER.warning(
        "Device returned an invalid sysUpTime value",
        extra={"device_id": device_id},
    )
    return None


class PollerService:
    """Runs non-overlapping poll cycles and isolates device failures."""

    def __init__(
        self,
        *,
        interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        traffic_interval_seconds: float = DEFAULT_TRAFFIC_POLL_INTERVAL_SECONDS,
        hardware_interval_seconds: float = DEFAULT_HARDWARE_POLL_INTERVAL_SECONDS,
        max_concurrent_polls: int = DEFAULT_MAX_CONCURRENT_POLLS,
        device_loader: DeviceLoader = load_active_devices,
        device_poll: DevicePoll = poll_device,
        sample_writer: MetricSampleWriter | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("The poll interval must be greater than zero.")
        if traffic_interval_seconds <= 0:
            raise ValueError("The traffic poll interval must be greater than zero.")
        if hardware_interval_seconds <= 0:
            raise ValueError("The hardware poll interval must be greater than zero.")
        if not 1 <= max_concurrent_polls <= MAX_CONCURRENT_POLLS:
            raise ValueError(
                f"Poll concurrency must be between 1 and {MAX_CONCURRENT_POLLS}."
            )
        self.interval_seconds = interval_seconds
        self.traffic_interval_seconds = traffic_interval_seconds
        self.hardware_interval_seconds = hardware_interval_seconds
        self.max_concurrent_polls = max_concurrent_polls
        self._device_loader = device_loader
        self._device_poll = device_poll
        self._sample_writer = sample_writer
        self._next_traffic_poll = 0.0
        self._next_hardware_poll = 0.0
        self._semaphore = asyncio.Semaphore(max_concurrent_polls)

    async def poll_once(self) -> PollCycleResult:
        started = time.monotonic()
        try:
            devices = await self._device_loader()
        except Exception as error:
            LOGGER.error(
                "Unable to load devices for poll cycle",
                extra={"failure_type": type(error).__name__},
            )
            return PollCycleResult(0, 0, 0, load_failed=True)

        cycle_started = time.monotonic()
        collect_traffic = cycle_started >= self._next_traffic_poll
        if collect_traffic:
            self._next_traffic_poll = cycle_started + self.traffic_interval_seconds
        collect_hardware = cycle_started >= self._next_hardware_poll
        if collect_hardware:
            self._next_hardware_poll = cycle_started + self.hardware_interval_seconds
        results = await asyncio.gather(
            *(
                self._poll_one(device, collect_traffic, collect_hardware)
                for device in devices
            )
        )
        succeeded = sum(results)
        result = PollCycleResult(
            device_count=len(devices),
            succeeded=succeeded,
            failed=len(devices) - succeeded,
        )
        LOGGER.info(
            "Poll cycle completed",
            extra={
                "device_count": result.device_count,
                "succeeded": result.succeeded,
                "failed": result.failed,
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
        )
        return result

    async def run(self, stop_event: asyncio.Event) -> None:
        LOGGER.info(
            "Poller service started",
            extra={
                "interval_seconds": self.interval_seconds,
                "traffic_interval_seconds": self.traffic_interval_seconds,
                "hardware_interval_seconds": self.hardware_interval_seconds,
                "max_concurrent_polls": self.max_concurrent_polls,
            },
        )
        while not stop_event.is_set():
            cycle_started = time.monotonic()
            await self.poll_once()
            next_cycle = cycle_started + self.interval_seconds
            now = time.monotonic()
            if next_cycle <= now:
                next_cycle = now + self.interval_seconds
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=next_cycle - time.monotonic(),
                )
            except TimeoutError:
                continue
        LOGGER.info("Poller service stopped")

    async def _poll_one(
        self,
        device: Device,
        collect_traffic: bool,
        collect_hardware: bool,
    ) -> bool:
        async with self._semaphore:
            try:
                samples = await self._device_poll(
                    device,
                    collect_traffic=collect_traffic,
                    collect_hardware=collect_hardware,
                )
            except SNMPTimeoutError as error:
                LOGGER.warning(
                    "Device SNMP probe timed out",
                    extra={
                        "device_id": device.pk,
                        "failure_type": type(error).__name__,
                    },
                )
                try:
                    await self._write_sample(_device_status_sample(device, 0))
                except Exception as write_error:
                    LOGGER.error(
                        "Unable to publish device down status",
                        extra={
                            "device_id": device.pk,
                            "failure_type": type(write_error).__name__,
                        },
                    )
                return False
            except Exception as error:
                LOGGER.warning(
                    "Device poll failed",
                    extra={
                        "device_id": device.pk,
                        "failure_type": type(error).__name__,
                    },
                )
                return False
            try:
                for sample in samples or ():
                    await self._write_sample(sample)
            except Exception as error:
                LOGGER.error(
                    "Unable to publish device or interface status",
                    extra={
                        "device_id": device.pk,
                        "failure_type": type(error).__name__,
                    },
                )
                return False
        return True

    async def _write_sample(self, sample: RawMetricSample) -> None:
        if self._sample_writer is not None:
            await self._sample_writer.write(sample)


def _device_status_sample(device: Device, value: int) -> RawMetricSample:
    return RawMetricSample(
        device_id=device.pk,
        metric=DEVICE_UP_METRIC,
        value=value,
        observed_at=datetime.now(timezone.utc),
    )


def _interface_for_status(
    oid: str,
    interfaces: dict[int, Interface],
    *,
    column_oid: str = IF_OPER_STATUS_OID,
) -> Interface | None:
    prefix = f"{column_oid}."
    if not oid.startswith(prefix):
        return None
    index = oid[len(prefix) :]
    if not _INTERFACE_INDEX_PATTERN.fullmatch(index):
        return None
    return interfaces.get(int(index))
