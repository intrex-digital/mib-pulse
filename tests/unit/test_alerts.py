import json
from datetime import timedelta
from decimal import Decimal

import pytest
from apps.accounts.models import Site, User, UserRole
from apps.alerts.models import (
    Alert,
    AlertHistory,
    AlertRule,
    AlertRuleEvaluation,
    AlertSeverity,
    AlertState,
)
from apps.alerts.services import (
    InvalidAlertTransition,
    create_alert,
    transition_alert,
)
from apps.audit.models import AuditEvent
from apps.devices.models import Device, Interface
from apps.metrics.models import MetricSample
from django.core.exceptions import ValidationError
from django.db import NotSupportedError
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from workers.alert_evaluator import evaluate_metric_samples

pytestmark = pytest.mark.django_db


def _client(
    role: UserRole = UserRole.NOC_LEAD,
    *,
    username: str = "noc",
    sites: tuple[Site, ...] = (),
    enforce_csrf: bool = False,
) -> tuple[Client, str]:
    user = User.objects.create_user(
        username=username,
        password="Strong-unique-password-512!",
        role=role,
    )
    user.sites.add(*sites)
    client = Client(enforce_csrf_checks=enforce_csrf)
    client.force_login(user)
    csrf_response = client.get(reverse("accounts:csrf"))
    assert csrf_response.status_code == 200
    return client, csrf_response.json()["csrfToken"]


def _device(site: Site, *, address: str = "192.0.2.10") -> Device:
    return Device.objects.create(
        site=site,
        name="Core Router",
        management_address=address,
    )


def _rule_payload(
    site: Site,
    *,
    name: str = "High CPU",
    device_id: int | None = None,
    interface_id: int | None = None,
) -> dict[str, object]:
    return {
        "siteId": site.pk,
        "deviceId": device_id,
        "interfaceId": interface_id,
        "name": name,
        "metric": "cpuUsagePercent",
        "operator": "gte",
        "threshold": "90",
        "durationSeconds": 60,
        "severity": AlertSeverity.CRITICAL,
    }


def _metric_sample(
    device: Device,
    metric: str,
    value: int,
    observed_at,
    *,
    interface: Interface | None = None,
    counter_bits: int | None = None,
    delta_value: int | None = None,
    counter_reset: bool = False,
) -> MetricSample:
    return MetricSample(
        device_id=device.pk,
        interface_id=interface.pk if interface else None,
        metric=metric,
        value=Decimal(value),
        observed_at=observed_at,
        counter_bits=counter_bits,
        delta_value=Decimal(delta_value) if delta_value is not None else None,
        counter_reset=counter_reset,
    )


