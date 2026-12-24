from django.contrib import admin
from django.http import HttpRequest

from apps.accounts.permissions import Capability, has_capability
from apps.audit.models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    date_hierarchy = "occurred_at"
    list_display = (
        "occurred_at",
        "actor_username",
        "action",
        "target_type",
        "target_id",
        "target_label",
    )
    list_filter = ("action", "target_type")
    search_fields = (
        "actor_username",
        "actor_id",
        "target_type",
        "target_id",
        "target_label",
    )
    readonly_fields = (
        "occurred_at",
        "actor_id",
        "actor_username",
        "action",
        "target_type",
        "target_id",
        "target_label",
        "details",
    )
    actions = None

    def has_module_permission(self, request: HttpRequest) -> bool:
        return has_capability(request.user, Capability.AUDIT_VIEW)

    def has_view_permission(
        self, request: HttpRequest, obj: AuditEvent | None = None
    ) -> bool:
        return has_capability(request.user, Capability.AUDIT_VIEW)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: AuditEvent | None = None
    ) -> bool:
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: AuditEvent | None = None
    ) -> bool:
        return False
