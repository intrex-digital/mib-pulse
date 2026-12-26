from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Site, User
from apps.alerts.email_delivery import enqueue_alert_email
from apps.alerts.models import (
    Alert,
    AlertEmailEvent,
    AlertHistory,
    AlertRule,
    AlertRuleEvaluation,
    AlertSeverity,
    AlertState,
    AlertTelegramEvent,
)
from apps.alerts.telegram_delivery import (
    enqueue_alert_telegram,
    enqueue_alert_telegram_acknowledgement,
)
from apps.audit.services import record_event
from apps.devices.models import Device, Interface

ACTIVE_STATES = (AlertState.OPEN, AlertState.ACKNOWLEDGED)
_ALLOWED_TRANSITIONS = {
    AlertState.OPEN: {AlertState.ACKNOWLEDGED, AlertState.RESOLVED},
    AlertState.ACKNOWLEDGED: {AlertState.RESOLVED},
    AlertState.RESOLVED: set(),
}


class InvalidAlertTransition(ValueError):
    pass


def create_alert(
    *,
    deduplication_key: str,
    title: str,
    site: Site,
    severity: str | None = None,
    message: str = "",
    rule: AlertRule | None = None,
    device: Device | None = None,
    interface: Interface | None = None,
    actor: User | None = None,
    observed_at: datetime | None = None,
) -> tuple[Alert, bool]:
    if interface is not None and device is None:
        device = interface.device

    with transaction.atomic():
        existing = (
            Alert.objects.select_for_update()
            .filter(deduplication_key=deduplication_key, state__in=ACTIVE_STATES)
            .first()
        )
        if existing is not None:
            seen_at = observed_at or timezone.now()
            if observed_at is not None and seen_at <= existing.last_seen_at:
                return existing, False
            existing.last_seen_at = seen_at
            existing.save(update_fields=("last_seen_at", "updated_at"))
            return existing, False

        alert = Alert(
            deduplication_key=deduplication_key,
            title=title,
            message=message,
            site=site,
            rule=rule,
            device=device,
            interface=interface,
            severity=severity or (rule.severity if rule else AlertSeverity.WARNING),
            last_seen_at=observed_at or timezone.now(),
        )
        alert.full_clean(validate_unique=False, validate_constraints=False)
        try:
            with transaction.atomic():
                alert.save()
        except IntegrityError:
            existing = (
                Alert.objects.select_for_update()
                .filter(
                    deduplication_key=deduplication_key,
                    state__in=ACTIVE_STATES,
                )
                .first()
            )
            if existing is None:
                raise
            seen_at = observed_at or timezone.now()
            if observed_at is not None and seen_at <= existing.last_seen_at:
                return existing, False
            existing.last_seen_at = seen_at
            existing.save(update_fields=("last_seen_at", "updated_at"))
            return existing, False

        AlertHistory.objects.create(
            alert=alert,
            to_state=AlertState.OPEN,
            actor=actor,
            message=message,
        )
        record_event(
            action="alert.opened",
            actor=actor,
            target_type="alert",
            target_id=alert.pk,
            target_label=alert.title,
            details={"severity": alert.severity, "state": alert.state},
        )
        enqueue_alert_email(alert, AlertEmailEvent.OPENED, event_message=message)
        enqueue_alert_telegram(
            alert,
            AlertTelegramEvent.OPENED,
            event_message=message,
        )
        return alert, True


def transition_alert(
    alert_id: int,
    to_state: str,
    *,
    actor: User | None = None,
    message: str = "",
) -> Alert:
    if to_state not in AlertState.values:
        raise InvalidAlertTransition(f"Unsupported alert state: {to_state}.")

    with transaction.atomic():
        alert = Alert.objects.select_for_update().get(pk=alert_id)
        from_state = alert.state
        if to_state == from_state:
            return alert
        if to_state not in _ALLOWED_TRANSITIONS[from_state]:
            raise InvalidAlertTransition(
                f"Cannot transition an alert from {from_state} to {to_state}."
            )

        now = timezone.now()
        alert.state = to_state
        update_fields = ["state", "updated_at"]
        if to_state == AlertState.ACKNOWLEDGED:
            alert.acknowledged_at = now
            alert.acknowledged_by = actor
            update_fields.extend(("acknowledged_at", "acknowledged_by"))
        elif to_state == AlertState.RESOLVED:
            alert.resolved_at = now
            alert.resolved_by = actor
            update_fields.extend(("resolved_at", "resolved_by"))
        alert.save(update_fields=update_fields)
        AlertHistory.objects.create(
            alert=alert,
            from_state=from_state,
            to_state=to_state,
            actor=actor,
            message=message,
        )
        record_event(
            action=f"alert.{to_state}",
            actor=actor,
            target_type="alert",
            target_id=alert.pk,
            target_label=alert.title,
            details={"fromState": from_state, "toState": to_state},
        )
        if to_state == AlertState.ACKNOWLEDGED:
            enqueue_alert_telegram_acknowledgement(alert, actor=actor)
        elif to_state == AlertState.RESOLVED:
            enqueue_alert_email(
                alert,
                AlertEmailEvent.RESOLVED,
                event_message=message,
            )
            enqueue_alert_telegram(
                alert,
                AlertTelegramEvent.RESOLVED,
                event_message=message,
            )
        return alert


def reset_alert_rule(
    rule: AlertRule,
    *,
    actor: User | None = None,
    message: str = "The alert rule changed; its previous condition was cleared.",
) -> None:
    with transaction.atomic():
        AlertRuleEvaluation.objects.filter(rule=rule).delete()
        alerts = Alert.objects.select_for_update().filter(
            rule=rule,
            state__in=ACTIVE_STATES,
        )
        for alert in alerts:
            transition_alert(
                alert.pk,
                AlertState.RESOLVED,
                actor=actor,
                message=message,
            )
