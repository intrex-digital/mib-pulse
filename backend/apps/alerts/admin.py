from django.contrib import admin

from apps.alerts.models import Alert, AlertHistory, AlertRule


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "site", "metric", "severity", "is_enabled", "updated_at")
    list_filter = ("site", "severity", "is_enabled")
    search_fields = ("name", "metric", "description")
    readonly_fields = (
        "site",
        "device",
        "interface",
        "name",
        "description",
        "metric",
        "operator",
        "threshold",
        "duration_seconds",
        "severity",
        "is_enabled",
        "created_by",
        "created_at",
        "updated_at",
    )

    def has_view_permission(self, request, obj=None) -> bool:
        return request.user.is_active and request.user.is_staff

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


class AlertHistoryInline(admin.TabularInline):
    model = AlertHistory
    extra = 0
    can_delete = False
    readonly_fields = ("from_state", "to_state", "occurred_at", "actor", "message")

    def has_add_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("title", "site", "severity", "state", "triggered_at")
    list_filter = ("site", "severity", "state")
    search_fields = ("title", "message", "deduplication_key")
    readonly_fields = (
        "triggered_at",
        "last_seen_at",
        "acknowledged_at",
        "acknowledged_by",
        "resolved_at",
        "resolved_by",
    )
    inlines = (AlertHistoryInline,)

    def has_view_permission(self, request, obj=None) -> bool:
        return request.user.is_active and request.user.is_staff

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(AlertHistory)
class AlertHistoryAdmin(admin.ModelAdmin):
    list_display = ("alert", "from_state", "to_state", "occurred_at", "actor")
    list_filter = ("to_state",)
    readonly_fields = (
        "alert",
        "from_state",
        "to_state",
        "occurred_at",
        "actor",
        "message",
    )

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
