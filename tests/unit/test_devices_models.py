from pathlib import Path

import pytest
from apps.accounts.models import Site
from apps.devices.crypto import decrypt_device_credential, encrypt_device_credential
from apps.devices.models import Device, Interface, SNMPVersion
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError

pytestmark = pytest.mark.django_db


@pytest.fixture
def device_encryption_key(monkeypatch: pytest.MonkeyPatch) -> str:
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", key)
    return key


def _create_device(site: Site, *, name: str, address: str) -> Device:
    return Device.objects.create(
        site=site,
        name=name,
        management_address=address,
    )


def test_device_credentials_are_encrypted_at_rest_and_decrypted_on_read(
    device_encryption_key: str,
) -> None:
    site = Site.objects.create(name="North")
    device = Device.objects.create(
        site=site,
        name="core-router",
        management_address="192.0.2.10",
        snmp_version=SNMPVersion.V3,
        snmp_username="poller",
        snmp_auth_protocol="sha256",
        snmp_auth_key="auth-secret",
        snmp_privacy_protocol="aes128",
        snmp_privacy_key="privacy-secret",
        snmp_community="community-secret",
    )

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT snmp_community_encrypted,
                   snmp_auth_key_encrypted,
                   snmp_privacy_key_encrypted
            FROM devices_device
            WHERE id = %s
            """,
            [device.pk],
        )
        stored_values = cursor.fetchone()

    assert stored_values is not None
    expected_values = ("community-secret", "auth-secret", "privacy-secret")
    for encrypted, expected in zip(stored_values, expected_values, strict=True):
        assert encrypted != expected
        assert expected not in encrypted
        assert decrypt_device_credential(encrypted) == expected

    device.refresh_from_db()
    assert device.snmp_community == "community-secret"
    assert device.snmp_auth_key == "auth-secret"
    assert device.snmp_privacy_key == "privacy-secret"
    assert device.snmp_username == "poller"


def test_empty_device_credentials_do_not_require_the_encryption_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE", raising=False)
    site = Site.objects.create(name="North")

    device = _create_device(site, name="router", address="192.0.2.10")

    assert device.snmp_community == ""
    assert device.snmp_auth_key == ""
    assert device.snmp_privacy_key == ""


def test_device_encryption_key_loads_from_a_mounted_secret_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    key = Fernet.generate_key().decode("ascii")
    key_file = tmp_path / "device_key"
    key_file.write_text(key, encoding="ascii")
    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE", str(key_file))
    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", "ignored-environment-value")

    encrypted = encrypt_device_credential("community-secret")

    assert decrypt_device_credential(encrypted) == "community-secret"


def test_wrong_or_invalid_encryption_key_fails_explicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY_FILE", raising=False)
    with pytest.raises(ImproperlyConfigured, match="must be set"):
        encrypt_device_credential("community-secret")

    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", "not-a-fernet-key")
    with pytest.raises(ImproperlyConfigured, match="valid Fernet key"):
        encrypt_device_credential("community-secret")

    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("DEVICE_CREDENTIAL_ENCRYPTION_KEY", key)
    site = Site.objects.create(name="North")
    device = Device.objects.create(
        site=site,
        name="router",
        management_address="192.0.2.10",
        snmp_community="community-secret",
    )
    monkeypatch.setenv(
        "DEVICE_CREDENTIAL_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    device.refresh_from_db()

    with pytest.raises(ImproperlyConfigured, match="cannot decrypt"):
        _ = device.snmp_community
    with pytest.raises(ImproperlyConfigured, match="cannot decrypt"):
        decrypt_device_credential("invalid-ciphertext-Ω")


def test_device_identity_is_unique_within_a_site_and_scoped_between_sites() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    _create_device(site, name="router", address="192.0.2.10")

    with pytest.raises(IntegrityError), transaction.atomic():
        _create_device(site, name="ROUTER", address="192.0.2.11")
    with pytest.raises(IntegrityError), transaction.atomic():
        _create_device(site, name="second-router", address="192.0.2.10")

    same_address_elsewhere = _create_device(
        other_site,
        name="router",
        address="192.0.2.10",
    )
    assert same_address_elsewhere.site == other_site


def test_interface_index_is_unique_per_device_and_device_delete_cascades() -> None:
    site = Site.objects.create(name="North")
    device = _create_device(site, name="router", address="192.0.2.10")
    other_device = _create_device(site, name="switch", address="192.0.2.11")
    interface = Interface.objects.create(
        device=device,
        if_index=1,
        name="GigabitEthernet0/1",
        if_type=6,
        speed_bps=1_000_000_000,
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        Interface.objects.create(device=device, if_index=1, name="duplicate")
    other_device_interface = Interface.objects.create(
        device=other_device,
        if_index=1,
        name="GigabitEthernet0/1",
    )

    device.delete()

    assert not Interface.objects.filter(pk=interface.pk).exists()
    assert Interface.objects.filter(pk=other_device_interface.pk).exists()


def test_site_cannot_be_deleted_while_devices_reference_it() -> None:
    site = Site.objects.create(name="North")
    _create_device(site, name="router", address="192.0.2.10")

    with pytest.raises(ProtectedError):
        site.delete()
