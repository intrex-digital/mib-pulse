import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone

from apps.accounts.models import LoginAttempt

MAX_LOGIN_FAILURES = 5
LOGIN_FAILURE_WINDOW = timedelta(minutes=15)
LOGIN_LOCKOUT_PERIOD = timedelta(minutes=15)
LOGIN_ATTEMPT_RETENTION = timedelta(days=1)


def _login_identity_hash(request: HttpRequest | None, identifier: str) -> str:
    client_address = ""
    if request is not None:
        client_address = request.META.get("HTTP_X_REAL_IP") or request.META.get(
            "REMOTE_ADDR", ""
        )
    identity = f"{client_address}\0{identifier.casefold()}".encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        identity,
        hashlib.sha256,
    ).hexdigest()


def authenticate_with_limit(
    request: HttpRequest | None, identifier: str, password: str
) -> AbstractBaseUser | None:
    now = timezone.now()
    identity_hash = _login_identity_hash(request, identifier)

    with transaction.atomic():
        LoginAttempt.objects.filter(
            updated_at__lt=now - LOGIN_ATTEMPT_RETENTION
        ).delete()
        attempt, _ = LoginAttempt.objects.select_for_update().get_or_create(
            identity_hash=identity_hash,
            defaults={"window_started_at": now},
        )

        if attempt.locked_until and attempt.locked_until > now:
            return None

        if attempt.window_started_at + LOGIN_FAILURE_WINDOW <= now:
            attempt.failures = 0
            attempt.window_started_at = now
            attempt.locked_until = None

        user_model = get_user_model()
        try:
            user = user_model._default_manager.get(
                Q(username__iexact=identifier) | Q(email__iexact=identifier)
            )
        except (user_model.DoesNotExist, user_model.MultipleObjectsReturned):
            user_model().set_password(password)
            user = None

        if (
            user is not None
            and user.check_password(password)
            and ModelBackend().user_can_authenticate(user)
        ):
            attempt.delete()
            return user

        attempt.failures += 1
        if attempt.failures >= MAX_LOGIN_FAILURES:
            attempt.locked_until = now + LOGIN_LOCKOUT_PERIOD
        attempt.save(
            update_fields=[
                "failures",
                "window_started_at",
                "locked_until",
                "updated_at",
            ]
        )
        return None
