import smtplib
from datetime import timedelta

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts.email_delivery import (
    MAX_ATTEMPTS,
    SMTP_BACKEND,
    process_alert_email_deliveries,
)
from apps.alerts.models import (
    AlertEmailDelivery,
    AlertEmailEvent,
    AlertEmailStatus,
    AlertSeverity,
    AlertState,
)
from apps.alerts.services import create_alert, transition_alert
from apps.devices.models import Device
from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _user(
    username: str,
    email: str,
    role: UserRole,
    *,
    sites: tuple[Site, ...] = (),
    is_active: bool = True,
) -> User:
    user = User.objects.create_user(
        username=username,
        email=email,
        password="Strong-unique-password-512!",
        role=role,
        is_active=is_active,
    )
    user.sites.add(*sites)
    return user


def _alert(site: Site, *, device: Device | None = None):
    alert, created = create_alert(
        deduplication_key=f"email-test:{site.pk}",
        title="Link is down",
        message="The uplink stopped responding.",
        severity=AlertSeverity.CRITICAL,
        site=site,
        device=device,
    )
    assert created
    return alert


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="smtp.example.test",
    DEFAULT_FROM_EMAIL="MibPulse <alerts@example.test>",
)
def test_open_and_resolved_alerts_are_emailed_to_site_alert_viewers() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    device = Device.objects.create(
        site=site,
        name="Core Router",
        management_address="192.0.2.10",
    )
    _user("north-noc", "noc@example.test", UserRole.NOC_LEAD, sites=(site,))
    _user("north-fiber", "fiber@example.test", UserRole.FIBER_TECH, sites=(site,))
    _user("global-admin", "admin@example.test", UserRole.SUPER_ADMIN)
    _user("south-noc", "south@example.test", UserRole.NOC_LEAD, sites=(other_site,))
    _user("viewer", "viewer@example.test", UserRole.READ_ONLY_VIEWER, sites=(site,))
    _user(
        "inactive-noc",
        "inactive@example.test",
        UserRole.NOC_LEAD,
        sites=(site,),
        is_active=False,
    )

    alert = _alert(site, device=device)
    deliveries = list(alert.email_deliveries.order_by("recipient"))
    assert [delivery.recipient for delivery in deliveries] == [
        "admin@example.test",
        "fiber@example.test",
        "noc@example.test",
    ]

    client = Client()
    client.force_login(User.objects.get(username="north-noc"))
    response = client.get(reverse("alerts:alert-detail", args=[alert.pk]))
    assert response.status_code == 200
    email_status = response.json()["emailDeliveries"][0]
    assert email_status["event"] == AlertEmailEvent.OPENED
    assert email_status["status"] == AlertEmailStatus.PENDING
    assert "recipient" not in email_status

    assert process_alert_email_deliveries(limit=10) == 3
    assert len(mail.outbox) == 3
    assert all(
        delivery.status == AlertEmailStatus.SENT
        for delivery in AlertEmailDelivery.objects.filter(alert=alert)
    )
    assert "[MibPulse] Alert opened (CRITICAL): Link is down" in {
        message.subject for message in mail.outbox
    }
    assert all("Core Router (192.0.2.10)" in message.body for message in mail.outbox)
    assert all(
        "The uplink stopped responding." in message.body for message in mail.outbox
    )

    transition_alert(alert.pk, AlertState.RESOLVED, message="The link recovered.")
    assert (
        AlertEmailDelivery.objects.filter(
            alert=alert,
            event=AlertEmailEvent.RESOLVED,
        ).count()
        == 3
    )
    assert process_alert_email_deliveries(limit=10) == 3
    assert len(mail.outbox) == 6
    assert all(
        "The link recovered." in message.body
        for message in mail.outbox
        if "Alert resolved" in message.subject
    )


def test_failed_email_delivery_retries_and_exposes_terminal_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = Site.objects.create(name="North")
    user = _user("north-noc", "noc@example.test", UserRole.NOC_LEAD, sites=(site,))
    alert = _alert(site)
    delivery = AlertEmailDelivery.objects.get(alert=alert, recipient=user.email)
    failure = smtplib.SMTPException("password=must-not-be-stored")

    def fail_to_send(**kwargs: object) -> int:
        raise failure

    monkeypatch.setattr("apps.alerts.email_delivery.send_mail", fail_to_send)

    now = timezone.now()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        delivery.refresh_from_db()
        scheduled_at = delivery.next_attempt_at or now
        assert process_alert_email_deliveries(limit=1, now=scheduled_at) == 1
        delivery.refresh_from_db()
        expected_status = (
            AlertEmailStatus.FAILED
            if attempt == MAX_ATTEMPTS
            else AlertEmailStatus.PENDING
        )
        assert delivery.status == expected_status
        assert delivery.attempts == attempt
        assert delivery.last_error == "SMTPException"
        assert "must-not-be-stored" not in delivery.last_error

    client = Client()
    client.force_login(user)
    response = client.get(reverse("alerts:alert-detail", args=[alert.pk]))
    assert response.json()["emailDeliveries"][0]["status"] == AlertEmailStatus.FAILED
    assert response.json()["emailDeliveries"][0]["lastError"] == "SMTPException"
    assert response.json()["emailDeliveries"][0]["nextAttemptAt"] is None


@override_settings(EMAIL_BACKEND=SMTP_BACKEND, EMAIL_HOST="")
def test_missing_smtp_configuration_is_reported_for_retry() -> None:
    site = Site.objects.create(name="North")
    user = _user("north-noc", "noc@example.test", UserRole.NOC_LEAD, sites=(site,))
    alert = _alert(site)
    delivery = AlertEmailDelivery.objects.get(alert=alert, recipient=user.email)

    assert process_alert_email_deliveries(limit=1) == 1

    delivery.refresh_from_db()
    assert delivery.status == AlertEmailStatus.PENDING
    assert delivery.attempts == 1
    assert delivery.last_error == "EmailDeliveryConfigurationError"


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="smtp.example.test",
)
def test_expired_delivery_lease_is_retried() -> None:
    site = Site.objects.create(name="North")
    user = _user("north-noc", "noc@example.test", UserRole.NOC_LEAD, sites=(site,))
    alert = _alert(site)
    delivery = AlertEmailDelivery.objects.get(alert=alert, recipient=user.email)
    now = timezone.now()
    delivery.status = AlertEmailStatus.SENDING
    delivery.attempts = 1
    delivery.last_attempt_at = now - timedelta(minutes=11)
    delivery.lease_expires_at = now - timedelta(minutes=1)
    delivery.save(
        update_fields=(
            "status",
            "attempts",
            "last_attempt_at",
            "lease_expires_at",
        )
    )

    assert process_alert_email_deliveries(limit=1, now=now) == 1
    delivery.refresh_from_db()
    assert delivery.status == AlertEmailStatus.SENT
    assert delivery.attempts == 2
    assert len(mail.outbox) == 1
