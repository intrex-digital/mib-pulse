import html
import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from integrations.telegram import (
    TelegramAPIError,
    edit_telegram_alert_message,
    send_telegram_alert_message,
    send_telegram_message,
)

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import (
    ROLE_CAPABILITIES,
    Capability,
    can_access_site,
    has_capability,
)
from apps.alerts.delivery_policy import (
    DELIVERY_LEASE_SECONDS,
    MAX_ATTEMPTS,
    retry_delay,
)
from apps.alerts.models import (
    Alert,
    AlertState,
    AlertTelegramDelivery,
    AlertTelegramEvent,
    AlertTelegramStatus,
)

LOGGER = logging.getLogger(__name__)
_DETAIL_LIMIT = 250


def _telegram_recipients(alert: Alert) -> list[User]:
    alert_view_roles = [
        role
        for role, capabilities in ROLE_CAPABILITIES.items()
        if Capability.ALERT_VIEW in capabilities and role != UserRole.SUPER_ADMIN
    ]
    return list(
        User.objects.filter(
            is_active=True,
            telegram_chat_id__isnull=False,
        )
        .exclude(telegram_chat_id="")
        .filter(
            Q(is_superuser=True)
            | Q(role=UserRole.SUPER_ADMIN)
            | Q(
                role__in=alert_view_roles,
                sites__pk=alert.site_id,
                sites__is_active=True,
            )
        )
        .distinct()
    )


def _escaped(value: object, limit: int = _DETAIL_LIMIT) -> str:
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = f"{text[: limit - 3]}..."
    return html.escape(text, quote=True)


def _telegram_message(
    alert: Alert,
    event: str,
    event_message: str,
) -> str:
    labels = {
        AlertTelegramEvent.OPENED: "Alert opened",
        AlertTelegramEvent.ACKNOWLEDGED: "Alert acknowledged",
        AlertTelegramEvent.RESOLVED: "Alert resolved",
    }
    label = labels[event]
    lines = [
        f"<b>{label} · {_escaped(alert.get_severity_display())}</b>",
        f"<b>{_escaped(alert.title, 120)}</b>",
        f"Site: {_escaped(alert.site.name, 60)}",
    ]
    if alert.device is not None:
        lines.append(
            "Device: "
            f"{_escaped(alert.device.name, 90)} "
            f"({_escaped(alert.device.management_address, 45)})"
        )
    if alert.interface is not None:
        lines.append(f"Interface: {_escaped(alert.interface.name, 80)}")
    lines.append(f"Started: {_escaped(alert.triggered_at.isoformat(), 64)}")
    if alert.message:
        lines.append(f"Details: {_escaped(alert.message, 100)}")
    if event == AlertTelegramEvent.ACKNOWLEDGED and event_message:
        lines.append(f"Acknowledged by: {_escaped(event_message, 80)}")
    elif event_message and event_message != alert.message:
        lines.append(f"Update: {_escaped(event_message, 100)}")
    return "\n".join(lines)


def enqueue_alert_telegram(
    alert: Alert,
    event: str,
    *,
    event_message: str = "",
) -> int:
    if event not in AlertTelegramEvent.values:
        raise ValueError(f"Unsupported Telegram alert event: {event}.")
    recipients = _telegram_recipients(alert)
    if not recipients:
        LOGGER.info(
            "No linked Telegram alert viewers for alert.",
            extra={"alert_id": alert.pk, "site_id": alert.site_id, "event": event},
        )
        return 0

    body = _telegram_message(alert, event, event_message)
    queued = 0
    for user in recipients:
        _, created = AlertTelegramDelivery.objects.get_or_create(
            alert=alert,
            event=event,
            user=user,
            defaults={"body": body},
        )
        queued += int(created)
    return queued


def enqueue_alert_telegram_acknowledgement(
    alert: Alert,
    *,
    actor: User | None,
) -> int:
    if alert.state != AlertState.ACKNOWLEDGED:
        return 0
    event_message = actor.get_username() if actor is not None else "MibPulse operator"
    body = _telegram_message(
        alert,
        AlertTelegramEvent.ACKNOWLEDGED,
        event_message,
    )
    openings = (
        AlertTelegramDelivery.objects.filter(
            alert=alert,
            event=AlertTelegramEvent.OPENED,
            status=AlertTelegramStatus.SENT,
            telegram_message_id__isnull=False,
            user__is_active=True,
        )
        .exclude(user__telegram_chat_id__isnull=True)
        .exclude(user__telegram_chat_id="")
    )
    queued = 0
    for opening in openings.select_related("user"):
        if not has_capability(
            opening.user, Capability.ALERT_VIEW
        ) or not can_access_site(opening.user, alert.site):
            continue
        _, created = AlertTelegramDelivery.objects.get_or_create(
            alert=alert,
            event=AlertTelegramEvent.ACKNOWLEDGED,
            user=opening.user,
            defaults={
                "body": body,
                "telegram_message_id": opening.telegram_message_id,
            },
        )
        queued += int(created)
    return queued


