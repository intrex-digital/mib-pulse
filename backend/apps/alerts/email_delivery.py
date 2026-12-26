import logging
import smtplib
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import User, UserRole
from apps.accounts.permissions import ROLE_CAPABILITIES, Capability
from apps.alerts.models import (
    Alert,
    AlertEmailDelivery,
    AlertEmailEvent,
    AlertEmailStatus,
)

LOGGER = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 60
RETRY_MAX_SECONDS = 3_600
DELIVERY_LEASE_SECONDS = 600
SMTP_BACKEND = "django.core.mail.backends.smtp.EmailBackend"


class EmailDeliveryConfigurationError(RuntimeError):
    pass


def _eligible_recipients(alert: Alert) -> list[str]:
    alert_view_roles = [
        role
        for role, capabilities in ROLE_CAPABILITIES.items()
        if Capability.ALERT_VIEW in capabilities and role != UserRole.SUPER_ADMIN
    ]
    users = User.objects.filter(is_active=True).exclude(email="")
    users = users.filter(
        Q(is_superuser=True)
        | Q(role=UserRole.SUPER_ADMIN)
        | Q(
            role__in=alert_view_roles,
            sites__pk=alert.site_id,
            sites__is_active=True,
        )
    ).distinct()

    recipients: dict[str, str] = {}
    for user_id, email in users.values_list("pk", "email"):
        try:
            validate_email(email)
        except ValidationError:
            LOGGER.warning(
                "Skipping invalid alert email recipient.",
                extra={"alert_id": alert.pk, "user_id": user_id},
            )
            continue
        recipients.setdefault(email.casefold(), email)
    return list(recipients.values())


def _email_content(
    alert: Alert,
    event: str,
    event_message: str,
) -> tuple[str, str]:
    event_label = (
        "Alert opened" if event == AlertEmailEvent.OPENED else "Alert resolved"
    )
    title = " ".join(alert.title.split())
    subject = f"[MibPulse] {event_label} ({alert.severity.upper()}): {title}"
    lines = [
        event_label,
        f"Site: {alert.site.name}",
        f"Severity: {alert.get_severity_display()}",
        f"Alert: {alert.title}",
    ]
    if alert.device is not None:
        lines.append(f"Device: {alert.device.name} ({alert.device.management_address})")
    if alert.interface is not None:
        lines.append(f"Interface: {alert.interface.name}")
    lines.append(f"Started: {alert.triggered_at.isoformat()}")
    if alert.message:
        lines.append(f"Details: {alert.message}")
    if event_message:
        lines.append(f"Update: {event_message}")
    return subject, "\n".join(lines)


def enqueue_alert_email(
    alert: Alert,
    event: str,
    *,
    event_message: str = "",
) -> int:
    if event not in AlertEmailEvent.values:
        raise ValueError(f"Unsupported alert email event: {event}.")

    recipients = _eligible_recipients(alert)
    if not recipients:
        LOGGER.warning(
            "No active alert viewers with valid email addresses for alert.",
            extra={"alert_id": alert.pk, "site_id": alert.site_id, "event": event},
        )
        return 0

    subject, body = _email_content(alert, event, event_message)
    queued = 0
    for recipient in recipients:
        _, created = AlertEmailDelivery.objects.get_or_create(
            alert=alert,
            event=event,
            recipient=recipient,
            defaults={"subject": subject, "body": body},
        )
        queued += int(created)
    return queued


def _recover_expired_claims(now: datetime) -> None:
    expired = AlertEmailDelivery.objects.filter(
        status=AlertEmailStatus.SENDING,
        lease_expires_at__lte=now,
    )
    expired.filter(attempts__gte=MAX_ATTEMPTS).update(
        status=AlertEmailStatus.FAILED,
        next_attempt_at=None,
        lease_expires_at=None,
        last_error="Delivery worker lease expired.",
        updated_at=now,
    )
    expired.filter(attempts__lt=MAX_ATTEMPTS).update(
        status=AlertEmailStatus.PENDING,
        next_attempt_at=now,
        lease_expires_at=None,
        last_error="Delivery worker lease expired.",
        updated_at=now,
    )


