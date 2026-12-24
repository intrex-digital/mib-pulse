from apps.accounts.permissions import (
    Capability,
    HasCapability,
    accessible_sites,
    restrict_queryset_to_user_sites,
)
from apps.audit.services import record_event
from apps.devices.models import Device
from apps.devices.serializers import DeviceSerializer, DeviceWriteSerializer
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView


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
            if self.request.method == "PATCH"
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

    @staticmethod
    def _get_device(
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