def _cancel_unlinked_deliveries(now: datetime) -> None:
    AlertTelegramDelivery.objects.filter(
        status=AlertTelegramStatus.PENDING,
    ).filter(
        Q(user__isnull=True)
        | Q(user__is_active=False)
        | Q(user__telegram_chat_id__isnull=True)
        | Q(user__telegram_chat_id="")
    ).update(
        status=AlertTelegramStatus.CANCELLED,
        next_attempt_at=None,
        last_error="Telegram account is no longer linked.",
        updated_at=now,
    )


def _recover_expired_claims(now: datetime) -> None:
    expired = AlertTelegramDelivery.objects.filter(
        status=AlertTelegramStatus.SENDING,
        lease_expires_at__lte=now,
    )
    expired.filter(attempts__gte=MAX_ATTEMPTS).update(
        status=AlertTelegramStatus.FAILED,
        next_attempt_at=None,
        lease_expires_at=None,
        last_error="Delivery worker lease expired.",
        updated_at=now,
    )
    expired.filter(attempts__lt=MAX_ATTEMPTS).update(
        status=AlertTelegramStatus.PENDING,
        next_attempt_at=now,
        lease_expires_at=None,
        last_error="Delivery worker lease expired.",
        updated_at=now,
    )


def _claim_due_deliveries(
    *,
    limit: int,
    now: datetime,
) -> list[tuple[int, int]]:
    with transaction.atomic():
        _cancel_unlinked_deliveries(now)
        _recover_expired_claims(now)
        deliveries = list(
            AlertTelegramDelivery.objects.select_for_update(skip_locked=True)
            .filter(
                status=AlertTelegramStatus.PENDING,
                next_attempt_at__lte=now,
                user__is_active=True,
                user__telegram_chat_id__isnull=False,
            )
            .exclude(user__telegram_chat_id="")
            .order_by("next_attempt_at", "pk")[:limit]
        )
        for delivery in deliveries:
            delivery.status = AlertTelegramStatus.SENDING
            delivery.attempts += 1
            delivery.last_attempt_at = now
            delivery.next_attempt_at = None
            delivery.lease_expires_at = now + timedelta(seconds=DELIVERY_LEASE_SECONDS)
            delivery.save(
                update_fields=(
                    "status",
                    "attempts",
                    "last_attempt_at",
                    "next_attempt_at",
                    "lease_expires_at",
                    "updated_at",
                )
            )
    return [(delivery.pk, delivery.attempts) for delivery in deliveries]


def _record_failure(
    delivery_id: int,
    attempt_number: int,
    error_type: str,
    *,
    now: datetime,
) -> None:
    with transaction.atomic():
        delivery = AlertTelegramDelivery.objects.select_for_update().get(pk=delivery_id)
        if (
            delivery.status != AlertTelegramStatus.SENDING
            or delivery.attempts != attempt_number
        ):
            return
        terminal = delivery.attempts >= MAX_ATTEMPTS
        delivery.status = (
            AlertTelegramStatus.FAILED if terminal else AlertTelegramStatus.PENDING
        )
        delivery.next_attempt_at = (
            None if terminal else now + timedelta(seconds=retry_delay(attempt_number))
        )
        delivery.lease_expires_at = None
        delivery.last_error = error_type[:200]
        delivery.save(
            update_fields=(
                "status",
                "next_attempt_at",
                "lease_expires_at",
                "last_error",
                "updated_at",
            )
        )
        LOGGER.warning(
            "Telegram alert delivery failed.",
            extra={
                "telegram_delivery_id": delivery.pk,
                "alert_id": delivery.alert_id,
                "attempts": delivery.attempts,
                "terminal": terminal,
                "error_type": error_type,
            },
        )


