from datetime import datetime, timedelta

from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import (
    Capability,
    HasCapability,
    has_capability,
    restrict_queryset_to_user_sites,
)
from apps.alerts.models import Alert, AlertState
from apps.devices.models import Device
from apps.metrics.models import MetricSample

DEVICE_STATUS_FRESHNESS = timedelta(seconds=90)
RECENT_ALERT_LIMIT = 5


@method_decorator(never_cache, name="dispatch")
class DashboardSummaryView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.DASHBOARD_VIEW

    def get(self, request: Request) -> Response:
        now = timezone.now()
        response_data: dict[str, object] = {
            "updatedAt": now,
            "devices": None,
            "alerts": None,
        }

        if has_capability(request.user, Capability.DEVICE_VIEW):
            response_data["devices"] = self._device_summary(request, now)
        if has_capability(request.user, Capability.ALERT_VIEW):
            response_data["alerts"] = self._alert_summary(request)

        return Response(response_data)

    @staticmethod
    def _device_summary(request: Request, now: datetime) -> dict[str, int]:
        latest_status = MetricSample.objects.filter(
            device_id=OuterRef("pk"),
            interface_id__isnull=True,
            metric="deviceUp",
        ).order_by("-observed_at")
        devices = restrict_queryset_to_user_sites(
            request.user,
            Device.objects.filter(is_active=True, site__is_active=True),
        )
        statuses = devices.annotate(
            latest_status_value=Subquery(latest_status.values("value")[:1]),
            latest_status_at=Subquery(latest_status.values("observed_at")[:1]),
        ).values("latest_status_value", "latest_status_at")

        counts = {"total": 0, "online": 0, "offline": 0, "unknown": 0}
        fresh_after = now - DEVICE_STATUS_FRESHNESS
        for device_status in statuses:
            counts["total"] += 1
            observed_at = device_status["latest_status_at"]
            value = device_status["latest_status_value"]
            if observed_at is None or observed_at < fresh_after:
                counts["unknown"] += 1
            elif value == 1:
                counts["online"] += 1
            elif value == 0:
                counts["offline"] += 1
            else:
                counts["unknown"] += 1
        return counts

    @staticmethod
    def _alert_summary(request: Request) -> dict[str, object]:
        active_alerts = restrict_queryset_to_user_sites(
            request.user,
            Alert.objects.filter(
                state__in=(AlertState.OPEN, AlertState.ACKNOWLEDGED),
            ).select_related("site", "device", "interface"),
        )
        counts = active_alerts.aggregate(
            open=Count("pk", filter=Q(state=AlertState.OPEN)),
            acknowledged=Count("pk", filter=Q(state=AlertState.ACKNOWLEDGED)),
        )
        recent = active_alerts.order_by("-triggered_at", "-pk")[:RECENT_ALERT_LIMIT]
        return {
            "open": counts["open"],
            "acknowledged": counts["acknowledged"],
            "recent": [
                {
                    "id": alert.pk,
                    "title": alert.title,
                    "siteName": alert.site.name,
                    "deviceName": alert.device.name if alert.device else None,
                    "interfaceName": alert.interface.name if alert.interface else None,
                    "severity": alert.severity,
                    "state": alert.state,
                    "triggeredAt": alert.triggered_at,
                }
                for alert in recent
            ],
        }