def test_rule_api_creates_scoped_rule_and_records_audit_event() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    client, csrf_token = _client(sites=(site,), enforce_csrf=True)

    response = client.post(
        reverse("alerts:rule-list"),
        data=json.dumps(_rule_payload(site, interface_id=interface.pk)),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 201
    result = response.json()
    assert result["siteId"] == site.pk
    assert result["deviceId"] == device.pk
    assert result["interfaceId"] == interface.pk
    assert result["metric"] == "cpuUsagePercent"
    assert result["threshold"] == "90.000000"
    rule = AlertRule.objects.get(pk=result["id"])
    assert rule.created_by.username == "noc"
    assert AuditEvent.objects.filter(
        action="alert_rule.created",
        target_id=str(rule.pk),
    ).exists()


def test_rule_api_rejects_invalid_targets_duplicate_names_and_bad_conditions() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    device = _device(site)
    other_device = _device(other_site, address="192.0.2.20")
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    other_interface = Interface.objects.create(
        device=other_device,
        if_index=1,
        name="uplink0",
    )
    client, csrf_token = _client(sites=(site,))
    endpoint = reverse("alerts:rule-list")
    payload = _rule_payload(site, device_id=device.pk)

    invalid_target = client.post(
        endpoint,
        data=json.dumps({**payload, "interfaceId": other_interface.pk}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    invalid_condition = client.post(
        endpoint,
        data=json.dumps({**payload, "metric": "cpu usage", "durationSeconds": 86_401}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    valid = client.post(
        endpoint,
        data=json.dumps({**payload, "interfaceId": interface.pk}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    duplicate = client.post(
        endpoint,
        data=json.dumps({**payload, "interfaceId": interface.pk}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert invalid_target.status_code == 400
    assert "interfaceId" in invalid_target.json()
    assert invalid_condition.status_code == 400
    assert valid.status_code == 201
    assert duplicate.status_code == 400
    assert "name" in duplicate.json()


def test_alert_rule_api_enforces_capabilities_site_scope_and_soft_delete() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    rule = AlertRule.objects.create(
        site=site,
        name="High CPU",
        metric="cpuUsagePercent",
        operator="gte",
        threshold=90,
        severity=AlertSeverity.WARNING,
    )
    hidden_rule = AlertRule.objects.create(
        site=other_site,
        name="High RAM",
        metric="memoryUsagePercent",
        operator="gte",
        threshold=90,
        severity=AlertSeverity.WARNING,
    )
    client, csrf_token = _client(sites=(site,))
    fiber_client, fiber_csrf = _client(
        UserRole.FIBER_TECH,
        username="fiber",
        sites=(site,),
    )

    listed = client.get(reverse("alerts:rule-list"))
    hidden = client.get(reverse("alerts:rule-detail", args=[hidden_rule.pk]))
    denied_write = fiber_client.post(
        reverse("alerts:rule-list"),
        data=json.dumps(_rule_payload(site, name="High Disk")),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=fiber_csrf,
    )
    updated = client.patch(
        reverse("alerts:rule-detail", args=[rule.pk]),
        data=json.dumps({"threshold": "95"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    deleted = client.delete(
        reverse("alerts:rule-detail", args=[rule.pk]),
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["rules"]] == [rule.pk]
    assert hidden.status_code == 404
    assert denied_write.status_code == 403
    assert updated.status_code == 200
    assert updated.json()["threshold"] == "95.000000"
    assert deleted.status_code == 204
    rule.refresh_from_db()
    assert not rule.is_enabled
    assert AuditEvent.objects.filter(
        action="alert_rule.updated",
        target_id=str(rule.pk),
    ).exists()
    assert AuditEvent.objects.filter(
        action="alert_rule.disabled",
        target_id=str(rule.pk),
    ).exists()


def test_rule_condition_changes_resolve_alerts_and_clear_duration_state() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    rule = AlertRule.objects.create(
        site=site,
        device=device,
        name="High CPU",
        metric="cpuUsagePercent",
        operator="gte",
        threshold=90,
        duration_seconds=60,
    )
    AlertRuleEvaluation.objects.create(
        rule=rule,
        device=device,
        condition_started_at=timezone.now() - timedelta(seconds=30),
        last_observed_at=timezone.now(),
    )
    alert, _ = create_alert(
        deduplication_key=f"rule:{rule.pk}:device:{device.pk}:interface:0",
        title="Core Router: High CPU",
        site=site,
        rule=rule,
        device=device,
    )
    client, csrf_token = _client(sites=(site,))

    response = client.patch(
        reverse("alerts:rule-detail", args=[rule.pk]),
        data=json.dumps({"threshold": "95"}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 200
    assert response.json()["threshold"] == "95.000000"
    alert.refresh_from_db()
    assert alert.state == AlertState.RESOLVED
    assert not AlertRuleEvaluation.objects.filter(rule=rule).exists()


def test_alert_service_is_idempotent_records_transitions_and_allows_retrigger() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    rule = AlertRule.objects.create(
        site=site,
        device=device,
        name="Device down",
        metric="deviceUp",
        operator="eq",
        threshold=0,
        severity=AlertSeverity.CRITICAL,
    )
    actor = User.objects.create_user(
        username="operator",
        password="Strong-unique-password-512!",
        role=UserRole.NOC_LEAD,
    )
    alert, created = create_alert(
        deduplication_key=f"device:{device.pk}:down",
        title="Core Router is down",
        site=site,
        rule=rule,
        device=device,
    )
    duplicate, duplicate_created = create_alert(
        deduplication_key=f"device:{device.pk}:down",
        title="Core Router is down",
        site=site,
        rule=rule,
        device=device,
    )

    assert created
    assert not duplicate_created
    assert duplicate.pk == alert.pk
    assert AlertHistory.objects.filter(alert=alert).count() == 1

    acknowledged = transition_alert(
        alert.pk,
        AlertState.ACKNOWLEDGED,
        actor=actor,
        message="Investigating",
    )
    transition_alert(alert.pk, AlertState.ACKNOWLEDGED, actor=actor)
    resolved = transition_alert(
        alert.pk,
        AlertState.RESOLVED,
        actor=actor,
        message="Connectivity restored",
    )

    assert acknowledged.acknowledged_at is not None
    assert acknowledged.acknowledged_by == actor
    assert resolved.resolved_at is not None
    assert resolved.resolved_by == actor
    assert list(
        AlertHistory.objects.filter(alert=alert).values_list(
            "from_state",
            "to_state",
        )
    ) == [
        ("", AlertState.OPEN),
        (AlertState.OPEN, AlertState.ACKNOWLEDGED),
        (AlertState.ACKNOWLEDGED, AlertState.RESOLVED),
    ]
    assert (
        AuditEvent.objects.filter(target_type="alert", target_id=str(alert.pk)).count()
        == 3
    )

    retriggered, retriggered_created = create_alert(
        deduplication_key=f"device:{device.pk}:down",
        title="Core Router is down",
        site=site,
        rule=rule,
        device=device,
    )
    assert retriggered_created
    assert retriggered.pk != alert.pk


def test_alert_service_rejects_invalid_transitions() -> None:
    site = Site.objects.create(name="North")
    alert, _ = create_alert(
        deduplication_key="test:down",
        title="Device down",
        site=site,
    )

    transition_alert(alert.pk, AlertState.RESOLVED)
    with pytest.raises(InvalidAlertTransition):
        transition_alert(alert.pk, AlertState.ACKNOWLEDGED)


def test_device_down_alert_is_created_once_and_resolves_after_stable_recovery() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    start = timezone.now() - timedelta(minutes=5)

    evaluate_metric_samples([_metric_sample(device, "deviceUp", 0, start)])
    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 0, start + timedelta(seconds=30))]
    )
    alert = Alert.objects.get(deduplication_key=f"status:device:{device.pk}")
    assert alert.state == AlertState.OPEN
    assert Alert.objects.count() == 1

    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 1, start + timedelta(seconds=60))]
    )
    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 1, start + timedelta(seconds=90))]
    )
    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 1, start + timedelta(seconds=120))]
    )

    alert.refresh_from_db()
    assert alert.state == AlertState.RESOLVED
    assert list(alert.history.values_list("to_state", flat=True)) == [
        AlertState.OPEN,
        AlertState.RESOLVED,
    ]

    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 0, start + timedelta(seconds=110))]
    )
    alert.refresh_from_db()
    assert alert.state == AlertState.RESOLVED
    assert Alert.objects.count() == 1

    evaluate_metric_samples(
        [_metric_sample(device, "deviceUp", 0, start + timedelta(seconds=150))]
    )
    assert Alert.objects.count() == 2


