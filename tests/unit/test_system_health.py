from datetime import timedelta
from unittest.mock import patch

import pytest
from apps.accounts.models import User, UserRole
from apps.system_health.models import ServiceHeartbeat
from apps.system_health.services import record_service_heartbeat
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

pytestmark = pytest.mark.django_db


def _client_for_role(role: UserRole, username: str) -> Client:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    client = Client()
    client.force_login(user)
    return client


def test_external_readiness_check_is_minimal_and_reports_dependency_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "apps.system_health.services.check_critical_dependencies",
        lambda: True,
    )

    healthy = Client().get(reverse("readiness"))
    monkeypatch.setattr(
        "apps.system_health.services.check_critical_dependencies",
        lambda: False,
    )
    unavailable = Client().get(reverse("readiness"))

    assert healthy.status_code == 200
    assert healthy.content == b"OK"
    assert "Cache-Control" in healthy.headers
    assert unavailable.status_code == 503
    assert unavailable.content == b""
    assert Client().post(reverse("readiness")).status_code == 405


def test_record_service_heartbeat_refreshes_known_workers() -> None:
    record_service_heartbeat("poller")
    first_seen_at = ServiceHeartbeat.objects.get(service_name="poller").last_seen_at

    record_service_heartbeat("poller")
    heartbeat = ServiceHeartbeat.objects.get(service_name="poller")

    assert heartbeat.last_seen_at >= first_seen_at
    with pytest.raises(ValueError, match="Unsupported service heartbeat"):
        record_service_heartbeat("unknown-worker")


@patch("apps.system_health.views.check_redis", return_value="healthy")
@patch("apps.system_health.views.check_database", return_value="healthy")
def test_system_health_reports_fresh_stale_and_disabled_services(
    _database_check: object,
    _redis_check: object,
    settings,
) -> None:
    settings.TELEGRAM_BOT_USERNAME = ""
    settings.TELEGRAM_BOT_TOKEN = ""
    now = timezone.now()
    ServiceHeartbeat.objects.create(
        service_name="poller",
        last_seen_at=now - timedelta(seconds=20),
    )
    ServiceHeartbeat.objects.create(
        service_name="metric-writer",
        last_seen_at=now - timedelta(seconds=61),
    )
    client = _client_for_role(UserRole.SUPER_ADMIN, "admin")

    response = client.get(reverse("system_health:health"))

    assert response.status_code == 200
    result = response.json()
    assert result["overallStatus"] == "degraded"
    services = {service["name"]: service for service in result["services"]}
    assert services["poller"]["status"] == "healthy"
    assert services["metric-writer"]["status"] == "unhealthy"
    assert services["trap-receiver"]["status"] == "unhealthy"
    assert services["telegram-bot"]["status"] == "disabled"
    assert services["poller"]["lastSeenAt"] is not None
    assert "lastError" not in services["poller"]


@pytest.mark.parametrize("role", list(UserRole))
@patch("apps.system_health.views.check_redis", return_value="healthy")
@patch("apps.system_health.views.check_database", return_value="healthy")
def test_system_health_is_limited_to_system_managers(
    _database_check: object,
    _redis_check: object,
    role: UserRole,
) -> None:
    client = _client_for_role(role, f"health-{role.value}")

    response = client.get(reverse("system_health:health"))

    assert response.status_code == (200 if role == UserRole.SUPER_ADMIN else 403)


def test_system_health_requires_authentication() -> None:
    response = Client().get(reverse("system_health:health"))

    assert response.status_code == 403


def test_service_health_command_rejects_a_missing_or_stale_heartbeat() -> None:
    ServiceHeartbeat.objects.update_or_create(
        service_name="poller",
        defaults={"last_seen_at": timezone.now() - timedelta(seconds=61)},
    )
    with pytest.raises(CommandError, match="heartbeat is stale"):
        call_command("check_service_health", service="poller")

    ServiceHeartbeat.objects.update_or_create(
        service_name="poller",
        defaults={"last_seen_at": timezone.now()},
    )
    call_command("check_service_health", service="poller")
