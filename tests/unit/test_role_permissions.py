from types import SimpleNamespace

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.accounts.permissions import (
    ROLE_CAPABILITIES,
    Capability,
    HasCapability,
    accessible_sites,
    can_access_site,
    has_capability,
    restrict_queryset_to_user_sites,
)
from django.contrib import admin
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView


class AlertActionProbe(APIView):
    required_capability = Capability.ALERT_MANAGE

    def get(self, request: Request) -> Response:
        return Response({"allowed": True})


class UnannotatedProbe(APIView):
    def get(self, request: Request) -> Response:
        return Response({"allowed": True})


@pytest.mark.parametrize("role", list(UserRole))
def test_each_role_has_only_its_declared_capabilities(role: UserRole) -> None:
    user = User(role=role)
    expected_capabilities = ROLE_CAPABILITIES[role]

    assert {
        capability for capability in Capability if has_capability(user, capability)
    } == expected_capabilities


def test_super_admin_and_django_superuser_have_every_capability() -> None:
    role_admin = User(role=UserRole.SUPER_ADMIN)
    django_superuser = User(role=UserRole.READ_ONLY_VIEWER, is_superuser=True)

    assert all(has_capability(role_admin, capability) for capability in Capability)
    assert all(
        has_capability(django_superuser, capability) for capability in Capability
    )


def test_inactive_and_anonymous_users_have_no_capabilities() -> None:
    inactive_user = User(role=UserRole.SUPER_ADMIN, is_active=False)

    assert not has_capability(inactive_user, Capability.USER_MANAGE)
    assert not has_capability(
        SimpleNamespace(is_authenticated=False), Capability.MAP_VIEW
    )


@pytest.mark.django_db
def test_drf_permission_checks_role_capability_and_site_scope() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    user = User.objects.create_user(
        username="fiber",
        email="",
        password="a-strong-password",
        role=UserRole.FIBER_TECH,
    )
    user.sites.add(site)
    permission = HasCapability()
    view = SimpleNamespace(required_capability=Capability.CLIENT_DETAILS_VIEW)
    request = SimpleNamespace(user=user)

    assert permission.has_permission(request, view)
    assert permission.has_object_permission(request, view, site)
    assert not permission.has_object_permission(request, view, other_site)

    denied_view = SimpleNamespace(required_capability=Capability.IPAM_MANAGE)
    assert not permission.has_permission(request, denied_view)


def test_drf_views_require_a_declared_capability_and_enforce_role() -> None:
    factory = APIRequestFactory()
    noc_user = User(role=UserRole.NOC_LEAD)
    fiber_user = User(role=UserRole.FIBER_TECH)

    noc_request = factory.get("/api/alerts/")
    force_authenticate(noc_request, user=noc_user)
    assert AlertActionProbe.as_view()(noc_request).status_code == 200

    fiber_request = factory.get("/api/alerts/")
    force_authenticate(fiber_request, user=fiber_user)
    assert AlertActionProbe.as_view()(fiber_request).status_code == 403

    unannotated_request = factory.get("/api/unannotated/")
    force_authenticate(unannotated_request, user=noc_user)
    assert UnannotatedProbe.as_view()(unannotated_request).status_code == 403


@pytest.mark.django_db
def test_assigned_sites_limit_queries_and_inactive_sites_are_denied() -> None:
    assigned_site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    inactive_site = Site.objects.create(name="Retired", is_active=False)
    user = User.objects.create_user(
        username="fiber",
        email="",
        password="a-strong-password",
        role=UserRole.FIBER_TECH,
    )
    user.sites.add(assigned_site, inactive_site)

    scoped_sites = restrict_queryset_to_user_sites(
        user,
        Site.objects.all(),
        site_lookup="pk",
    )

    assert list(scoped_sites) == [assigned_site]
    assert can_access_site(user, assigned_site)
    assert not can_access_site(user, other_site)
    assert not can_access_site(user, inactive_site)


@pytest.mark.django_db
def test_unassigned_user_has_no_site_access_but_super_admin_is_unrestricted() -> None:
    site = Site.objects.create(name="North")
    user = User.objects.create_user(
        username="viewer",
        email="",
        password="a-strong-password",
        role=UserRole.READ_ONLY_VIEWER,
    )
    super_admin = User.objects.create_user(
        username="admin",
        email="",
        password="a-strong-password",
        role=UserRole.SUPER_ADMIN,
    )

    assert not can_access_site(user, site)
    assert not accessible_sites(user).exists()
    assert can_access_site(super_admin, site)
    assert list(accessible_sites(super_admin)) == [site]


def test_admin_user_and_site_management_are_restricted_to_super_admin() -> None:
    user_admin = admin.site._registry[User]
    site_admin = admin.site._registry[Site]
    noc_user = User(role=UserRole.NOC_LEAD)
    super_admin = User(role=UserRole.SUPER_ADMIN)

    assert not user_admin.has_module_permission(SimpleNamespace(user=noc_user))
    assert not site_admin.has_module_permission(SimpleNamespace(user=noc_user))
    assert user_admin.has_module_permission(SimpleNamespace(user=super_admin))
    assert site_admin.has_module_permission(SimpleNamespace(user=super_admin))
