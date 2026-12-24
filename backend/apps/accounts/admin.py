from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpRequest

from apps.accounts.models import Site, User
from apps.accounts.permissions import Capability, has_capability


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


admin.site.register(User, AccountsUserAdmin)