def test_link_flaps_reuse_one_alert_until_recovery_is_stable() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    interface = Interface.objects.create(
        device=device,
        if_index=1,
        name="u" * 255,
    )
    start = timezone.now() - timedelta(minutes=5)

    evaluate_metric_samples(
        [_metric_sample(device, "ifOperStatus", 0, start, interface=interface)]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                1,
                start + timedelta(seconds=30),
                interface=interface,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                0,
                start + timedelta(seconds=60),
                interface=interface,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                0,
                start + timedelta(seconds=90),
                interface=interface,
            )
        ]
    )

    alert = Alert.objects.get(deduplication_key=f"status:interface:{interface.pk}")
    assert alert.state == AlertState.OPEN
    assert len(alert.title) <= 200
    assert Alert.objects.count() == 1
    assert alert.history.count() == 1

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                1,
                start + timedelta(seconds=120),
                interface=interface,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                1,
                start + timedelta(seconds=150),
                interface=interface,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifOperStatus",
                1,
                start + timedelta(seconds=180),
                interface=interface,
            )
        ]
    )

    alert.refresh_from_db()
    assert alert.state == AlertState.RESOLVED
    assert list(alert.history.values_list("to_state", flat=True)) == [
        AlertState.OPEN,
        AlertState.RESOLVED,
    ]


