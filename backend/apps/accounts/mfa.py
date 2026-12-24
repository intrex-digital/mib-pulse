import time

from django.http import HttpRequest

from apps.accounts.models import User
from apps.accounts.totp import (
    consume_recovery_code,
    decrypt_totp_secret,
    verify_totp_code,
)

TOTP_PENDING_USER_SESSION_KEY = "accounts.totp_pending_user_id"
TOTP_PENDING_EXPIRY_SESSION_KEY = "accounts.totp_pending_expires_at"
TOTP_CHALLENGE_TTL_SECONDS = 300


def begin_totp_challenge(request: HttpRequest, user: User) -> None:
    request.session.cycle_key()
    request.session[TOTP_PENDING_USER_SESSION_KEY] = str(user.pk)
    request.session[TOTP_PENDING_EXPIRY_SESSION_KEY] = (
        int(time.time()) + TOTP_CHALLENGE_TTL_SECONDS
    )
    request.session.set_expiry(TOTP_CHALLENGE_TTL_SECONDS)


def pending_totp_user(request: HttpRequest) -> User | None:
    user_id = request.session.get(TOTP_PENDING_USER_SESSION_KEY)
    expires_at = request.session.get(TOTP_PENDING_EXPIRY_SESSION_KEY)
    try:
        if not user_id or int(expires_at) <= int(time.time()):
            clear_totp_challenge(request)
            return None
        return User.objects.get(pk=user_id, is_active=True)
    except (TypeError, ValueError, User.DoesNotExist):
        clear_totp_challenge(request)
        return None


def clear_totp_challenge(request: HttpRequest) -> None:
    request.session.pop(TOTP_PENDING_USER_SESSION_KEY, None)
    request.session.pop(TOTP_PENDING_EXPIRY_SESSION_KEY, None)
    request.session.set_expiry(None)


def consume_authentication_factor(
    user: User,
    *,
    code: str | None = None,
    recovery_code: str | None = None,
) -> str | None:
    if code is not None:
        if not user.totp_secret_encrypted:
            return None
        step = verify_totp_code(
            decrypt_totp_secret(user.totp_secret_encrypted),
            code,
            last_step=user.totp_last_step,
        )
        if step is None:
            return None
        user.totp_last_step = step
        user.save(update_fields=["totp_last_step"])
        return "totp"

    if recovery_code is not None:
        remaining_hashes = consume_recovery_code(
            recovery_code,
            user.totp_recovery_code_hashes,
        )
        if remaining_hashes is None:
            return None
        user.totp_recovery_code_hashes = remaining_hashes
        user.save(update_fields=["totp_recovery_code_hashes"])
        return "recovery_code"

    return None
