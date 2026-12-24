from apps.accounts.models import Site
from apps.devices.crypto import decrypt_device_credential, encrypt_device_credential
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower


class SNMPVersion(models.TextChoices):
    V2C = "v2c", "SNMPv2c"
    V3 = "v3", "SNMPv3"


class Device(models.Model):
    site = models.ForeignKey(
        Site,
        on_delete=models.PROTECT,
        related_name="devices",
    )
    name = models.CharField(max_length=120)
    management_address = models.GenericIPAddressField(unpack_ipv4=True)
    snmp_version = models.CharField(
        max_length=8,
        choices=SNMPVersion.choices,
        default=SNMPVersion.V2C,
    )
    snmp_port = models.PositiveIntegerField(
        default=161,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
    )
    snmp_community_encrypted = models.TextField(blank=True, editable=False)
    snmp_username = models.CharField(max_length=150, blank=True)
    snmp_auth_protocol = models.CharField(max_length=16, blank=True)
    snmp_auth_key_encrypted = models.TextField(blank=True, editable=False)
    snmp_privacy_protocol = models.CharField(max_length=16, blank=True)
    snmp_privacy_key_encrypted = models.TextField(blank=True, editable=False)
    description = models.TextField(blank=True)
    sys_object_id = models.CharField(max_length=255, blank=True)
    system_description = models.TextField(blank=True)
    vendor = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=120, blank=True)
    device_type = models.CharField(max_length=32, blank=True)
    discovery_template = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "site",
                name="devices_site_name_ci",
            ),
            models.UniqueConstraint(
                fields=("site", "management_address"),
                name="devices_site_address",
            ),
        ]

    @property
    def snmp_community(self) -> str:
        return decrypt_device_credential(self.snmp_community_encrypted)

    @snmp_community.setter
    def snmp_community(self, value: str) -> None:
        self.snmp_community_encrypted = encrypt_device_credential(value)

    @property
    def snmp_auth_key(self) -> str:
        return decrypt_device_credential(self.snmp_auth_key_encrypted)

    @snmp_auth_key.setter
    def snmp_auth_key(self, value: str) -> None:
        self.snmp_auth_key_encrypted = encrypt_device_credential(value)

    @property
    def snmp_privacy_key(self) -> str:
        return decrypt_device_credential(self.snmp_privacy_key_encrypted)

    @snmp_privacy_key.setter
    def snmp_privacy_key(self, value: str) -> None:
        self.snmp_privacy_key_encrypted = encrypt_device_credential(value)

    def __str__(self) -> str:
        return self.name


class Interface(models.Model):
    device = models.ForeignKey(
        Device,
        on_delete=models.CASCADE,
        related_name="interfaces",
    )
    if_index = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    alias = models.CharField(max_length=255, blank=True)
    if_type = models.PositiveIntegerField(null=True, blank=True)
    speed_bps = models.PositiveBigIntegerField(null=True, blank=True)
    mac_address = models.CharField(max_length=17, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["if_index"]
        constraints = [
            models.UniqueConstraint(
                fields=("device", "if_index"),
                name="devices_if_dev_index_uniq",
            )
        ]

    def __str__(self) -> str:
        return f"{self.device.name}: {self.name}"
