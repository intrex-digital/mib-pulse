import asyncio
import os
import signal
import socket
from collections.abc import Callable
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from workers.metric_consumer import (
    DEFAULT_BATCH_SIZE,
    MAX_BATCH_SIZE,
    MetricStreamConsumer,
)
from workers.metrics_stream import create_durable_redis_client

from apps.system_health.services import run_service_heartbeat


class Command(BaseCommand):
    help = "Consume Redis metric samples and persist them to TimescaleDB."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--batch-size", type=int)

    def handle(self, *args: Any, **options: Any) -> None:
        batch_size = options["batch_size"]
        if batch_size is None:
            batch_size = self._environment_int(
                "METRIC_WRITER_BATCH_SIZE",
                DEFAULT_BATCH_SIZE,
            )
        if not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise CommandError(
                f"METRIC_WRITER_BATCH_SIZE must be between 1 and {MAX_BATCH_SIZE}."
            )
        consumer_name = os.environ.get(
            "METRIC_WRITER_CONSUMER",
            socket.gethostname(),
        ).strip()
        if not consumer_name:
            raise CommandError("METRIC_WRITER_CONSUMER must not be blank.")
        asyncio.run(self._run(batch_size, consumer_name))

    async def _run(self, batch_size: int, consumer_name: str) -> None:
        client = create_durable_redis_client()
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        heartbeat_task = None
        restore_handlers: dict[signal.Signals, Any] = {}
        installed_handlers: list[signal.Signals] = []
        try:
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
            heartbeat_task = asyncio.create_task(
                run_service_heartbeat("metric-writer", stop_event)
            )
            await MetricStreamConsumer(
                client,
                consumer_name=consumer_name,
                batch_size=batch_size,
            ).run(stop_event)
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
            for handled_signal in installed_handlers:
                loop.remove_signal_handler(handled_signal)
            for handled_signal, previous_handler in restore_handlers.items():
                signal.signal(handled_signal, previous_handler)
            await client.aclose()

    @staticmethod
    def _signal_callback(
        loop: asyncio.AbstractEventLoop,
        stop_event: asyncio.Event,
    ) -> Callable[[int, object], None]:
        def stop(_: int, __: object) -> None:
            loop.call_soon_threadsafe(stop_event.set)

        return stop

    @staticmethod
    def _environment_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, str(default)))
        except ValueError as error:
            raise CommandError(f"{name} must be a whole number.") from error
