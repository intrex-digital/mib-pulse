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

from collectors.snmp_client import SNMPClient, SNMPError, SNMPTimeoutError

LOGGER = logging.getLogger(__name__)
SYS_UPTIME_OID = "1.3.6.1.2.1.1.3.0"
IF_OPER_STATUS_OID = "1.3.6.1.2.1.2.2.1.8"
DEVICE_UP_METRIC = "deviceUp"
INTERFACE_OPER_STATUS_METRIC = "ifOperStatus"
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_MAX_CONCURRENT_POLLS = 100
MAX_CONCURRENT_POLLS = 1000
MAX_INTERFACE_STATUS_ROWS = 5000
_INTERFACE_INDEX_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)$")

DeviceLoader = Callable[[], Awaitable[Sequence[Device]]]
DevicePoll = Callable[[Device], Awaitable[Sequence[RawMetricSample] | None]]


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


async def poll_device(device: Device) -> list[RawMetricSample]:
    async with SNMPClient(device) as client:
        await client.get(SYS_UPTIME_OID)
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
            return samples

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
        return samples


class PollerService:
    """Runs non-overlapping poll cycles and isolates device failures."""

    def __init__(
        self,
        *,
        interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        max_concurrent_polls: int = DEFAULT_MAX_CONCURRENT_POLLS,
        device_loader: DeviceLoader = load_active_devices,
        device_poll: DevicePoll = poll_device,
        sample_writer: MetricSampleWriter | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("The poll interval must be greater than zero.")
        if not 1 <= max_concurrent_polls <= MAX_CONCURRENT_POLLS:
            raise ValueError(
                f"Poll concurrency must be between 1 and {MAX_CONCURRENT_POLLS}."
            )
        self.interval_seconds = interval_seconds
        self.max_concurrent_polls = max_concurrent_polls
        self._device_loader = device_loader
        self._device_poll = device_poll
        self._sample_writer = sample_writer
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

        results = await asyncio.gather(*(self._poll_one(device) for device in devices))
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

    async def _poll_one(self, device: Device) -> bool:
        async with self._semaphore:
            try:
                samples = await self._device_poll(device)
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
) -> Interface | None:
    prefix = f"{IF_OPER_STATUS_OID}."
    if not oid.startswith(prefix):
        return None
    index = oid[len(prefix) :]
    if not _INTERFACE_INDEX_PATTERN.fullmatch(index):
        return None
    return interfaces.get(int(index))
