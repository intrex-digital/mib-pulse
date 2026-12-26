from rest_framework import serializers

from apps.accounts.models import Site
from apps.alerts.models import (
    Alert,
    AlertEmailDelivery,
    AlertHistory,
    AlertRule,
    AlertTelegramDelivery,
)
from apps.devices.models import Device, Interface


class AlertRuleSerializer(serializers.ModelSerializer):
    siteId = serializers.IntegerField(source="site_id", read_only=True)
    siteName = serializers.CharField(source="site.name", read_only=True)
    deviceId = serializers.IntegerField(source="device_id", read_only=True)
    deviceName = serializers.CharField(
        source="device.name",
        read_only=True,
        allow_null=True,
    )
    interfaceId = serializers.IntegerField(source="interface_id", read_only=True)
    interfaceName = serializers.CharField(
        source="interface.name",
        read_only=True,
        allow_null=True,
    )
    durationSeconds = serializers.IntegerField(
        source="duration_seconds", read_only=True
    )
    isEnabled = serializers.BooleanField(source="is_enabled", read_only=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = AlertRule
        fields = (
            "id",
            "siteId",
            "siteName",
            "deviceId",
            "deviceName",
            "interfaceId",
            "interfaceName",
            "name",
            "description",
            "metric",
            "operator",
            "threshold",
            "durationSeconds",
            "severity",
            "isEnabled",
            "createdAt",
            "updatedAt",
        )


class AlertRuleWriteSerializer(serializers.ModelSerializer):
    siteId = serializers.PrimaryKeyRelatedField(
        source="site",
        queryset=Site.objects.none(),
    )
    deviceId = serializers.PrimaryKeyRelatedField(
        source="device",
        queryset=Device.objects.none(),
        required=False,
        allow_null=True,
    )
    interfaceId = serializers.PrimaryKeyRelatedField(
        source="interface",
        queryset=Interface.objects.none(),
        required=False,
        allow_null=True,
    )
    metric = serializers.RegexField(r"^[A-Za-z][A-Za-z0-9_.-]*$", max_length=128)
    durationSeconds = serializers.IntegerField(
        source="duration_seconds",
        min_value=0,
        max_value=86_400,
        required=False,
    )
    isEnabled = serializers.BooleanField(source="is_enabled", required=False)

    class Meta:
        model = AlertRule
        fields = (
            "siteId",
            "deviceId",
            "interfaceId",
            "name",
            "description",
            "metric",
            "operator",
            "threshold",
            "durationSeconds",
            "severity",
            "isEnabled",
        )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        sites = self.context["accessible_sites"].filter(is_active=True)
        self.fields["siteId"].queryset = sites
        self.fields["deviceId"].queryset = Device.objects.filter(site__in=sites)
        self.fields["interfaceId"].queryset = Interface.objects.filter(
            device__site__in=sites
        )

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        current = self.instance
        site = attrs.get("site", current.site if current else None)
        device = attrs.get("device", current.device if current else None)
        interface = attrs.get("interface", current.interface if current else None)
        name = attrs.get("name", current.name if current else "")

        if interface is not None and device is None:
            device = interface.device
            attrs["device"] = device
        errors = {}
        if device is not None:
            if site is not None and device.site_id != site.pk:
                errors["deviceId"] = "The device must belong to the selected site."
            if not device.is_active:
                errors["deviceId"] = "Alert rules cannot target an inactive device."
        if interface is not None:
            if site is not None and interface.device.site_id != site.pk:
                errors["interfaceId"] = (
                    "The interface must belong to the selected site."
                )
            if device is not None and interface.device_id != device.pk:
                errors["interfaceId"] = (
                    "The interface must belong to the selected device."
                )
        if site is not None and name:
            duplicates = AlertRule.objects.filter(site=site, name__iexact=name)
            if current is not None:
                duplicates = duplicates.exclude(pk=current.pk)
            if duplicates.exists():
                errors["name"] = (
                    "An alert rule with this name already exists at the site."
                )
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class AlertEmailDeliverySerializer(serializers.ModelSerializer):
    lastError = serializers.CharField(source="last_error", read_only=True)
    nextAttemptAt = serializers.DateTimeField(
        source="next_attempt_at",
        read_only=True,
        allow_null=True,
    )
    sentAt = serializers.DateTimeField(
        source="sent_at", read_only=True, allow_null=True
    )

    class Meta:
        model = AlertEmailDelivery
        fields = (
            "event",
            "status",
            "attempts",
            "lastError",
            "nextAttemptAt",
            "sentAt",
        )


class AlertTelegramDeliverySerializer(serializers.ModelSerializer):
    lastError = serializers.CharField(source="last_error", read_only=True)
    nextAttemptAt = serializers.DateTimeField(
        source="next_attempt_at",
        read_only=True,
        allow_null=True,
    )
    sentAt = serializers.DateTimeField(
        source="sent_at",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = AlertTelegramDelivery
        fields = (
            "event",
            "status",
            "attempts",
            "lastError",
            "nextAttemptAt",
            "sentAt",
        )


class AlertSerializer(serializers.ModelSerializer):
    siteId = serializers.IntegerField(source="site_id", read_only=True)
    siteName = serializers.CharField(source="site.name", read_only=True)
    ruleId = serializers.IntegerField(source="rule_id", read_only=True)
    ruleName = serializers.CharField(
        source="rule.name",
        read_only=True,
        allow_null=True,
    )
    deviceId = serializers.IntegerField(source="device_id", read_only=True)
    deviceName = serializers.CharField(
        source="device.name",
        read_only=True,
        allow_null=True,
    )
    interfaceId = serializers.IntegerField(source="interface_id", read_only=True)
    interfaceName = serializers.CharField(
        source="interface.name",
        read_only=True,
        allow_null=True,
    )
    triggeredAt = serializers.DateTimeField(source="triggered_at", read_only=True)
    lastSeenAt = serializers.DateTimeField(source="last_seen_at", read_only=True)
    acknowledgedAt = serializers.DateTimeField(
        source="acknowledged_at",
        read_only=True,
    )
    resolvedAt = serializers.DateTimeField(source="resolved_at", read_only=True)
    emailDeliveries = AlertEmailDeliverySerializer(
        source="email_deliveries",
        many=True,
        read_only=True,
    )
    telegramDeliveries = AlertTelegramDeliverySerializer(
        source="telegram_deliveries",
        many=True,
        read_only=True,
    )

    class Meta:
        model = Alert
        fields = (
            "id",
            "siteId",
            "siteName",
            "ruleId",
            "ruleName",
            "deviceId",
            "deviceName",
            "interfaceId",
            "interfaceName",
            "title",
            "message",
            "severity",
            "state",
            "triggeredAt",
            "lastSeenAt",
            "acknowledgedAt",
            "resolvedAt",
            "emailDeliveries",
            "telegramDeliveries",
        )


class AlertHistorySerializer(serializers.ModelSerializer):
    fromState = serializers.CharField(source="from_state", read_only=True)
    toState = serializers.CharField(source="to_state", read_only=True)
    occurredAt = serializers.DateTimeField(source="occurred_at", read_only=True)
    actorUsername = serializers.CharField(
        source="actor.username",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = AlertHistory
        fields = (
            "id",
            "fromState",
            "toState",
            "occurredAt",
            "actorUsername",
            "message",
        )


__all__ = [
    "AlertHistorySerializer",
    "AlertEmailDeliverySerializer",
    "AlertRuleSerializer",
    "AlertRuleWriteSerializer",
    "AlertSerializer",
    "AlertTelegramDeliverySerializer",
]
