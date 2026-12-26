import json

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.audit.models import AuditEvent
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

ADMIN_PASSWORD = "Strong-unique-password-512!"
NEW_PASSWORD = "Another-unique-password-814!"


def _json_post(
    client: Client,
    url_name: str,
    payload: dict[str, object],
    csrf_token: str | None = None,
) -> HttpResponse:
    headers = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    return client.post(
        reverse(url_name),
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


def _json_patch(
    client: Client,
    url_name: str,
    args: list[int],
    payload: dict[str, object],
    csrf_token: str,
) -> HttpResponse:
    return client.patch(
        reverse(url_name, args=args),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )


def _super_admin() -> User:
    return User.objects.create_user(
        username="super_admin",
        password=ADMIN_PASSWORD,
        role=UserRole.SUPER_ADMIN,
    )


def _csrf_token(client: Client) -> str:
    response = client.get(reverse("accounts:csrf"))
    assert response.status_code == 200
    return response.json()["csrfToken"]


@pytest.mark.parametrize("role", list(UserRole))
def test_session_endpoint_returns_role_and_capability(role: UserRole) -> None:
    client = Client()
    anonymous_response = client.get(reverse("accounts:session"))
    assert anonymous_response.status_code == 401

    user = User.objects.create_user(
        username=role.value,
        password=ADMIN_PASSWORD,
        role=role,
    )
    client.force_login(user)
    response = client.get(reverse("accounts:session"))

    assert response.status_code == 200
    session_user = response.json()["user"]
    assert session_user["id"] == user.pk
    assert session_user["role"] == role
    assert session_user["roleLabel"] == role.label
    assert session_user["canManageUsers"] is (role == UserRole.SUPER_ADMIN)
    assert session_user["canManageSystem"] is (role == UserRole.SUPER_ADMIN)
    assert session_user["canViewDevices"] is (role != UserRole.READ_ONLY_VIEWER)
    assert session_user["canManageDevices"] is (role == UserRole.SUPER_ADMIN)
    assert session_user["canViewAlerts"] is (
        role in (UserRole.SUPER_ADMIN, UserRole.NOC_LEAD, UserRole.FIBER_TECH)
    )
    assert session_user["canManageAlerts"] is (
        role in (UserRole.SUPER_ADMIN, UserRole.NOC_LEAD)
    )


@pytest.mark.parametrize("role", list(UserRole))
def test_user_list_allows_only_super_admin_and_omits_sensitive_fields(
    role: UserRole,
) -> None:
    client = Client()
    assert client.get(reverse("accounts:users")).status_code == 403

    user = User.objects.create_user(
        username=role.value,
        password=ADMIN_PASSWORD,
        role=role,
    )
    client.force_login(user)
    response = client.get(reverse("accounts:users"))

    if role != UserRole.SUPER_ADMIN:
        assert response.status_code == 403
        return

    assert response.status_code == 200
    assert len(response.json()["roles"]) == len(UserRole.choices)
    assert all(
        not key.startswith("totp_") and key != "password"
        for key in response.json()["users"][0]
    )


def test_user_creation_requires_csrf_validates_password_and_records_audit() -> None:
    site = Site.objects.create(name="North")
    super_admin = _super_admin()
    client = Client(enforce_csrf_checks=True)
    client.force_login(super_admin)
    payload = {
        "username": "new.operator",
        "email": "new.operator@example.test",
        "firstName": "New",
        "lastName": "Operator",
        "role": UserRole.NOC_LEAD,
        "siteIds": [site.pk],
        "isActive": True,
        "password": NEW_PASSWORD,
        "passwordConfirmation": NEW_PASSWORD,
    }

    rejected = _json_post(client, "accounts:users", payload)
    assert rejected.status_code == 403
    csrf_token = _csrf_token(client)
    mismatch = _json_post(
        client,
        "accounts:users",
        {**payload, "passwordConfirmation": "different-password"},
        csrf_token,
    )
    assert mismatch.status_code == 400
    assert not User.objects.filter(username="new.operator").exists()

    response = _json_post(client, "accounts:users", payload, csrf_token)

    assert response.status_code == 201
    created_user = User.objects.get(username="new.operator")
    assert created_user.check_password(NEW_PASSWORD)
    assert list(created_user.sites.all()) == [site]
    assert response.json()["roleLabel"] == "NOC Lead"
    assert "password" not in response.json()
    assert AuditEvent.objects.filter(
        actor_id=str(super_admin.pk),
        action="user.created",
        target_id=str(created_user.pk),
    ).exists()


def test_user_update_audits_role_sites_and_password_without_self_deactivation() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    super_admin = _super_admin()
    user = User.objects.create_user(
        username="operator",
        email="operator@example.test",
        password=ADMIN_PASSWORD,
        role=UserRole.READ_ONLY_VIEWER,
    )
    user.sites.add(site)
    client = Client()
    client.force_login(super_admin)
    csrf_token = _csrf_token(client)

    self_deactivation = _json_patch(
        client,
        "accounts:user-detail",
        [super_admin.pk],
        {"isActive": False},
        csrf_token,
    )
    assert self_deactivation.status_code == 400

    response = _json_patch(
        client,
        "accounts:user-detail",
        [user.pk],
        {
            "role": UserRole.FIBER_TECH,
            "siteIds": [other_site.pk],
            "isActive": False,
            "password": NEW_PASSWORD,
            "passwordConfirmation": NEW_PASSWORD,
        },
        csrf_token,
    )

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.role == UserRole.FIBER_TECH
    assert not user.is_active
    assert user.check_password(NEW_PASSWORD)
    assert list(user.sites.all()) == [other_site]
    assert AuditEvent.objects.filter(action="user.role_changed").exists()
    assert AuditEvent.objects.filter(action="user.sites_changed").exists()
    assert AuditEvent.objects.filter(
        action="user.updated",
        details={"changed_fields": ["isActive"]},
    ).exists()
    assert AuditEvent.objects.filter(action="user.password_changed").exists()


def test_user_management_rejects_assigning_inactive_sites() -> None:
    inactive_site = Site.objects.create(name="Retired", is_active=False)
    client = Client()
    client.force_login(_super_admin())
    csrf_token = _csrf_token(client)

    response = _json_post(
        client,
        "accounts:users",
        {
            "username": "operator",
            "role": UserRole.READ_ONLY_VIEWER,
            "siteIds": [inactive_site.pk],
            "password": NEW_PASSWORD,
            "passwordConfirmation": NEW_PASSWORD,
        },
        csrf_token,
    )

    assert response.status_code == 400
    assert not User.objects.filter(username="operator").exists()
