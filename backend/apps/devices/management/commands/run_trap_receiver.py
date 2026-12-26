import asyncio
import ipaddress
import math
import os
import signal
from collections.abc import Callable
from typing import Any

from apps.system_health.services import run_service_heartbeat
from collectors.trap_receiver import (
    DEFAULT_DEVICE_REFRESH_SECONDS,
    TrapReceiver,
    TrapStreamWriter,
)
from django.core.management.base import BaseCommand, CommandError
from workers.metrics_stream import create_durable_redis_client

DEFAULT_LISTEN_ADDRESS = "0.0.0.0"
DEFAULT_LISTEN_PORT = 1162


class Command(BaseCommand):
    help = "Run the standalone asynchronous SNMP trap and inform receiver."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--listen-address")
        parser.add_argument("--listen-port", type=int)
        parser.add_argument("--device-refresh-seconds", type=float)

    def handle(self, *args: Any, **options: Any) -> None:
        listen_address = options["listen_address"] or os.environ.get(
            "TRAP_LISTEN_ADDRESS",
            DEFAULT_LISTEN_ADDRESS,
        )
        try:
            listen_address = str(ipaddress.ip_address(listen_address))
        except ValueError as error:
            raise CommandError("TRAP_LISTEN_ADDRESS must be an IP address.") from error

        listen_port = options["listen_port"]
        if listen_port is None:
            listen_port = self._environment_int(
                "TRAP_LISTEN_PORT",
                DEFAULT_LISTEN_PORT,
            )
        if not 1 <= listen_port <= 65535:
            raise CommandError("TRAP_LISTEN_PORT must be between 1 and 65535.")

        refresh_interval = options["device_refresh_seconds"]
        if refresh_interval is None:
            refresh_interval = self._environment_float(
                "TRAP_DEVICE_REFRESH_SECONDS",
                DEFAULT_DEVICE_REFRESH_SECONDS,
            )
        if not math.isfinite(refresh_interval) or refresh_interval <= 0:
            raise CommandError(
                "TRAP_DEVICE_REFRESH_SECONDS must be a positive finite number."
            )
        asyncio.run(self._run(listen_address, listen_port, refresh_interval))

    async def _run(
        self,
        listen_address: str,
        listen_port: int,
        refresh_interval: float,
    ) -> None:
        redis_client = create_durable_redis_client()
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
                run_service_heartbeat("trap-receiver", stop_event)
            )
            await TrapReceiver(
                TrapStreamWriter(redis_client),
                listen_address=listen_address,
                listen_port=listen_port,
                refresh_interval_seconds=refresh_interval,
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
    def _environment_int(name: str, default: int) -> int:
        try:
            return int(os.environ.get(name, str(default)))
        except ValueError as error:
            raise CommandError(f"{name} must be a whole number.") from error

    @staticmethod
    def _environment_float(name: str, default: float) -> float:
        try:
            return float(os.environ.get(name, str(default)))
        except ValueError as error:
            raise CommandError(f"{name} must be a valid number.") from error
