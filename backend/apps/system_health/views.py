from datetime import datetime
from typing import Literal

from django.conf import settings
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import Capability, HasCapability
from apps.system_health.models import ServiceHeartbeat
from apps.system_health.services import (
    WORKER_SERVICES,
    check_database,
    check_redis,
    is_service_healthy,
)


@method_decorator(never_cache, name="dispatch")
class SystemHealthView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.SYSTEM_MANAGE

    def get(self, request: Request) -> Response:
        now = timezone.now()
        heartbeats = {
            heartbeat.service_name: heartbeat.last_seen_at
            for heartbeat in ServiceHeartbeat.objects.filter(
                service_name__in=WORKER_SERVICES
            )
        }
        services = [
            self._service("backend", "Web API", "healthy"),
            self._service("database", "Database", check_database()),
            self._service(
                "redis-cache",
                "Cache Redis",
                check_redis(
                    settings.REDIS_CACHE_HOST,
                    settings.REDIS_CACHE_PORT,
                    settings.REDIS_CACHE_PASSWORD,
                ),
            ),
            self._service(
                "redis-durable",
                "Durable Redis",
                check_redis(
                    settings.REDIS_DURABLE_HOST,
                    settings.REDIS_DURABLE_PORT,
                    settings.REDIS_DURABLE_PASSWORD,
                ),
            ),
        ]

        for service_name in WORKER_SERVICES:
            last_seen_at = heartbeats.get(service_name)
            enabled = not (
                service_name == "telegram-bot"
                and not (settings.TELEGRAM_BOT_USERNAME and settings.TELEGRAM_BOT_TOKEN)
            )
            status: Literal["healthy", "unhealthy", "disabled"] = (
                "disabled"
                if not enabled
                else "healthy"
                if is_service_healthy(last_seen_at, now=now)
                else "unhealthy"
            )
            services.append(
                self._service(
                    service_name,
                    service_name.replace("-", " ").title(),
                    status,
                    last_seen_at=last_seen_at,
                )
            )

        overall_status = (
            "degraded"
            if any(service["status"] == "unhealthy" for service in services)
            else "healthy"
        )
        return Response(
            {
                "checkedAt": now,
                "overallStatus": overall_status,
                "services": services,
            }
        )

    @staticmethod
    def _service(
        service_name: str,
        label: str,
        status: Literal["healthy", "unhealthy", "disabled"],
        *,
        last_seen_at: datetime | None = None,
    ) -> dict[str, object]:
        return {
            "name": service_name,
            "label": label,
            "status": status,
            "lastSeenAt": last_seen_at,
        }
