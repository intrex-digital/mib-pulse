"""Evaluate persisted telemetry against status and threshold alert conditions."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from operator import eq, ge, gt, le, lt, ne
from typing import Callable

from apps.alerts.models import (
    Alert,
    AlertRule,
    AlertRuleEvaluation,
    AlertSeverity,
    AlertState,
)
from apps.alerts.services import ACTIVE_STATES, create_alert, transition_alert
from apps.devices.models import Device, Interface
from apps.metrics.models import MetricSample
from django.db import transaction

ALERT_RECOVERY_STABILITY_SECONDS = 45
MAX_CONDITION_SAMPLE_GAP_SECONDS = 600
_STATUS_METRICS = {"deviceUp", "ifOperStatus"}
_COMPARATORS: dict[str, Callable[[Decimal, Decimal], bool]] = {
    "gt": gt,
    "gte": ge,
    "lt": lt,
    "lte": le,
    "eq": eq,
    "ne": ne,
}


@transaction.atomic
def evaluate_metric_samples(samples: Sequence[MetricSample]) -> None:
    if not samples:
        return

    device_ids = {sample.device_id for sample in samples}
    interface_ids = {
        sample.interface_id for sample in samples if sample.interface_id is not None
    }
    devices = {
        device.pk: device
        for device in Device.objects.filter(
            pk__in=device_ids,
            is_active=True,
            site__is_active=True,
        ).select_related("site")
    }
    interfaces = {
        interface.pk: interface
        for interface in Interface.objects.filter(pk__in=interface_ids).select_related(
            "device"
        )
    }
    site_ids = {device.site_id for device in devices.values()}
    metrics = {
        sample.metric for sample in samples if sample.metric not in _STATUS_METRICS
    }
    rules_by_site_metric: dict[tuple[int, str], list[AlertRule]] = defaultdict(list)
    rules = AlertRule.objects.filter(
        site_id__in=site_ids,
        metric__in=metrics,
        is_enabled=True,
    ).select_related("device", "interface")
    for rule in rules:
        rules_by_site_metric[(rule.site_id, rule.metric)].append(rule)

    for sample in sorted(
        samples,
        key=lambda item: (item.observed_at, item.device_id, item.interface_id or 0),
    ):
        device = devices.get(sample.device_id)
        if device is None:
            continue
        interface = interfaces.get(sample.interface_id)
        if sample.interface_id is not None and (
            interface is None or interface.device_id != device.pk
        ):
            continue

        if sample.metric in _STATUS_METRICS:
            _evaluate_status(sample, device, interface)
            continue

        candidates = rules_by_site_metric[(device.site_id, sample.metric)]
        matching_rules = [
            rule
            for rule in candidates
            if (rule.device_id is None or rule.device_id == device.pk)
            and (rule.interface_id is None or rule.interface_id == sample.interface_id)
        ]
        if not matching_rules:
            continue

        if sample.counter_bits is not None:
            if sample.delta_value is None:
                for rule in matching_rules:
                    _reset_rule_condition(rule, device, interface, sample.observed_at)
                continue
            value = sample.delta_value
        else:
            value = sample.value

        for rule in matching_rules:
            _evaluate_rule(rule, device, interface, sample, value)


def _evaluate_status(
    sample: MetricSample,
    device: Device,
    interface: Interface | None,
) -> None:
    if sample.metric == "deviceUp":
        if interface is not None or sample.value not in (0, 1):
            return
        target = f"device:{device.pk}"
        title = f"{device.name} is down"
        severity = AlertSeverity.CRITICAL
    else:
        if interface is None or sample.value not in (0, 1):
            return
        target = f"interface:{interface.pk}"
        title = f"{device.name} interface {interface.name} is down"[:200]
        severity = AlertSeverity.MAJOR

    fingerprint = f"status:{target}"
    latest_alert = (
        Alert.objects.select_for_update()
        .filter(deduplication_key=fingerprint)
        .order_by("-triggered_at", "-pk")
        .first()
    )
    alert = (
        latest_alert
        if latest_alert is not None and latest_alert.state in ACTIVE_STATES
        else None
    )
    if latest_alert is not None and sample.observed_at <= latest_alert.last_seen_at:
        return
    if sample.value == 0:
        if alert is None:
            create_alert(
                deduplication_key=fingerprint,
                title=title,
                site=device.site,
                device=device,
                interface=interface,
                severity=severity,
                message="The latest poll reports this target as down.",
                observed_at=sample.observed_at,
            )
            return
        if sample.observed_at <= alert.last_seen_at:
            return
        alert.last_seen_at = sample.observed_at
        alert.recovery_started_at = None
        alert.save(update_fields=("last_seen_at", "recovery_started_at", "updated_at"))
        return

    if alert is None or sample.observed_at <= alert.last_seen_at:
        return
    if alert.recovery_started_at is None:
        alert.recovery_started_at = sample.observed_at
        alert.last_seen_at = sample.observed_at
        alert.save(update_fields=("last_seen_at", "recovery_started_at", "updated_at"))
        return

    alert.last_seen_at = sample.observed_at
    if sample.observed_at - alert.recovery_started_at >= timedelta(
        seconds=ALERT_RECOVERY_STABILITY_SECONDS
    ):
        alert.save(update_fields=("last_seen_at", "updated_at"))
        transition_alert(
            alert.pk,
            AlertState.RESOLVED,
            message="The target remained up through the recovery window.",
        )
        return
    alert.save(update_fields=("last_seen_at", "updated_at"))


def _evaluate_rule(
    rule: AlertRule,
    device: Device,
    interface: Interface | None,
    sample: MetricSample,
    value: Decimal,
) -> None:
    evaluation = _get_evaluation(rule, device, interface)
    if (
        evaluation.last_observed_at is not None
        and sample.observed_at <= evaluation.last_observed_at
    ):
        return

    if (
        evaluation.last_observed_at is not None
        and sample.observed_at - evaluation.last_observed_at
        > timedelta(seconds=MAX_CONDITION_SAMPLE_GAP_SECONDS)
    ):
        evaluation.condition_started_at = None

    matches = _COMPARATORS[rule.operator](value, rule.threshold)
    evaluation.last_observed_at = sample.observed_at
    if not matches:
        evaluation.condition_started_at = None
        evaluation.save(update_fields=("condition_started_at", "last_observed_at"))
        _resolve_rule_alert(rule, device, interface)
        return

    if evaluation.condition_started_at is None:
        evaluation.condition_started_at = sample.observed_at
    evaluation.save(update_fields=("condition_started_at", "last_observed_at"))
    duration = timedelta(seconds=rule.duration_seconds)
    if sample.observed_at - evaluation.condition_started_at < duration:
        return

    create_alert(
        deduplication_key=(
            f"rule:{rule.pk}:device:{device.pk}:interface:"
            f"{interface.pk if interface else 0}"
        ),
        title=f"{device.name}: {rule.name}"[:200],
        message=(
            f"{sample.metric} measured {value}; rule condition is "
            f"{rule.operator} {rule.threshold}."
        ),
        site=device.site,
        rule=rule,
        device=device,
        interface=interface,
        severity=rule.severity,
        observed_at=sample.observed_at,
    )


def _get_evaluation(
    rule: AlertRule,
    device: Device,
    interface: Interface | None,
) -> AlertRuleEvaluation:
    evaluation, _ = AlertRuleEvaluation.objects.get_or_create(
        rule=rule,
        device=device,
        interface=interface,
    )
    return evaluation


def _reset_rule_condition(
    rule: AlertRule,
    device: Device,
    interface: Interface | None,
    observed_at: datetime,
) -> None:
    evaluation = _get_evaluation(rule, device, interface)
    if (
        evaluation.last_observed_at is not None
        and observed_at <= evaluation.last_observed_at
    ):
        return
    evaluation.condition_started_at = None
    evaluation.last_observed_at = observed_at
    evaluation.save(update_fields=("condition_started_at", "last_observed_at"))


def _resolve_rule_alert(
    rule: AlertRule,
    device: Device,
    interface: Interface | None,
) -> None:
    alert = (
        Alert.objects.select_for_update()
        .filter(
            rule=rule,
            device=device,
            interface=interface,
            state__in=ACTIVE_STATES,
        )
        .first()
    )
    if alert is not None:
        transition_alert(
            alert.pk,
            AlertState.RESOLVED,
            message="The metric no longer meets the alert rule condition.",
        )
