from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import NotSupportedError, models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from apps.accounts.models import Site
from apps.devices.models import Device, Interface


class AlertSeverity(models.TextChoices):
    CRITICAL = "critical", "Critical"
    MAJOR = "major", "Major"
    MINOR = "minor", "Minor"
    WARNING = "warning", "Warning"
    INFO = "info", "Info"


class AlertState(models.TextChoices):
    OPEN = "open", "Open"
    ACKNOWLEDGED = "acknowledged", "Acknowledged"
    RESOLVED = "resolved", "Resolved"


class AlertEmailEvent(models.TextChoices):
    OPENED = "opened", "Opened"
    RESOLVED = "resolved", "Resolved"


class AlertEmailStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SENDING = "sending", "Sending"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"


class AlertTelegramEvent(models.TextChoices):
    OPENED = "opened", "Opened"
    ACKNOWLEDGED = "acknowledged", "Acknowledged"
    RESOLVED = "resolved", "Resolved"


class AlertTelegramStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SENDING = "sending", "Sending"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


class AlertOperator(models.TextChoices):
    GREATER_THAN = "gt", "Greater than"
    GREATER_THAN_OR_EQUAL = "gte", "Greater than or equal"
    LESS_THAN = "lt", "Less than"
    LESS_THAN_OR_EQUAL = "lte", "Less than or equal"
    EQUAL = "eq", "Equal"
    NOT_EQUAL = "ne", "Not equal"


class AlertRule(models.Model):
    site = models.ForeignKey(
        Site,
        on_delete=models.PROTECT,
        related_name="alert_rules",
    )
    device = models.ForeignKey(
        Device,
        on_delete=models.PROTECT,
        related_name="alert_rules",
        null=True,
        blank=True,
    )
    interface = models.ForeignKey(
        Interface,
        on_delete=models.PROTECT,
        related_name="alert_rules",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    metric = models.CharField(
        max_length=128,
        validators=[
            RegexValidator(
                r"^[A-Za-z][A-Za-z0-9_.-]*$",
                "Use a metric identifier containing letters, numbers, dots, "
                "underscores, or hyphens.",
            )
        ],
    )
    operator = models.CharField(max_length=3, choices=AlertOperator.choices)
    threshold = models.DecimalField(max_digits=20, decimal_places=6)
    duration_seconds = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(86_400)],
    )
    severity = models.CharField(
        max_length=8,
        choices=AlertSeverity.choices,
        default=AlertSeverity.WARNING,
    )
    is_enabled = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="created_alert_rules",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["site__name", "name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "site",
                name="alerts_rule_site_name_ci",
            )
        ]
        indexes = [
            models.Index(
                fields=("site", "is_enabled"),
                name="alerts_rule_site_enabled_idx",
            )
        ]

    def clean(self) -> None:
        super().clean()
        errors = {}
        if self.device_id and self.device.site_id != self.site_id:
            errors["device"] = "The device must belong to the selected site."
        if self.interface_id:
            if self.interface.device.site_id != self.site_id:
                errors["interface"] = "The interface must belong to the selected site."
            if self.device_id and self.interface.device_id != self.device_id:
                errors["interface"] = (
                    "The interface must belong to the selected device."
                )
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.name


class Alert(models.Model):
    site = models.ForeignKey(
        Site,
        on_delete=models.PROTECT,
        related_name="alerts",
    )
    rule = models.ForeignKey(
        AlertRule,
        on_delete=models.SET_NULL,
        related_name="alerts",
        null=True,
        blank=True,
    )
    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        related_name="alerts",
        null=True,
        blank=True,
    )
    interface = models.ForeignKey(
        Interface,
        on_delete=models.SET_NULL,
        related_name="alerts",
        null=True,
        blank=True,
    )
    deduplication_key = models.CharField(max_length=255)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    severity = models.CharField(max_length=8, choices=AlertSeverity.choices)
    state = models.CharField(
        max_length=16,
        choices=AlertState.choices,
        default=AlertState.OPEN,
    )
    triggered_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    recovery_started_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="acknowledged_alerts",
        null=True,
        blank=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="resolved_alerts",
        null=True,
        blank=True,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-triggered_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=("deduplication_key",),
                condition=Q(state__in=(AlertState.OPEN, AlertState.ACKNOWLEDGED)),
                name="alerts_one_active_fingerprint",
            )
        ]
        indexes = [
            models.Index(
                fields=("site", "state", "-triggered_at"),
                name="alerts_site_state_time_idx",
            )
        ]

    def clean(self) -> None:
        super().clean()
        errors = {}
        if self.device_id and self.device.site_id != self.site_id:
            errors["device"] = "The device must belong to the selected site."
        if self.interface_id:
            if self.interface.device.site_id != self.site_id:
                errors["interface"] = "The interface must belong to the selected site."
            if self.device_id and self.interface.device_id != self.device_id:
                errors["interface"] = (
                    "The interface must belong to the selected device."
                )
        if self.rule_id and self.rule.site_id != self.site_id:
            errors["rule"] = "The rule must belong to the selected site."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.title


