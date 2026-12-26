from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import (
    Capability,
    HasCapability,
    accessible_sites,
    restrict_queryset_to_user_sites,
)
from apps.alerts.models import Alert, AlertHistory, AlertRule, AlertState
from apps.alerts.serializers import (
    AlertHistorySerializer,
    AlertRuleSerializer,
    AlertRuleWriteSerializer,
    AlertSerializer,
)
from apps.alerts.services import (
    InvalidAlertTransition,
    reset_alert_rule,
    transition_alert,
)
from apps.audit.services import record_event


def _get_rule_for_user(request: Request, rule_id: int) -> AlertRule:
    rules = restrict_queryset_to_user_sites(
        request.user,
        AlertRule.objects.select_related("site", "device", "interface"),
    )
    rule = rules.filter(pk=rule_id).first()
    if rule is None:
        raise NotFound("Alert rule not found.")
    return rule


def _get_alert_for_user(request: Request, alert_id: int) -> Alert:
    alerts = restrict_queryset_to_user_sites(
        request.user,
        Alert.objects.select_related(
            "site",
            "rule",
            "device",
            "interface",
            "acknowledged_by",
            "resolved_by",
        ).prefetch_related("email_deliveries", "telegram_deliveries"),
    )
    alert = alerts.filter(pk=alert_id).first()
    if alert is None:
        raise NotFound("Alert not found.")
    return alert


@method_decorator(never_cache, name="dispatch")
class AlertRuleListView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)

    def get_permissions(self) -> list[BasePermission]:
        self.required_capability = (
            Capability.ALERT_MANAGE
            if self.request.method == "POST"
            else Capability.ALERT_VIEW
        )
        return super().get_permissions()

    def get(self, request: Request) -> Response:
        rules = restrict_queryset_to_user_sites(
            request.user,
            AlertRule.objects.select_related("site", "device", "interface"),
        )
        return Response({"rules": AlertRuleSerializer(rules, many=True).data})

    def post(self, request: Request) -> Response:
        serializer = AlertRuleWriteSerializer(
            data=request.data,
            context={"accessible_sites": accessible_sites(request.user)},
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            rule = serializer.save(created_by=request.user)
            record_event(
                actor=request.user,
                action="alert_rule.created",
                target_type="alert_rule",
                target_id=rule.pk,
                target_label=rule.name,
                details={"metric": rule.metric, "severity": rule.severity},
            )
        return Response(
            AlertRuleSerializer(rule).data,
            status=status.HTTP_201_CREATED,
        )


@method_decorator(never_cache, name="dispatch")
class AlertRuleDetailView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)

    def get_permissions(self) -> list[BasePermission]:
        self.required_capability = (
            Capability.ALERT_MANAGE
            if self.request.method in {"PATCH", "DELETE"}
            else Capability.ALERT_VIEW
        )
        return super().get_permissions()

    def get(self, request: Request, rule_id: int) -> Response:
        rule = _get_rule_for_user(request, rule_id)
        return Response(AlertRuleSerializer(rule).data)

    def patch(self, request: Request, rule_id: int) -> Response:
        with transaction.atomic():
            rule = _get_rule_for_user(request, rule_id)
            serializer = AlertRuleWriteSerializer(
                rule,
                data=request.data,
                partial=True,
                context={"accessible_sites": accessible_sites(request.user)},
            )
            serializer.is_valid(raise_exception=True)
            previous_config = (
                rule.site_id,
                rule.device_id,
                rule.interface_id,
                rule.name,
                rule.metric,
                rule.operator,
                rule.threshold,
                rule.duration_seconds,
                rule.severity,
                rule.is_enabled,
            )
            rule = serializer.save()
            current_config = (
                rule.site_id,
                rule.device_id,
                rule.interface_id,
                rule.name,
                rule.metric,
                rule.operator,
                rule.threshold,
                rule.duration_seconds,
                rule.severity,
                rule.is_enabled,
            )
            if current_config != previous_config:
                reset_alert_rule(rule, actor=request.user)
            record_event(
                actor=request.user,
                action="alert_rule.updated",
                target_type="alert_rule",
                target_id=rule.pk,
                target_label=rule.name,
                details={"metric": rule.metric, "severity": rule.severity},
            )
        return Response(AlertRuleSerializer(rule).data)

    def delete(self, request: Request, rule_id: int) -> Response:
        with transaction.atomic():
            rule = _get_rule_for_user(request, rule_id)
            if rule.is_enabled:
                rule.is_enabled = False
                rule.save(update_fields=("is_enabled", "updated_at"))
                reset_alert_rule(
                    rule,
                    actor=request.user,
                    message="The alert rule was disabled.",
                )
                record_event(
                    actor=request.user,
                    action="alert_rule.disabled",
                    target_type="alert_rule",
                    target_id=rule.pk,
                    target_label=rule.name,
                )
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(never_cache, name="dispatch")
class AlertListView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.ALERT_VIEW

    def get(self, request: Request) -> Response:
        alerts = restrict_queryset_to_user_sites(
            request.user,
            Alert.objects.select_related(
                "site",
                "rule",
                "device",
                "interface",
                "acknowledged_by",
                "resolved_by",
            ).prefetch_related("email_deliveries", "telegram_deliveries"),
        )
        state = request.query_params.get("state")
        if state:
            if state not in AlertState.values:
                raise ValidationError({"state": "Unsupported alert state."})
            alerts = alerts.filter(state=state)
        return Response({"alerts": AlertSerializer(alerts, many=True).data})


@method_decorator(never_cache, name="dispatch")
class AlertDetailView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.ALERT_VIEW

    def get(self, request: Request, alert_id: int) -> Response:
        return Response(AlertSerializer(_get_alert_for_user(request, alert_id)).data)


@method_decorator(never_cache, name="dispatch")
class AlertAcknowledgeView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.ALERT_MANAGE

    def post(self, request: Request, alert_id: int) -> Response:
        alert = _get_alert_for_user(request, alert_id)
        try:
            alert = transition_alert(
                alert.pk,
                AlertState.ACKNOWLEDGED,
                actor=request.user,
                message="Acknowledged from the web app.",
            )
        except InvalidAlertTransition:
            return Response(
                {"detail": "This alert can no longer be acknowledged."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(AlertSerializer(alert).data)


@method_decorator(never_cache, name="dispatch")
class AlertHistoryListView(APIView):
    permission_classes = (IsAuthenticated, HasCapability)
    required_capability = Capability.ALERT_VIEW

    def get(self, request: Request, alert_id: int) -> Response:
        _get_alert_for_user(request, alert_id)
        history = AlertHistory.objects.filter(alert_id=alert_id).select_related("actor")
        return Response({"history": AlertHistorySerializer(history, many=True).data})


__all__ = [
    "AlertDetailView",
    "AlertAcknowledgeView",
    "AlertHistoryListView",
    "AlertListView",
    "AlertRuleDetailView",
    "AlertRuleListView",
]