def _record_cancelled(delivery_id: int, attempt_number: int, *, now: datetime) -> None:
    with transaction.atomic():
        delivery = AlertTelegramDelivery.objects.select_for_update().get(pk=delivery_id)
        if (
            delivery.status != AlertTelegramStatus.SENDING
            or delivery.attempts != attempt_number
        ):
            return
        delivery.status = AlertTelegramStatus.CANCELLED
        delivery.next_attempt_at = None
        delivery.lease_expires_at = None
        delivery.last_error = "Telegram account is no longer linked."
        delivery.save(
            update_fields=(
                "status",
                "next_attempt_at",
                "lease_expires_at",
                "last_error",
                "updated_at",
            )
        )


def _record_success(
    delivery_id: int,
    attempt_number: int,
    *,
    now: datetime,
    telegram_message_id: int | None = None,
) -> None:
    with transaction.atomic():
        delivery = AlertTelegramDelivery.objects.select_for_update().get(pk=delivery_id)
        if (
            delivery.status != AlertTelegramStatus.SENDING
            or delivery.attempts != attempt_number
        ):
            return
        delivery.status = AlertTelegramStatus.SENT
        delivery.sent_at = now
        delivery.next_attempt_at = None
        delivery.lease_expires_at = None
        delivery.last_error = ""
        update_fields = [
            "status",
            "sent_at",
            "next_attempt_at",
            "lease_expires_at",
            "last_error",
            "updated_at",
        ]
        if telegram_message_id is not None:
            delivery.telegram_message_id = telegram_message_id
            update_fields.append("telegram_message_id")
        delivery.save(update_fields=update_fields)


def _send_delivery(
    delivery_id: int,
    attempt_number: int,
    *,
    now: datetime,
) -> None:
    delivery = AlertTelegramDelivery.objects.select_related(
        "user",
        "alert__site",
        "alert__acknowledged_by",
    ).get(pk=delivery_id)
    if (
        delivery.status != AlertTelegramStatus.SENDING
        or delivery.attempts != attempt_number
    ):
        return
    if (
        delivery.user is None
        or not delivery.user.is_active
        or not delivery.user.telegram_chat_id
        or not has_capability(delivery.user, Capability.ALERT_VIEW)
        or not can_access_site(delivery.user, delivery.alert.site)
    ):
        _record_cancelled(delivery_id, attempt_number, now=now)
        return

    try:
        if delivery.event == AlertTelegramEvent.ACKNOWLEDGED:
            if delivery.telegram_message_id is None:
                _record_cancelled(delivery_id, attempt_number, now=now)
                return
            edit_telegram_alert_message(
                chat_id=delivery.user.telegram_chat_id,
                message_id=delivery.telegram_message_id,
                text=delivery.body,
            )
            message_id = None
        elif delivery.event == AlertTelegramEvent.OPENED:
            if delivery.alert.state != AlertState.OPEN:
                _record_cancelled(delivery_id, attempt_number, now=now)
                return
            message_id = send_telegram_alert_message(
                chat_id=delivery.user.telegram_chat_id,
                text=delivery.body,
                alert_id=delivery.alert_id,
                can_acknowledge=has_capability(
                    delivery.user,
                    Capability.ALERT_MANAGE,
                ),
            )
        else:
            send_telegram_message(
                chat_id=delivery.user.telegram_chat_id,
                text=delivery.body,
            )
            message_id = None
    except TelegramAPIError as error:
        _record_failure(
            delivery_id,
            attempt_number,
            type(error).__name__,
            now=now,
        )
        return
    _record_success(
        delivery_id,
        attempt_number,
        now=now,
        telegram_message_id=message_id,
    )
    if delivery.event == AlertTelegramEvent.OPENED:
        alert = Alert.objects.select_related("site", "acknowledged_by").get(
            pk=delivery.alert_id
        )
        if alert.state == AlertState.ACKNOWLEDGED:
            enqueue_alert_telegram_acknowledgement(
                alert,
                actor=alert.acknowledged_by,
            )


def process_telegram_deliveries(
    *,
    limit: int = 50,
    now: datetime | None = None,
) -> int:
    if limit < 1:
        raise ValueError("The Telegram delivery limit must be positive.")
    now = now or timezone.now()
    deliveries = _claim_due_deliveries(limit=limit, now=now)
    for delivery_id, attempt_number in deliveries:
        _send_delivery(delivery_id, attempt_number, now=now)
    return len(deliveries)