def test_threshold_alert_waits_for_duration_resets_and_resolves() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    rule = AlertRule.objects.create(
        site=site,
        device=device,
        name="High CPU",
        metric="cpuUsagePercent",
        operator="gte",
        threshold=90,
        duration_seconds=60,
        severity=AlertSeverity.MAJOR,
    )
    start = timezone.now() - timedelta(minutes=5)

    evaluate_metric_samples([_metric_sample(device, "cpuUsagePercent", 95, start)])
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                85,
                start + timedelta(seconds=30),
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                95,
                start + timedelta(seconds=60),
            )
        ]
    )
    assert not Alert.objects.exists()

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                95,
                start + timedelta(seconds=90),
            )
        ]
    )
    assert not Alert.objects.exists()
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                95,
                start + timedelta(seconds=120),
            )
        ]
    )
    alert = Alert.objects.get(rule=rule)
    assert alert.state == AlertState.OPEN
    evaluation = AlertRuleEvaluation.objects.get(rule=rule, device=device)
    assert evaluation.condition_started_at == start + timedelta(seconds=60)

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                75,
                start + timedelta(seconds=150),
            )
        ]
    )
    alert.refresh_from_db()
    assert alert.state == AlertState.RESOLVED
    assert list(alert.history.values_list("to_state", flat=True)) == [
        AlertState.OPEN,
        AlertState.RESOLVED,
    ]
    evaluation.refresh_from_db()
    assert evaluation.condition_started_at is None


def test_threshold_duration_restarts_after_a_long_sample_gap() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    rule = AlertRule.objects.create(
        site=site,
        device=device,
        name="High CPU",
        metric="cpuUsagePercent",
        operator="gte",
        threshold=90,
        duration_seconds=60,
    )
    start = timezone.now() - timedelta(minutes=20)

    evaluate_metric_samples([_metric_sample(device, "cpuUsagePercent", 95, start)])
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                95,
                start + timedelta(seconds=601),
            )
        ]
    )
    assert not Alert.objects.filter(rule=rule).exists()
    evaluation = AlertRuleEvaluation.objects.get(rule=rule, device=device)
    assert evaluation.condition_started_at == start + timedelta(seconds=601)

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "cpuUsagePercent",
                95,
                start + timedelta(seconds=661),
            )
        ]
    )
    assert Alert.objects.filter(rule=rule, state=AlertState.OPEN).exists()


def test_counter_reset_does_not_count_toward_threshold_duration() -> None:
    site = Site.objects.create(name="North")
    device = _device(site)
    interface = Interface.objects.create(device=device, if_index=1, name="uplink0")
    rule = AlertRule.objects.create(
        site=site,
        device=device,
        interface=interface,
        name="High inbound traffic",
        metric="ifHCInOctets",
        operator="gte",
        threshold=100,
        duration_seconds=60,
    )
    start = timezone.now() - timedelta(minutes=5)

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifHCInOctets",
                1_000,
                start,
                interface=interface,
                counter_bits=32,
                delta_value=120,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifHCInOctets",
                10,
                start + timedelta(seconds=30),
                interface=interface,
                counter_bits=32,
                counter_reset=True,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifHCInOctets",
                110,
                start + timedelta(seconds=60),
                interface=interface,
                counter_bits=32,
                delta_value=110,
            )
        ]
    )
    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifHCInOctets",
                230,
                start + timedelta(seconds=90),
                interface=interface,
                counter_bits=32,
                delta_value=120,
            )
        ]
    )
    assert not Alert.objects.filter(rule=rule).exists()

    evaluate_metric_samples(
        [
            _metric_sample(
                device,
                "ifHCInOctets",
                355,
                start + timedelta(seconds=120),
                interface=interface,
                counter_bits=32,
                delta_value=125,
            )
        ]
    )
    assert Alert.objects.filter(rule=rule, state=AlertState.OPEN).exists()