class AlertRuleEvaluation(models.Model):
    rule = models.ForeignKey(
        AlertRule,
        on_delete=models.CASCADE,
        related_name="evaluations",
    )
    device = models.ForeignKey(
        Device,
        on_delete=models.CASCADE,
        related_name="alert_rule_evaluations",
    )
    interface = models.ForeignKey(
        Interface,
        on_delete=models.CASCADE,
        related_name="alert_rule_evaluations",
        null=True,
        blank=True,
    )
    condition_started_at = models.DateTimeField(null=True, blank=True)
    last_observed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("rule", "device"),
                condition=Q(interface__isnull=True),
                name="alerts_eval_rule_device_no_if",
            ),
            models.UniqueConstraint(
                fields=("rule", "device", "interface"),
                condition=Q(interface__isnull=False),
                name="alerts_eval_rule_device_if",
            ),
        ]


class AlertHistoryQuerySet(models.QuerySet):
    def update(self, **kwargs: object) -> int:
        raise NotSupportedError("Alert history is append-only.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise NotSupportedError("Alert history is append-only.")


class AlertHistory(models.Model):
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="history",
    )
    from_state = models.CharField(
        max_length=16,
        choices=AlertState.choices,
        blank=True,
    )
    to_state = models.CharField(max_length=16, choices=AlertState.choices)
    occurred_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="alert_history_entries",
        null=True,
        blank=True,
    )
    message = models.TextField(blank=True)

    objects = AlertHistoryQuerySet.as_manager()

    class Meta:
        ordering = ["occurred_at", "pk"]

    def save(self, *args: object, **kwargs: object) -> None:
        if not self._state.adding:
            raise ValidationError("Alert history is append-only.")
        if kwargs.get("force_update") or kwargs.get("update_fields") is not None:
            raise ValidationError("Alert history is append-only.")
        if self.pk is not None and type(self)._base_manager.filter(pk=self.pk).exists():
            raise ValidationError("Alert history is append-only.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        raise ValidationError("Alert history is append-only.")

    def __str__(self) -> str:
        return (
            f"{self.alert}: {self.to_state} at {self.occurred_at:%Y-%m-%d %H:%M:%S %Z}"
        )


class AlertEmailDelivery(models.Model):
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="email_deliveries",
    )
    event = models.CharField(max_length=8, choices=AlertEmailEvent.choices)
    recipient = models.EmailField(max_length=254)
    subject = models.CharField(max_length=254)
    body = models.TextField()
    status = models.CharField(
        max_length=8,
        choices=AlertEmailStatus.choices,
        default=AlertEmailStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(
        default=timezone.now,
        null=True,
        blank=True,
    )
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=("alert", "event", "recipient"),
                name="alerts_email_event_recipient_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=("status", "next_attempt_at"),
                name="alerts_email_due_idx",
            )
        ]


class AlertTelegramDelivery(models.Model):
    alert = models.ForeignKey(
        Alert,
        on_delete=models.PROTECT,
        related_name="telegram_deliveries",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="telegram_alert_deliveries",
        null=True,
        blank=True,
    )
    event = models.CharField(max_length=12, choices=AlertTelegramEvent.choices)
    body = models.TextField()
    telegram_message_id = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(
        max_length=9,
        choices=AlertTelegramStatus.choices,
        default=AlertTelegramStatus.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(
        default=timezone.now,
        null=True,
        blank=True,
    )
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=("alert", "event", "user"),
                name="alerts_telegram_event_user_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=("status", "next_attempt_at"),
                name="alerts_telegram_due_idx",
            )
        ]
