import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from apps.accounts.permissions import (
    Capability,
    HasCapability,
    accessible_sites,
    restrict_queryset_to_user_sites,
)
from apps.audit.services import record_event
from apps.devices.models import Device, Interface
from apps.devices.serializers import (
    DeviceSerializer,
    DeviceWriteSerializer,
    InterfaceSummarySerializer,
)
from apps.metrics.models import MetricSample
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

HISTORY_RANGES = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
}
MAX_HISTORY_ROWS = 12_000
MAX_HISTORY_POINTS = 720
DEVICE_GAUGES = {
    "deviceUp": ("Device availability", "state"),
    "cpuUsagePercent": ("CPU usage", "%"),
    "memoryUsagePercent": ("Memory usage", "%"),
}
INTERFACE_STATUS_METRICS = {"ifOperStatus"}
INTERFACE_COUNTER_SERIES = {
    "inboundTraffic": (
        "Inbound traffic",
        "Mbps",
        ("ifHCInOctets", "ifInOctets"),
        8 / 1_000_000,
    ),
    "outboundTraffic": (
        "Outbound traffic",
        "Mbps",
        ("ifHCOutOctets", "ifOutOctets"),
        8 / 1_000_000,
    ),
    "inputErrors": ("Input errors", "errors/s", ("ifInErrors",), 1),
    "outputErrors": ("Output errors", "errors/s", ("ifOutErrors",), 1),
    "inputDiscards": ("Input discards", "discards/s", ("ifInDiscards",), 1),
    "outputDiscards": ("Output discards", "discards/s", ("ifOutDiscards",), 1),
}
INTERFACE_COUNTERS = frozenset(
    metric
    for _, _, metrics, _ in INTERFACE_COUNTER_SERIES.values()
    for metric in metrics
)


def _get_device_for_user(
    request: Request,
    device_id: int,
    *,
    for_update: bool = False,
) -> Device:
    devices = restrict_queryset_to_user_sites(
        request.user,
        Device.objects.select_related("site"),
    )
    if for_update:
        devices = devices.select_for_update()
    device = devices.filter(pk=device_id).first()
    if device is None:
        raise NotFound("Device not found.")
    return device


@method_decorator(never_cache, name="dispatch")
class DeviceListView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)

    def get_permissions(self) -> list[BasePermission]:
        self.required_capability = (
            Capability.DEVICE_MANAGE
            if self.request.method == "POST"
            else Capability.DEVICE_VIEW
        )
        return super().get_permissions()

    def get(self, request: Request) -> Response:
        devices = restrict_queryset_to_user_sites(
            request.user,
            Device.objects.select_related("site"),
        )
        sites = accessible_sites(request.user).filter(is_active=True).order_by("name")
        return Response(
            {
                "devices": DeviceSerializer(devices, many=True).data,
                "sites": [
                    {"id": site.pk, "name": site.name, "isActive": site.is_active}
                    for site in sites
                ],
            }
        )

    def post(self, request: Request) -> Response:
        serializer = DeviceWriteSerializer(
            data=request.data,
            context={
                "accessible_sites": accessible_sites(request.user).filter(
                    is_active=True
                )
            },
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            device = serializer.save()
            record_event(
                actor=request.user,
                action="device.created",
                target_type="device",
                target_id=device.pk,
                target_label=device.name,
            )
        return Response(
            DeviceSerializer(device).data,
            status=status.HTTP_201_CREATED,
        )


@method_decorator(never_cache, name="dispatch")
class DeviceDetailView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)

    def get_permissions(self) -> list[BasePermission]:
        self.required_capability = (
            Capability.DEVICE_MANAGE
            if self.request.method in {"PATCH", "DELETE"}
            else Capability.DEVICE_VIEW
        )
        return super().get_permissions()

    def get(self, request: Request, device_id: int) -> Response:
        return Response(DeviceSerializer(self._get_device(request, device_id)).data)

    def patch(self, request: Request, device_id: int) -> Response:
        with transaction.atomic():
            device = self._get_device(request, device_id, for_update=True)
            serializer = DeviceWriteSerializer(
                device,
                data=request.data,
                partial=True,
                context={
                    "accessible_sites": accessible_sites(request.user).filter(
                        is_active=True
                    )
                },
            )
            serializer.is_valid(raise_exception=True)
            device = serializer.save()
            record_event(
                actor=request.user,
                action="device.updated",
                target_type="device",
                target_id=device.pk,
                target_label=device.name,
            )
        return Response(DeviceSerializer(device).data)

    def delete(self, request: Request, device_id: int) -> Response:
        with transaction.atomic():
            device = self._get_device(request, device_id, for_update=True)
            if device.is_active:
                device.is_active = False
                device.save(update_fields=("is_active", "updated_at"))
                record_event(
                    actor=request.user,
                    action="device.deactivated",
                    target_type="device",
                    target_id=device.pk,
                    target_label=device.name,
                )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @staticmethod
    def _get_device(
        request: Request,
        device_id: int,
        *,
        for_update: bool = False,
    ) -> Device:
        return _get_device_for_user(request, device_id, for_update=for_update)