def _claim_due_deliveries(*, limit: int, now: datetime) -> list[tuple[int, int]]:
    with transaction.atomic():
        _recover_expired_claims(now)
        deliveries = list(
            AlertEmailDelivery.objects.select_for_update(skip_locked=True)
            .filter(
                status=AlertEmailStatus.PENDING,
                next_attempt_at__lte=now,
            )
            .order_by("next_attempt_at", "pk")[:limit]
        )
        for delivery in deliveries:
            delivery.status = AlertEmailStatus.SENDING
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
        delivery = AlertEmailDelivery.objects.select_for_update().get(pk=delivery_id)
        if (
            delivery.status != AlertEmailStatus.SENDING
            or delivery.attempts != attempt_number
        ):
            return
        is_terminal = delivery.attempts >= MAX_ATTEMPTS
        delay = min(
            RETRY_BASE_SECONDS * 2 ** (delivery.attempts - 1),
            RETRY_MAX_SECONDS,
        )
        delivery.status = (
            AlertEmailStatus.FAILED if is_terminal else AlertEmailStatus.PENDING
        )
        delivery.next_attempt_at = (
            None if is_terminal else now + timedelta(seconds=delay)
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
            "Alert email delivery failed.",
            extra={
                "alert_email_delivery_id": delivery.pk,
                "alert_id": delivery.alert_id,
                "attempts": delivery.attempts,
                "terminal": is_terminal,
                "error_type": error_type,
            },
        )


def _record_success(
    delivery_id: int,
    attempt_number: int,
    *,
    now: datetime,
) -> None:
    with transaction.atomic():
        delivery = AlertEmailDelivery.objects.select_for_update().get(pk=delivery_id)
        if (
            delivery.status != AlertEmailStatus.SENDING
            or delivery.attempts != attempt_number
        ):
            return
        delivery.status = AlertEmailStatus.SENT
        delivery.sent_at = now
        delivery.next_attempt_at = None
        delivery.lease_expires_at = None
        delivery.last_error = ""
        delivery.save(
            update_fields=(
                "status",
                "sent_at",
                "next_attempt_at",
                "lease_expires_at",
                "last_error",
                "updated_at",
            )
        )


def _send_delivery(delivery_id: int, attempt_number: int, *, now: datetime) -> None:
    delivery = AlertEmailDelivery.objects.get(pk=delivery_id)
    if (
        delivery.status != AlertEmailStatus.SENDING
        or delivery.attempts != attempt_number
    ):
        return
    try:
        if not settings.EMAIL_HOST and settings.EMAIL_BACKEND == SMTP_BACKEND:
            raise EmailDeliveryConfigurationError("EMAIL_HOST is not configured.")
        sent_count = send_mail(
            subject=delivery.subject,
            message=delivery.body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[delivery.recipient],
            fail_silently=False,
        )
        if sent_count != 1:
            raise EmailDeliveryConfigurationError(
                "The email backend did not send exactly one message."
            )
    except (
        EmailDeliveryConfigurationError,
        ImproperlyConfigured,
        OSError,
        smtplib.SMTPException,
    ) as error:
        _record_failure(
            delivery_id,
            attempt_number,
            type(error).__name__,
            now=now,
        )
        return
    _record_success(delivery_id, attempt_number, now=now)


def process_alert_email_deliveries(
    *,
    limit: int = 50,
    now: datetime | None = None,
) -> int:
    if limit < 1:
        raise ValueError("The email delivery limit must be positive.")
    now = now or timezone.now()
    delivery_ids = _claim_due_deliveries(limit=limit, now=now)
    for delivery_id, attempt_number in delivery_ids:
        _send_delivery(delivery_id, attempt_number, now=now)
    return len(delivery_ids)