def test_alert_list_and_history_are_site_scoped_and_history_is_append_only() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    visible, _ = create_alert(
        deduplication_key="north:link",
        title="North uplink down",
        site=site,
        severity=AlertSeverity.MAJOR,
    )
    hidden, _ = create_alert(
        deduplication_key="south:link",
        title="South uplink down",
        site=other_site,
    )
    client, _ = _client(sites=(site,))

    listing = client.get(reverse("alerts:alert-list"), {"state": AlertState.OPEN})
    history = client.get(reverse("alerts:alert-history", args=[visible.pk]))
    hidden_history = client.get(reverse("alerts:alert-history", args=[hidden.pk]))
    invalid_state = client.get(reverse("alerts:alert-list"), {"state": "unknown"})

    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()["alerts"]] == [visible.pk]
    assert "deduplicationKey" not in listing.json()["alerts"][0]
    assert history.status_code == 200
    assert history.json()["history"][0]["toState"] == AlertState.OPEN
    assert hidden_history.status_code == 404
    assert invalid_state.status_code == 400

    entry = AlertHistory.objects.get(alert=visible)
    with pytest.raises(ValidationError):
        entry.delete()
    with pytest.raises(ValidationError):
        entry.save()
    with pytest.raises(NotSupportedError):
        AlertHistory.objects.filter(alert=visible).update(message="edited")
    with pytest.raises(NotSupportedError):
        AlertHistory.objects.filter(alert=visible).delete()


def test_alert_detail_is_site_scoped_and_exposes_acknowledgement_state() -> None:
    site = Site.objects.create(name="North")
    user = User.objects.create_user(
        username="operator",
        password="Strong-unique-password-512!",
        role=UserRole.NOC_LEAD,
    )
    user.sites.add(site)
    alert, _ = create_alert(
        deduplication_key="device:down",
        title="Device down",
        site=site,
        actor=user,
    )
    transition_alert(alert.pk, AlertState.ACKNOWLEDGED, actor=user)
    client = Client()
    client.force_login(user)

    response = client.get(reverse("alerts:alert-detail", args=[alert.pk]))

    assert response.status_code == 200
    assert response.json()["state"] == AlertState.ACKNOWLEDGED
    assert response.json()["acknowledgedAt"] is not None


def test_alert_acknowledge_api_is_site_scoped_audited_and_idempotent() -> None:
    site = Site.objects.create(name="North")
    other_site = Site.objects.create(name="South")
    alert, _ = create_alert(
        deduplication_key="north:uplink",
        title="North uplink down",
        site=site,
    )
    hidden, _ = create_alert(
        deduplication_key="south:uplink",
        title="South uplink down",
        site=other_site,
    )
    client, csrf_token = _client(sites=(site,), enforce_csrf=True)
    fiber_client, _ = _client(UserRole.FIBER_TECH, username="fiber", sites=(site,))
    endpoint = reverse("alerts:alert-acknowledge", args=[alert.pk])

    acknowledged = client.post(
        endpoint,
        data=json.dumps({}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    repeated = client.post(
        endpoint,
        data=json.dumps({}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    denied = fiber_client.post(
        reverse("alerts:alert-acknowledge", args=[alert.pk]),
        data=json.dumps({}),
        content_type="application/json",
    )
    hidden_response = client.post(
        reverse("alerts:alert-acknowledge", args=[hidden.pk]),
        data=json.dumps({}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert acknowledged.status_code == 200
    assert acknowledged.json()["state"] == AlertState.ACKNOWLEDGED
    assert acknowledged.json()["acknowledgedAt"] is not None
    assert repeated.status_code == 200
    assert denied.status_code == 403
    assert hidden_response.status_code == 404
    assert (
        AlertHistory.objects.filter(
            alert=alert,
            to_state=AlertState.ACKNOWLEDGED,
        ).count()
        == 1
    )
    assert (
        AuditEvent.objects.filter(
            action="alert.acknowledged",
            target_id=str(alert.pk),
        ).count()
        == 1
    )


def test_alert_acknowledge_api_rejects_resolved_alerts() -> None:
    site = Site.objects.create(name="North")
    alert, _ = create_alert(
        deduplication_key="north:resolved",
        title="North uplink recovered",
        site=site,
    )
    client, csrf_token = _client(sites=(site,), enforce_csrf=True)
    transition_alert(alert.pk, AlertState.RESOLVED)

    response = client.post(
        reverse("alerts:alert-acknowledge", args=[alert.pk]),
        data=json.dumps({}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "This alert can no longer be acknowledged."
