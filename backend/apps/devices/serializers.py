from apps.accounts.models import Site
from apps.accounts.user_serializers import SiteSummarySerializer
from apps.devices.models import Device, Interface, SNMPVersion
from rest_framework import serializers


class DeviceSerializer(serializers.ModelSerializer):
    site = SiteSummarySerializer(read_only=True)
    managementAddress = serializers.IPAddressField(
        source="management_address",
        read_only=True,
    )
    snmpVersion = serializers.CharField(source="snmp_version", read_only=True)
    snmpPort = serializers.IntegerField(source="snmp_port", read_only=True)
    snmpUsername = serializers.CharField(source="snmp_username", read_only=True)
    snmpAuthProtocol = serializers.CharField(
        source="snmp_auth_protocol",
        read_only=True,
    )
    snmpPrivacyProtocol = serializers.CharField(
        source="snmp_privacy_protocol",
        read_only=True,
    )
    sysObjectId = serializers.CharField(source="sys_object_id", read_only=True)
    vendor = serializers.CharField(read_only=True)
    model = serializers.CharField(read_only=True)
    deviceType = serializers.CharField(source="device_type", read_only=True)
    discoveryTemplate = serializers.CharField(
        source="discovery_template",
        read_only=True,
    )
    isActive = serializers.BooleanField(source="is_active", read_only=True)
    hasSnmpCommunity = serializers.SerializerMethodField()
    hasSnmpAuthKey = serializers.SerializerMethodField()
    hasSnmpPrivacyKey = serializers.SerializerMethodField()
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = Device
        fields = (
            "id",
            "name",
            "site",
            "managementAddress",
            "snmpVersion",
            "snmpPort",
            "snmpUsername",
            "snmpAuthProtocol",
            "snmpPrivacyProtocol",
            "sysObjectId",
            "vendor",
            "model",
            "deviceType",
            "discoveryTemplate",
            "description",
            "isActive",
            "hasSnmpCommunity",
            "hasSnmpAuthKey",
            "hasSnmpPrivacyKey",
            "createdAt",
            "updatedAt",
        )

    def get_hasSnmpCommunity(self, obj: Device) -> bool:
        return bool(obj.snmp_community_encrypted)

    def get_hasSnmpAuthKey(self, obj: Device) -> bool:
        return bool(obj.snmp_auth_key_encrypted)

    def get_hasSnmpPrivacyKey(self, obj: Device) -> bool:
        return bool(obj.snmp_privacy_key_encrypted)


class InterfaceSummarySerializer(serializers.ModelSerializer):
    ifIndex = serializers.IntegerField(source="if_index", read_only=True)
    ifType = serializers.IntegerField(source="if_type", read_only=True)
    speedBps = serializers.IntegerField(source="speed_bps", read_only=True)
    macAddress = serializers.CharField(source="mac_address", read_only=True)

    class Meta:
        model = Interface
        fields = (
            "id",
            "ifIndex",
            "name",
            "description",
            "alias",
            "ifType",
            "speedBps",
            "macAddress",
        )


class DeviceWriteSerializer(serializers.Serializer):
    siteId = serializers.PrimaryKeyRelatedField(
        source="site",
        queryset=Site.objects.none(),
    )
    name = serializers.CharField(max_length=120)
    managementAddress = serializers.IPAddressField(
        source="management_address",
        protocol="both",
    )
    snmpVersion = serializers.ChoiceField(
        source="snmp_version",
        choices=SNMPVersion.choices,
    )
    snmpPort = serializers.IntegerField(
        source="snmp_port",
        min_value=1,
        max_value=65535,
    )
    snmpCommunity = serializers.CharField(
        source="snmp_community",
        max_length=1024,
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        write_only=True,
    )
    snmpUsername = serializers.CharField(
        source="snmp_username",
        max_length=150,
        required=False,
        allow_blank=True,
    )
    snmpAuthProtocol = serializers.CharField(
        source="snmp_auth_protocol",
        max_length=16,
        required=False,
        allow_blank=True,
    )
    snmpAuthKey = serializers.CharField(
        source="snmp_auth_key",
        max_length=1024,
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        write_only=True,
    )
    snmpPrivacyProtocol = serializers.CharField(
        source="snmp_privacy_protocol",
        max_length=16,
        required=False,
        allow_blank=True,
    )
    snmpPrivacyKey = serializers.CharField(
        source="snmp_privacy_key",
        max_length=1024,
        required=False,
        allow_blank=True,
        trim_whitespace=False,
        write_only=True,
    )
    description = serializers.CharField(required=False, allow_blank=True)
    isActive = serializers.BooleanField(source="is_active", required=False)

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        accessible_sites = self.context["accessible_sites"]
        self.fields["siteId"].queryset = accessible_sites

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        current = self.instance
        site = attrs.get("site", current.site if current else None)
        name = attrs.get("name", current.name if current else "")
        address = attrs.get(
            "management_address",
            current.management_address if current else "",
        )
        version = attrs.get(
            "snmp_version",
            current.snmp_version if current else SNMPVersion.V2C,
        )
        community_is_set = (
            bool(attrs["snmp_community"])
            if "snmp_community" in attrs
            else bool(current and current.snmp_community_encrypted)
        )
        username = attrs.get(
            "snmp_username",
            current.snmp_username if current else "",
        )

        errors: dict[str, str] = {}
        if version == SNMPVersion.V2C and not community_is_set:
            errors["snmpCommunity"] = "A community string is required for SNMPv2c."
        if version == SNMPVersion.V3 and not username:
            errors["snmpUsername"] = "A username is required for SNMPv3."

        if site is not None:
            duplicates = Device.objects.filter(site=site)
            if current is not None:
                duplicates = duplicates.exclude(pk=current.pk)
            if name and duplicates.filter(name__iexact=name).exists():
                errors["name"] = "A device with this name already exists at the site."
            if address and duplicates.filter(management_address=address).exists():
                errors["managementAddress"] = (
                    "A device with this address already exists at the site."
                )
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def create(self, validated_data: dict[str, object]) -> Device:
        return self._save_device(Device(), validated_data)

    def update(
        self,
        instance: Device,
        validated_data: dict[str, object],
    ) -> Device:
        return self._save_device(instance, validated_data)

    @staticmethod
    def _save_device(
        instance: Device,
        validated_data: dict[str, object],
    ) -> Device:
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        return instance
