import asyncio
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Literal

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import DatabaseError, close_old_connections, connection
from django.utils import timezone
from redis import Redis
from redis.exceptions import RedisError

from apps.system_health.models import ServiceHeartbeat

LOGGER = logging.getLogger(__name__)
HEARTBEAT_INTERVAL_SECONDS = 15
HEARTBEAT_STALE_AFTER = timedelta(seconds=60)
WORKER_SERVICES = (
    "poller",
    "metric-writer",
    "trap-receiver",
    "email-worker",
    "telegram-bot",
)


def check_database() -> Literal["healthy", "unhealthy"]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return "unhealthy"
    return "healthy"


def check_redis(host: str, port: int, password: str) -> Literal["healthy", "unhealthy"]:
    client = Redis(
        host=host,
        port=port,
        password=password or None,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    try:
        client.ping()
    except (RedisError, OSError):
        return "unhealthy"
    finally:
        client.close()
    return "healthy"


def check_critical_dependencies() -> bool:
    return (
        check_database() == "healthy"
        and check_redis(
            settings.REDIS_CACHE_HOST,
            settings.REDIS_CACHE_PORT,
            settings.REDIS_CACHE_PASSWORD,
        )
        == "healthy"
        and check_redis(
            settings.REDIS_DURABLE_HOST,
            settings.REDIS_DURABLE_PORT,
            settings.REDIS_DURABLE_PASSWORD,
        )
        == "healthy"
    )


def record_service_heartbeat(service_name: str) -> None:
    if service_name not in WORKER_SERVICES:
        raise ValueError("Unsupported service heartbeat name.")
    close_old_connections()
    try:
        ServiceHeartbeat.objects.update_or_create(
            service_name=service_name,
            defaults={"last_seen_at": timezone.now()},
        )
    finally:
        close_old_connections()


def is_service_healthy(last_seen_at: datetime | None, *, now: datetime) -> bool:
    return last_seen_at is not None and last_seen_at >= now - HEARTBEAT_STALE_AFTER


def _record_heartbeat_or_log(service_name: str) -> None:
    try:
        record_service_heartbeat(service_name)
    except DatabaseError as error:
        LOGGER.error(
            "Service heartbeat could not be recorded",
            extra={
                "service": service_name,
                "failure_type": type(error).__name__,
            },
        )


def _heartbeat_thread(service_name: str, stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        _record_heartbeat_or_log(service_name)
        stop_event.wait(HEARTBEAT_INTERVAL_SECONDS)


@contextmanager
def service_heartbeat(service_name: str) -> Iterator[None]:
    stop_event = threading.Event()
    thread = threading.Thread(
        target=_heartbeat_thread,
        args=(service_name, stop_event),
        name=f"{service_name}-health",
        daemon=True,
    )
    thread.start()
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=HEARTBEAT_INTERVAL_SECONDS + 1)
        if thread.is_alive():
            LOGGER.error("Service heartbeat thread did not stop", extra={"service": service_name})


async def run_service_heartbeat(
    service_name: str,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            await sync_to_async(
                record_service_heartbeat,
                thread_sensitive=True,
            )(service_name)
        except DatabaseError as error:
            LOGGER.error(
                "Service heartbeat could not be recorded",
                extra={
                    "service": service_name,
                    "failure_type": type(error).__name__,
                },
            )
        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=HEARTBEAT_INTERVAL_SECONDS,
            )
        except TimeoutError:
            continue
