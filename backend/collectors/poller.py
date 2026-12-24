"""Scheduled, concurrent SNMP reachability polling."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from apps.devices.models import Device
from asgiref.sync import sync_to_async
from django.db import close_old_connections

from collectors.snmp_client import SNMPClient

LOGGER = logging.getLogger(__name__)
SYS_UPTIME_OID = "1.3.6.1.2.1.1.3.0"
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_MAX_CONCURRENT_POLLS = 100
MAX_CONCURRENT_POLLS = 1000

DeviceLoader = Callable[[], Awaitable[Sequence[Device]]]
DevicePoll = Callable[[Device], Awaitable[None]]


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
            .order_by("pk")
        )
    finally:
        close_old_connections()


async def poll_device(device: Device) -> None:
    async with SNMPClient(device) as client:
        await client.get(SYS_UPTIME_OID)


class PollerService:
    """Runs non-overlapping poll cycles and isolates device failures."""

    def __init__(
        self,
        *,
        interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        max_concurrent_polls: int = DEFAULT_MAX_CONCURRENT_POLLS,
        device_loader: DeviceLoader = load_active_devices,
        device_poll: DevicePoll = poll_device,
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

        results = await asyncio.gather(
            *(self._poll_one(device) for device in devices)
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
                await self._device_poll(device)
            except Exception as error:
                LOGGER.warning(
                    "Device poll failed",
                    extra={
                        "device_id": device.pk,
                        "failure_type": type(error).__name__,
                    },
                )
                return False
        return True