@method_decorator(never_cache, name="dispatch")
class DeviceOverviewView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.DEVICE_VIEW

    def get(self, request: Request, device_id: int) -> Response:
        device = _get_device_for_user(request, device_id)
        interfaces = Interface.objects.filter(device=device)
        return Response(
            {
                "device": DeviceSerializer(device).data,
                "interfaces": InterfaceSummarySerializer(interfaces, many=True).data,
            }
        )


@method_decorator(never_cache, name="dispatch")
class DeviceHistoryView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.DEVICE_VIEW

    def get(self, request: Request, device_id: int) -> Response:
        device = _get_device_for_user(request, device_id)
        range_name = request.query_params.get("range", "1h")
        if range_name not in HISTORY_RANGES:
            raise ValidationError(
                {"range": f"Choose one of: {', '.join(HISTORY_RANGES)}."}
            )

        interface_id = self._get_interface_id(request, device)
        since = timezone.now() - HISTORY_RANGES[range_name]
        samples = MetricSample.objects.filter(
            device_id=device.pk,
            observed_at__gte=since,
        )
        if interface_id is None:
            samples = samples.filter(interface_id__isnull=True).filter(
                Q(metric__in=DEVICE_GAUGES)
                | Q(metric__startswith="temperatureMilliCelsius.")
            )
        else:
            samples = samples.filter(
                interface_id=interface_id,
                metric__in=INTERFACE_STATUS_METRICS | INTERFACE_COUNTERS,
            )
        rows = list(
            samples.order_by("-observed_at", "metric").values(
                "metric",
                "value",
                "delta_value",
                "observed_at",
            )[:MAX_HISTORY_ROWS]
        )
        rows.reverse()
        return Response(
            {
                "range": range_name,
                "series": (
                    _device_history_series(rows)
                    if interface_id is None
                    else _interface_history_series(rows)
                ),
            }
        )

    @staticmethod
    def _get_interface_id(request: Request, device: Device) -> int | None:
        raw_interface_id = request.query_params.get("interfaceId")
        if raw_interface_id is None:
            return None
        if re.fullmatch(r"[1-9][0-9]*", raw_interface_id) is None:
            raise ValidationError({"interfaceId": "Enter a valid interface ID."})
        interface_id = int(raw_interface_id)
        if not Interface.objects.filter(pk=interface_id, device=device).exists():
            raise NotFound("Interface not found.")
        return interface_id


def _downsample(points: list[dict[str, object]]) -> list[dict[str, object]]:
    if len(points) <= MAX_HISTORY_POINTS:
        return points
    last_index = len(points) - 1
    return [
        points[round(index * last_index / (MAX_HISTORY_POINTS - 1))]
        for index in range(MAX_HISTORY_POINTS)
    ]


def _series(
    metric: str,
    label: str,
    unit: str,
    points: list[dict[str, object]],
) -> dict[str, object] | None:
    if not points:
        return None
    return {
        "metric": metric,
        "label": label,
        "unit": unit,
        "points": _downsample(points),
    }


def _device_history_series(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["metric"])].append(row)

    result = []
    for metric, (label, unit) in DEVICE_GAUGES.items():
        points = [
            {"observedAt": row["observed_at"].isoformat(), "value": float(row["value"])}
            for row in grouped[metric]
        ]
        item = _series(metric, label, unit, points)
        if item is not None:
            result.append(item)

    for metric in sorted(grouped):
        if not metric.startswith("temperatureMilliCelsius."):
            continue
        points = [
            {
                "observedAt": row["observed_at"].isoformat(),
                "value": float(Decimal(row["value"]) / 1000),
            }
            for row in grouped[metric]
        ]
        item = _series(
            metric,
            f"Temperature sensor {metric.rsplit('.', 1)[-1]}",
            "°C",
            points,
        )
        if item is not None:
            result.append(item)
    return result


def _interface_history_series(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["metric"])].append(row)

    result = []
    status_points = [
        {"observedAt": row["observed_at"].isoformat(), "value": float(row["value"])}
        for row in grouped["ifOperStatus"]
    ]
    item = _series("ifOperStatus", "Interface availability", "state", status_points)
    if item is not None:
        result.append(item)

    for series_metric, (
        label,
        unit,
        metrics,
        multiplier,
    ) in INTERFACE_COUNTER_SERIES.items():
        points_by_timestamp: dict[str, float] = {}
        for metric in metrics:
            previous_at = None
            for row in grouped[metric]:
                observed_at = row["observed_at"]
                delta = row["delta_value"]
                if previous_at is not None and delta is not None:
                    elapsed = (observed_at - previous_at).total_seconds()
                    if elapsed > 0:
                        points_by_timestamp.setdefault(
                            observed_at.isoformat(),
                            float(Decimal(delta)) * multiplier / elapsed,
                        )
                previous_at = observed_at
        points = [
            {"observedAt": observed_at, "value": value}
            for observed_at, value in sorted(points_by_timestamp.items())
        ]
        item = _series(series_metric, label, unit, points)
        if item is not None:
            result.append(item)
    return result
