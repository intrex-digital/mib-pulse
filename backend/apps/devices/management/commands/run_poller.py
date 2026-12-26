import asyncio
import math
import os
import signal
from collections.abc import Callable
from typing import Any

from apps.system_health.services import run_service_heartbeat
from collectors.poller import (
    DEFAULT_HARDWARE_POLL_INTERVAL_SECONDS,
    DEFAULT_MAX_CONCURRENT_POLLS,
    DEFAULT_POLL_INTERVAL_SECONDS,
    DEFAULT_TRAFFIC_POLL_INTERVAL_SECONDS,
    MAX_CONCURRENT_POLLS,
    PollerService,
)
from django.core.management.base import BaseCommand, CommandError
from workers.metrics_stream import RedisStreamWriter, create_durable_redis_client


class Command(BaseCommand):
    help = "Run the standalone asynchronous SNMP poller service."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--interval-seconds", type=float)
        parser.add_argument("--traffic-interval-seconds", type=float)
        parser.add_argument("--hardware-interval-seconds", type=float)
        parser.add_argument("--max-concurrent-polls", type=int)

    def handle(self, *args: Any, **options: Any) -> None:
        interval = options["interval_seconds"]
        traffic_interval = options["traffic_interval_seconds"]
        hardware_interval = options["hardware_interval_seconds"]
        concurrency = options["max_concurrent_polls"]
        if interval is None:
            interval = self._environment_float(
                "POLL_INTERVAL_SECONDS",
                DEFAULT_POLL_INTERVAL_SECONDS,
            )
        if traffic_interval is None:
            traffic_interval = self._environment_float(
                "POLL_TRAFFIC_INTERVAL_SECONDS",
                DEFAULT_TRAFFIC_POLL_INTERVAL_SECONDS,
            )
        if hardware_interval is None:
            hardware_interval = self._environment_float(
                "POLL_HARDWARE_INTERVAL_SECONDS",
                DEFAULT_HARDWARE_POLL_INTERVAL_SECONDS,
            )
        if concurrency is None:
            concurrency = self._environment_int(
                "POLL_MAX_CONCURRENCY",
                DEFAULT_MAX_CONCURRENT_POLLS,
            )
        if not math.isfinite(interval) or interval <= 0:
            raise CommandError("POLL_INTERVAL_SECONDS must be greater than zero.")
        if not math.isfinite(traffic_interval) or traffic_interval <= 0:
            raise CommandError(
                "POLL_TRAFFIC_INTERVAL_SECONDS must be greater than zero."
            )
        if not math.isfinite(hardware_interval) or hardware_interval <= 0:
            raise CommandError(
                "POLL_HARDWARE_INTERVAL_SECONDS must be greater than zero."
            )
        if not 1 <= concurrency <= MAX_CONCURRENT_POLLS:
            raise CommandError(
                f"POLL_MAX_CONCURRENCY must be between 1 and {MAX_CONCURRENT_POLLS}."
            )
        asyncio.run(
            self._run(
                interval,
                traffic_interval,
                hardware_interval,
                concurrency,
            )
        )

    async def _run(
        self,
        interval: float,
        traffic_interval: float,
        hardware_interval: float,
        concurrency: int,
    ) -> None:
        redis_client = create_durable_redis_client()
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        heartbeat_task = None
        restore_handlers: dict[signal.Signals, Any] = {}
        installed_handlers: list[signal.Signals] = []
        for handled_signal in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(handled_signal, stop_event.set)
                installed_handlers.append(handled_signal)
            except (NotImplementedError, RuntimeError):
                restore_handlers[handled_signal] = signal.getsignal(handled_signal)
                signal.signal(
                    handled_signal,
                    self._signal_callback(loop, stop_event),
                )
        try:
            heartbeat_task = asyncio.create_task(
                run_service_heartbeat("poller", stop_event)
            )
            await PollerService(
                interval_seconds=interval,
                traffic_interval_seconds=traffic_interval,
                hardware_interval_seconds=hardware_interval,
                max_concurrent_polls=concurrency,
                sample_writer=RedisStreamWriter(redis_client),
            ).run(stop_event)
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
            for handled_signal in installed_handlers:
                loop.remove_signal_handler(handled_signal)
            for handled_signal, previous_handler in restore_handlers.items():
                signal.signal(handled_signal, previous_handler)
            await redis_client.aclose()

    @staticmethod
    def _signal_callback(
        loop: asyncio.AbstractEventLoop,
        stop_event: asyncio.Event,
    ) -> Callable[[int, object], None]:
        def stop(_: int, __: object) -> None:
            loop.call_soon_threadsafe(stop_event.set)

        return stop

    @staticmethod
    def _environment_float(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name, default))
        except ValueError as error:
            raise CommandError(f"{name} must be a valid number.") from error

    @staticmethod
    def _environment_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, default))
        except ValueError as error:
            raise CommandError(f"{name} must be a whole number.") from error
