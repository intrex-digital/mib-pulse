from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Site, User, UserRole
from apps.accounts.permissions import Capability, HasCapability
from apps.accounts.user_serializers import (
    ManagedUserSerializer,
    SiteSummarySerializer,
    UserWriteSerializer,
)
from apps.audit.services import record_event


@method_decorator(never_cache, name="dispatch")
class UserManagementView(APIView):
    required_capability = Capability.USER_MANAGE
    permission_classes = (IsAuthenticated, HasCapability)

    def get(self, request: Request) -> Response:
        users = User.objects.order_by("username").prefetch_related("sites")
        sites = Site.objects.filter(is_active=True).order_by("name")
        return Response(
            {
                "users": ManagedUserSerializer(users, many=True).data,
                "roles": [
                    {"value": value, "label": label}
                    for value, label in UserRole.choices
                ],
                "sites": SiteSummarySerializer(sites, many=True).data,
            }
        )

    def post(self, request: Request) -> Response:
        serializer = UserWriteSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = serializer.save()
            record_event(
                actor=request.user,
                action="user.created",
                target_type="user",
                target_id=user.pk,
                target_label=user.get_username(),
            )
        return Response(
            ManagedUserSerializer(user).data,
            status=status.HTTP_201_CREATED,
        )


@method_decorator(never_cache, name="dispatch")
class UserDetailView(APIView):
    required_capability = Capability.USER_MANAGE
    permission_classes = (IsAuthenticated, HasCapability)

    def patch(self, request: Request, user_id: int) -> Response:
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=user_id).first()
            if user is None:
                raise NotFound("User not found.")

            old_role = user.role
            old_site_ids = set(user.sites.values_list("pk", flat=True))
            old_password_hash = user.password
            serializer = UserWriteSerializer(
                user,
                data=request.data,
                partial=True,
                context={"request": request},
            )
            serializer.is_valid(raise_exception=True)
            user = serializer.save()
            new_site_ids = set(user.sites.values_list("pk", flat=True))

            if old_role != user.role:
                record_event(
                    actor=request.user,
                    action="user.role_changed",
                    target_type="user",
                    target_id=user.pk,
                    target_label=user.get_username(),
                    details={"old_role": old_role, "new_role": user.role},
                )
            if old_site_ids != new_site_ids:
                record_event(
                    actor=request.user,
                    action="user.sites_changed",
                    target_type="user",
                    target_id=user.pk,
                    target_label=user.get_username(),
                    details={
                        "added_site_ids": sorted(new_site_ids - old_site_ids),
                        "removed_site_ids": sorted(old_site_ids - new_site_ids),
                    },
                )
            changed_fields = [
                field
                for field in ("username", "email", "firstName", "lastName", "isActive")
                if field in serializer.validated_data
            ]
            if changed_fields:
                record_event(
                    actor=request.user,
                    action="user.updated",
                    target_type="user",
                    target_id=user.pk,
                    target_label=user.get_username(),
                    details={"changed_fields": changed_fields},
                )
            if old_password_hash != user.password:
                record_event(
                    actor=request.user,
                    action="user.password_changed",
                    target_type="user",
                    target_id=user.pk,
                    target_label=user.get_username(),
                )

        return Response(ManagedUserSerializer(user).data)
