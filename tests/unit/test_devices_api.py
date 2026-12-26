import json

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.audit.models import AuditEvent
from apps.devices.models import Device, Interface
from cryptography.fernet import Fernet
from django.db import connection
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

DEVICE_SECRET = "community-secret-not-for-api"


@pytest.fixture
def device_encryption_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", key)
    return key


def _client_for_role(role: UserRole, username: str) -> Client:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    client = Client()
    client.force_login(user)
    return client


def _device(site: Site, *, name: str, address: str) -> Device:
    return Device.objects.create(
        site=site,
        name=name,
        management_address=address,
    )


def _device_payload(site: Site, *, name: str, address: str) -> dict[str, object]:
    return {
        "siteId": site.pk,
        "name": name,
        "managementAddress": address,
        "snmpVersion": "v2c",
        "snmpPort": 161,
        "snmpCommunity": DEVICE_SECRET,
    }


def _csrf_token(client: Client) -> str:
    response = client.get(reverse("accounts:csrf"))
    assert response.status_code == 200
    return response.json()["csrfToken"]


@pytest.mark.parametrize("role", list(UserRole))
def test_device_list_enforces_view_capability_and_assigned_site_scope(
    role: UserRole,
) -> None:
    assigned_site = Site.objects.create(name="Assigned")
    other_site = Site.objects.create(name="Other")
    assigned_device = _device(
        assigned_site,
        name="Assigned router",
        address="192.0.2.10",
    )
    _device(other_site, name="Other router", address="192.0.2.20")
    client = _client_for_role(role, role.value)
    client.force_login(User.objects.get(username=role.value))
    user = User.objects.get(username=role.value)
    user.sites.add(assigned_site)

    response = client.get(reverse("devices:device-list"))

    if role == UserRole.READ_ONLY_VIEWER:
        assert response.status_code == 403
        return

    assert response.status_code == 200
    listed_devices = response.json()["devices"]
    expected_ids = (
        {assigned_device.pk, Device.objects.get(name="Other router").pk}
        if role == UserRole.SUPER_ADMIN
        else {assigned_device.pk}
    )
    assert {device["id"] for device in listed_devices} == expected_ids
    assert all("snmpCommunity" not in device for device in listed_devices)
    assert all(
        "community-secret" not in json.dumps(device) for device in listed_devices
    )
    if role != UserRole.SUPER_ADMIN:
        hidden_detail = client.get(
            reverse(
                "devices:device-detail",
                args=[Device.objects.get(name="Other router").pk],
            )
        )
        assert hidden_detail.status_code == 404


