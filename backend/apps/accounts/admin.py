from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserCreationForm
from django.db.models import QuerySet
from django.forms import ModelForm
from django.forms.models import BaseInlineFormSet
from django.http import HttpRequest

from apps.accounts.admin_forms import TOTPAdminAuthenticationForm
from apps.accounts.models import Site, User
from apps.accounts.permissions import Capability, has_capability
from apps.audit.services import record_event


class AccountsUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "role", "sites")


class AccountsUserAdmin(DjangoUserAdmin):
    add_form = AccountsUserCreationForm
    fieldsets = DjangoUserAdmin.fieldsets + (("Access", {"fields": ("role", "sites")}),)
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "username",
                    "email",
                    "role",
                    "sites",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    def has_module_permission(self, request: HttpRequest) -> bool:
        return has_capability(request.user, Capability.USER_MANAGE)

    def has_view_permission(
        self, request: HttpRequest, obj: User | None = None
    ) -> bool:
        return has_capability(request.user, Capability.USER_MANAGE)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return has_capability(request.user, Capability.USER_MANAGE)

    def has_change_permission(
        self, request: HttpRequest, obj: User | None = None
    ) -> bool:
        return has_capability(request.user, Capability.USER_MANAGE)

    def has_delete_permission(
        self, request: HttpRequest, obj: User | None = None
    ) -> bool:
        return has_capability(request.user, Capability.USER_MANAGE)

    def save_model(
        self, request: HttpRequest, obj: User, form: ModelForm, change: bool
    ) -> None:
        previous = User.objects.get(pk=obj.pk) if change else None
        super().save_model(request, obj, form, change)
        if previous is None:
            record_event(
                actor=request.user,
                action="user.created",
                target_type="user",
                target_id=obj.pk,
                target_label=obj.get_username(),
            )
            return

        if previous.role != obj.role:
            record_event(
                actor=request.user,
                action="user.role_changed",
                target_type="user",
                target_id=obj.pk,
                target_label=obj.get_username(),
                details={"old_role": previous.role, "new_role": obj.role},
            )

        changed_fields = [
            field for field in form.changed_data if field not in {"role", "sites"}
        ]
        if changed_fields:
            record_event(
                actor=request.user,
                action="user.updated",
                target_type="user",
                target_id=obj.pk,
                target_label=obj.get_username(),
                details={"changed_fields": changed_fields},
            )

    def save_related(
        self,
        request: HttpRequest,
        form: ModelForm,
        formsets: list[BaseInlineFormSet],
        change: bool,
    ) -> None:
        previous_site_ids = set(form.instance.sites.values_list("pk", flat=True))
        new_site_ids = {site.pk for site in form.cleaned_data.get("sites", [])}
        super().save_related(request, form, formsets, change)
        if previous_site_ids != new_site_ids:
            record_event(
                actor=request.user,
                action="user.sites_changed",
                target_type="user",
                target_id=form.instance.pk,
                target_label=form.instance.get_username(),
                details={
                    "added_site_ids": sorted(new_site_ids - previous_site_ids),
                    "removed_site_ids": sorted(previous_site_ids - new_site_ids),
                },
            )

    def delete_model(self, request: HttpRequest, obj: User) -> None:
        record_event(
            actor=request.user,
            action="user.deleted",
            target_type="user",
            target_id=obj.pk,
            target_label=obj.get_username(),
        )
        super().delete_model(request, obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[User]) -> None:
        for obj in queryset:
            record_event(
                actor=request.user,
                action="user.deleted",
                target_type="user",
                target_id=obj.pk,
                target_label=obj.get_username(),
            )
        super().delete_queryset(request, queryset)


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)

    def has_module_permission(self, request: HttpRequest) -> bool:
        return has_capability(request.user, Capability.SITE_MANAGE)

    def has_view_permission(
        self, request: HttpRequest, obj: Site | None = None
    ) -> bool:
        return has_capability(request.user, Capability.SITE_MANAGE)

    def has_add_permission(self, request: HttpRequest) -> bool:
        return has_capability(request.user, Capability.SITE_MANAGE)

    def has_change_permission(
        self, request: HttpRequest, obj: Site | None = None
    ) -> bool:
        return has_capability(request.user, Capability.SITE_MANAGE)

    def has_delete_permission(
        self, request: HttpRequest, obj: Site | None = None
    ) -> bool:
        return has_capability(request.user, Capability.SITE_MANAGE)

    def save_model(
        self, request: HttpRequest, obj: Site, form: ModelForm, change: bool
    ) -> None:
        previous = Site.objects.get(pk=obj.pk) if change else None
        super().save_model(request, obj, form, change)
        if previous is None:
            record_event(
                actor=request.user,
                action="site.created",
                target_type="site",
                target_id=obj.pk,
                target_label=obj.name,
                details={"name": obj.name, "is_active": obj.is_active},
            )
        elif previous.name != obj.name or previous.is_active != obj.is_active:
            record_event(
                actor=request.user,
                action="site.updated",
                target_type="site",
                target_id=obj.pk,
                target_label=obj.name,
                details={
                    "old_name": previous.name,
                    "new_name": obj.name,
                    "old_is_active": previous.is_active,
                    "new_is_active": obj.is_active,
                },
            )

    def delete_model(self, request: HttpRequest, obj: Site) -> None:
        record_event(
            actor=request.user,
            action="site.deleted",
            target_type="site",
            target_id=obj.pk,
            target_label=obj.name,
            details={"name": obj.name},
        )
        super().delete_model(request, obj)

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Site]) -> None:
        for obj in queryset:
            record_event(
                actor=request.user,
                action="site.deleted",
                target_type="site",
                target_id=obj.pk,
                target_label=obj.name,
                details={"name": obj.name},
            )
        super().delete_queryset(request, queryset)


admin.site.register(User, AccountsUserAdmin)
admin.site.login_form = TOTPAdminAuthenticationForm
admin.site.login_template = "accounts/admin_login.html"
