from enum import StrEnum
from typing import TypeVar

from django.contrib.auth.models import AnonymousUser
from django.db.models import Model, QuerySet
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from apps.accounts.models import Site, User, UserRole


class Capability(StrEnum):
    DASHBOARD_VIEW = "dashboard.view"
    MAP_VIEW = "map.view"
    DEVICE_VIEW = "device.view"
    DEVICE_MANAGE = "device.manage"
    DEVICE_CONFIGURE = "device.configure"
    ALERT_VIEW = "alert.view"
    ALERT_MANAGE = "alert.manage"
    CLIENT_DETAILS_VIEW = "client_details.view"
    IPAM_VIEW = "ipam.view"
    IPAM_MANAGE = "ipam.manage"
    USER_MANAGE = "user.manage"
    SITE_MANAGE = "site.manage"
    AUDIT_VIEW = "audit.view"
    SYSTEM_MANAGE = "system.manage"


ALL_CAPABILITIES = frozenset(Capability)
ROLE_CAPABILITIES: dict[UserRole, frozenset[Capability]] = {
    UserRole.SUPER_ADMIN: ALL_CAPABILITIES,
    UserRole.NOC_LEAD: frozenset(
        {
            Capability.DASHBOARD_VIEW,
            Capability.MAP_VIEW,
            Capability.DEVICE_VIEW,
            Capability.ALERT_VIEW,
            Capability.ALERT_MANAGE,
        }
    ),
    UserRole.FIBER_TECH: frozenset(
        {
            Capability.DASHBOARD_VIEW,
            Capability.MAP_VIEW,
            Capability.DEVICE_VIEW,
            Capability.ALERT_VIEW,
            Capability.CLIENT_DETAILS_VIEW,
        }
    ),
    UserRole.IPAM_MANAGER: frozenset(
        {
            Capability.DASHBOARD_VIEW,
            Capability.MAP_VIEW,
            Capability.DEVICE_VIEW,
            Capability.IPAM_VIEW,
            Capability.IPAM_MANAGE,
        }
    ),
    UserRole.READ_ONLY_VIEWER: frozenset(
        {
            Capability.DASHBOARD_VIEW,
            Capability.MAP_VIEW,
        }
    ),
}

_MISSING_SITE = object()
_Model = TypeVar("_Model", bound=Model)


def has_capability(user: User | AnonymousUser, capability: Capability) -> bool:
    if not getattr(user, "is_authenticated", False) or not getattr(
        user, "is_active", False
    ):
        return False
    if getattr(user, "is_superuser", False) or user.role == UserRole.SUPER_ADMIN:
        return True
    return capability in ROLE_CAPABILITIES.get(user.role, frozenset())


def accessible_sites(user: User | AnonymousUser) -> QuerySet[Site]:
    if not getattr(user, "is_authenticated", False) or not getattr(
        user, "is_active", False
    ):
        return Site.objects.none()
    if has_capability(user, Capability.SITE_MANAGE):
        return Site.objects.all()
    return user.sites.filter(is_active=True)


def can_access_site(user: User | AnonymousUser, site: Site) -> bool:
    if has_capability(user, Capability.SITE_MANAGE):
        return True
    if not getattr(user, "is_authenticated", False) or not getattr(
        user, "is_active", False
    ):
        return False
    return site.is_active and user.sites.filter(pk=site.pk).exists()


def restrict_queryset_to_user_sites(
    user: User | AnonymousUser,
    queryset: QuerySet[_Model],
    site_lookup: str = "site",
) -> QuerySet[_Model]:
    if has_capability(user, Capability.SITE_MANAGE):
        return queryset
    if not getattr(user, "is_authenticated", False) or not getattr(
        user, "is_active", False
    ):
        return queryset.none()
    return queryset.filter(
        **{f"{site_lookup}__in": accessible_sites(user)},
    )


class HasCapability(BasePermission):
    message = "You do not have permission to perform this action."

    def has_permission(self, request: Request, view: object) -> bool:
        capability = getattr(view, "required_capability", None)
        return isinstance(capability, Capability) and has_capability(
            request.user, capability
        )

    def has_object_permission(
        self, request: Request, view: object, obj: object
    ) -> bool:
        if not self.has_permission(request, view):
            return False

        site = obj if isinstance(obj, Site) else getattr(obj, "site", _MISSING_SITE)
        if site is _MISSING_SITE:
            return not hasattr(obj, "site_id")
        return isinstance(site, Site) and can_access_site(request.user, site)
