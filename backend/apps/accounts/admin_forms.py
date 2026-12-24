from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.mfa import consume_authentication_factor
from apps.accounts.models import User
from apps.accounts.services import (
    clear_totp_failures,
    record_totp_failure,
    totp_is_locked,
)
from apps.audit.services import record_event


class TOTPAdminAuthenticationForm(AdminAuthenticationForm):
    totp_code = forms.CharField(
        label="Authenticator code",
        required=False,
        max_length=6,
        help_text="Required only when TOTP is enabled for your account.",
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code"}),
    )
    recovery_code = forms.CharField(
        label="Recovery code",
        required=False,
        max_length=39,
        help_text="Use one unused recovery code instead of an authenticator code.",
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code"}),
    )

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean()
        user = self.get_user()
        if user is None or not user.totp_enabled:
            return cleaned_data
        if totp_is_locked(self.request, user):
            raise ValidationError("Authentication temporarily locked.")

        code = cleaned_data.get("totp_code")
        recovery_code = cleaned_data.get("recovery_code")
        if bool(code) == bool(recovery_code):
            record_totp_failure(self.request, user)
            raise ValidationError("Enter one authenticator or recovery code.")

        factor_used: str | None = None
        with transaction.atomic():
            try:
                locked_user = User.objects.select_for_update().get(
                    pk=user.pk,
                    is_active=True,
                )
            except User.DoesNotExist:
                raise ValidationError("Invalid credentials.") from None
            factor_used = consume_authentication_factor(
                locked_user,
                code=code if isinstance(code, str) else None,
                recovery_code=(
                    recovery_code if isinstance(recovery_code, str) else None
                ),
            )
            if factor_used is not None:
                clear_totp_failures(self.request, locked_user)
                record_event(
                    actor=locked_user,
                    action="auth.login",
                    target_type="user",
                    target_id=locked_user.pk,
                    target_label=locked_user.get_username(),
                    details={"factor": factor_used, "client": "admin"},
                )

        if factor_used is None:
            record_totp_failure(self.request, user)
            raise ValidationError("Invalid authenticator or recovery code.")
        return cleaned_data
