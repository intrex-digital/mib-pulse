from datetime import timedelta

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts.models import Alert, AlertSeverity, AlertState
from apps.devices.models import Device
from apps.metrics.models import MetricSample
from django.test import Client
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _client_for_role(
    role: UserRole,
    *,
    sites: tuple[Site, ...] = (),
    username: str = "dashboard-user",
) -> Client:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    user.sites.add(*sites)
    client = Client()
    client.force_login(user)
    return client


def _device(site: Site, name: str) -> Device:
    return Device.objects.create(
        site=site,
        name=name,
        management_address=f"192.0.2.{Device.objects.filter(site=site).count() + 10}",
    )


def _status_sample(device: Device, value: int, observed_at) -> None:
    MetricSample.objects.create(
        device_id=device.pk,
        metric="deviceUp",
        value=value,
        observed_at=observed_at,
    )


def _alert(site: Site, state: AlertState, title: str) -> Alert:
    return Alert.objects.create(
        site=site,
        deduplication_key=title,
        title=title,
        message=f"{title} message",
        severity=AlertSeverity.WARNING,
        state=state,
    )


def test_dashboard_summary_returns_fresh_status_and_site_scoped_active_alerts() -> None:
    site = Site.objects.create(name="North")
    hidden_site = Site.objects.create(name="South")
    online = _device(site, "Router")
    offline = _device(site, "Switch")
    unknown = _device(site, "Firewall")
    stale = _device(site, "Stale router")
    inactive = _device(site, "Inactive router")
    inactive.is_active = False
    inactive.save(update_fields=("is_active",))
    now = timezone.now()
    _status_sample(online, 1, now)
    _status_sample(offline, 0, now)
    _status_sample(stale, 1, now - timedelta(seconds=91))
    _status_sample(unknown, 2, now)

    _alert(site, AlertState.OPEN, "North open")
    _alert(site, AlertState.ACKNOWLEDGED, "North acknowledged")
    _alert(site, AlertState.RESOLVED, "North resolved")
    _alert(hidden_site, AlertState.OPEN, "Hidden open")

    response = _client_for_role(UserRole.NOC_LEAD, sites=(site,)).get(
        reverse("dashboard:summary")
    )

    assert response.status_code == 200
    result = response.json()
    assert result["devices"] == {
        "total": 4,
        "online": 1,
        "offline": 1,
        "unknown": 2,
    }
    assert result["alerts"]["open"] == 1
    assert result["alerts"]["acknowledged"] == 1
    assert [alert["title"] for alert in result["alerts"]["recent"]] == [
        "North acknowledged",
        "North open",
    ]


def test_dashboard_summary_omits_sections_without_view_capability() -> None:
    site = Site.objects.create(name="North")
    _device(site, "Router")
    _alert(site, AlertState.OPEN, "Open")

    response = _client_for_role(
        UserRole.READ_ONLY_VIEWER,
        username="viewer",
    ).get(reverse("dashboard:summary"))

    assert response.status_code == 200
    assert response.json()["devices"] is None
    assert response.json()["alerts"] is None


def test_dashboard_summary_requires_dashboard_capability() -> None:
    user = User.objects.create_user(
        username="no-dashboard",
        password="Strong-unique-password-512!",
        role=UserRole.READ_ONLY_VIEWER,
        is_active=False,
    )
    client = Client()
    client.force_login(user)

    response = client.get(reverse("dashboard:summary"))

    assert response.status_code == 403