@pytest.mark.parametrize("role", list(UserRole))
def test_device_creation_requires_manage_capability(
    role: UserRole,
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    client = _client_for_role(role, role.value)

    response = client.post(
        reverse("devices:device-list"),
        data=json.dumps(_device_payload(site, name="Router", address="192.0.2.10")),
        content_type="application/json",
    )

    expected_status = 201 if role == UserRole.SUPER_ADMIN else 403
    assert response.status_code == expected_status
    assert Device.objects.count() == (1 if role == UserRole.SUPER_ADMIN else 0)


@pytest.mark.parametrize("role", list(UserRole))
def test_device_update_requires_manage_capability(
    role: UserRole,
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    device = _device(site, name="Router", address="192.0.2.10")
    client = _client_for_role(role, role.value)

    response = client.patch(
        reverse("devices:device-detail", args=[device.pk]),
        data=json.dumps(
            {
                "name": "Updated router",
                "snmpCommunity": DEVICE_SECRET,
            }
        ),
        content_type="application/json",
    )

    expected_status = 200 if role == UserRole.SUPER_ADMIN else 403
    assert response.status_code == expected_status
    device.refresh_from_db()
    assert device.name == (
        "Updated router" if role == UserRole.SUPER_ADMIN else "Router"
    )


def test_device_create_and_edit_encrypt_credentials_and_audit_changes(
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    client = _client_for_role(UserRole.SUPER_ADMIN, "admin")
    csrf_token = _csrf_token(client)
    payload = _device_payload(site, name="Core Router", address="192.0.2.10")

    response = client.post(
        reverse("devices:device-list"),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 201
    result = response.json()
    assert result["name"] == "Core Router"
    assert result["site"]["name"] == "North"
    assert result["hasSnmpCommunity"] is True
    assert DEVICE_SECRET not in json.dumps(result)
    device = Device.objects.get(pk=result["id"])
    assert device.snmp_community == DEVICE_SECRET
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT snmp_community_encrypted FROM devices_device WHERE id = %s",
            [device.pk],
        )
        stored_credential = cursor.fetchone()[0]
    assert stored_credential != DEVICE_SECRET
    assert DEVICE_SECRET not in stored_credential
    assert AuditEvent.objects.filter(
        action="device.created",
        target_type="device",
        target_id=str(device.pk),
    ).exists()

    edit_response = client.patch(
        reverse("devices:device-detail", args=[device.pk]),
        data=json.dumps({"name": "Core Router East", "description": "Primary"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert edit_response.status_code == 200
    assert edit_response.json()["name"] == "Core Router East"
    assert edit_response.json()["hasSnmpCommunity"] is True
    assert DEVICE_SECRET not in json.dumps(edit_response.json())
    device.refresh_from_db()
    assert device.snmp_community == DEVICE_SECRET
    assert AuditEvent.objects.filter(
        action="device.updated",
        target_type="device",
        target_id=str(device.pk),
    ).exists()


@pytest.mark.parametrize("role", list(UserRole))
def test_device_deactivation_requires_manage_capability(role: UserRole) -> None:
    site = Site.objects.create(name="North")
    device = _device(site, name="Router", address="192.0.2.10")
    client = _client_for_role(role, role.value)

    response = client.delete(
        reverse("devices:device-detail", args=[device.pk]),
    )

    assert response.status_code == (204 if role == UserRole.SUPER_ADMIN else 403)
    device.refresh_from_db()
    assert device.is_active is (role != UserRole.SUPER_ADMIN)


def test_device_delete_deactivates_and_preserves_inventory_and_history(
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    device = _device(site, name="Core Router", address="192.0.2.10")
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    client = Client(enforce_csrf_checks=True)
    client.force_login(
        User.objects.create_user(
            username="admin",
            password="Strong-unique-password-512!",
            role=UserRole.SUPER_ADMIN,
        )
    )
    no_csrf = client.delete(reverse("devices:device-detail", args=[device.pk]))
    assert no_csrf.status_code == 403
    device.refresh_from_db()
    assert device.is_active
    csrf_token = _csrf_token(client)

    response = client.delete(
        reverse("devices:device-detail", args=[device.pk]),
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 204
    device.refresh_from_db()
    assert not device.is_active
    assert Device.objects.filter(pk=device.pk).exists()
    assert Interface.objects.filter(pk=interface.pk).exists()
    assert (
        AuditEvent.objects.filter(
            action="device.deactivated",
            target_type="device",
            target_id=str(device.pk),
        ).count()
        == 1
    )

    repeated = client.delete(
        reverse("devices:device-detail", args=[device.pk]),
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert repeated.status_code == 204
    assert (
        AuditEvent.objects.filter(
            action="device.deactivated",
            target_type="device",
            target_id=str(device.pk),
        ).count()
        == 1
    )


def test_v3_device_create_encrypts_all_credentials_and_returns_no_secrets(
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    client = _client_for_role(UserRole.SUPER_ADMIN, "v3-admin")
    csrf_token = _csrf_token(client)
    auth_secret = "v3-auth-secret-not-for-api"
    privacy_secret = "v3-privacy-secret-not-for-api"
    payload = {
        "siteId": site.pk,
        "name": "SNMPv3 router",
        "managementAddress": "192.0.2.31",
        "snmpVersion": "v3",
        "snmpPort": 161,
        "snmpUsername": "monitor-user",
        "snmpAuthProtocol": "sha256",
        "snmpAuthKey": auth_secret,
        "snmpPrivacyProtocol": "aes128",
        "snmpPrivacyKey": privacy_secret,
    }

    response = client.post(
        reverse("devices:device-list"),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 201
    result = response.json()
    assert result["snmpVersion"] == "v3"
    assert result["hasSnmpAuthKey"] is True
    assert result["hasSnmpPrivacyKey"] is True
    assert "snmpAuthKey" not in result
    assert "snmpPrivacyKey" not in result
    assert auth_secret not in json.dumps(result)
    assert privacy_secret not in json.dumps(result)

    device = Device.objects.get(pk=result["id"])
    assert device.snmp_auth_key == auth_secret
    assert device.snmp_privacy_key == privacy_secret
    assert auth_secret not in device.snmp_auth_key_encrypted
    assert privacy_secret not in device.snmp_privacy_key_encrypted


def test_device_mutations_require_csrf_and_reject_invalid_or_duplicate_data(
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    client = Client(enforce_csrf_checks=True)
    client.force_login(
        User.objects.create_user(
            username="admin",
            password="Strong-unique-password-512!",
            role=UserRole.SUPER_ADMIN,
        )
    )
    payload = _device_payload(site, name="Core Router", address="192.0.2.10")

    no_csrf = client.post(
        reverse("devices:device-list"),
        data=json.dumps(payload),
        content_type="application/json",
    )
    assert no_csrf.status_code == 403

    csrf_token = _csrf_token(client)
    invalid_address = client.post(
        reverse("devices:device-list"),
        data=json.dumps({**payload, "managementAddress": "not-an-address"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert invalid_address.status_code == 400
    assert "managementAddress" in invalid_address.json()

    created = client.post(
        reverse("devices:device-list"),
        data=json.dumps(payload),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert created.status_code == 201

    duplicate = client.post(
        reverse("devices:device-list"),
        data=json.dumps({**payload, "managementAddress": "192.0.2.11"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert duplicate.status_code == 400
    assert "name" in duplicate.json()

    duplicate_address = client.post(
        reverse("devices:device-list"),
        data=json.dumps(
            {
                **payload,
                "name": "Another router",
                "managementAddress": "192.0.2.10",
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert duplicate_address.status_code == 400
    assert "managementAddress" in duplicate_address.json()
    assert Device.objects.count() == 1
