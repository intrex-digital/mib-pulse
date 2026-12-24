import json
from datetime import timedelta
from json import JSONDecodeError

from django.contrib.auth import login
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect

from apps.accounts.mfa import (
    clear_totp_challenge,
    consume_authentication_factor,
    pending_totp_user,
)
from apps.accounts.models import User
from apps.accounts.services import (
    clear_totp_failures,
    record_totp_failure,
    totp_is_locked,
)
from apps.accounts.totp import (
    RECOVERY_CODE_COUNT,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_recovery_codes,
    generate_totp_secret,
    provisioning_uri,
    verify_totp_code,
)
from apps.audit.services import record_event

TOTP_PENDING_LIFETIME = timedelta(minutes=10)
MAX_FACTOR_INPUT_LENGTH = 64


def _json_payload(
    request: HttpRequest, *, allowed_fields: set[str]
) -> dict[str, object] | JsonResponse:
    if request.content_type != "application/json":
        return JsonResponse(
            {"detail": "Expected a JSON request."},
            status=415,
        )
    try:
        payload = json.loads(request.body)
    except (JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"detail": "Invalid request body."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Invalid request body."}, status=400)
    if payload.keys() - allowed_fields:
        return JsonResponse({"detail": "Unexpected request field."}, status=400)
    return payload


def _factor_input(
    payload: dict[str, object], *, allow_recovery_code: bool
) -> tuple[str | None, str | None] | JsonResponse:
    if not allow_recovery_code and "recoveryCode" in payload:
        return JsonResponse(
            {"detail": "Recovery codes are not accepted for this operation."},
            status=400,
        )
    code = payload.get("code")
    recovery_code = payload.get("recoveryCode") if allow_recovery_code else None
    if (code is None) == (recovery_code is None):
        return JsonResponse(
            {"detail": "Provide one authentication code."},
            status=400,
        )
    if code is not None and (
        not isinstance(code, str) or len(code) > MAX_FACTOR_INPUT_LENGTH
    ):
        return JsonResponse({"detail": "Invalid authentication code."}, status=400)
    if recovery_code is not None and (
        not isinstance(recovery_code, str)
        or len(recovery_code) > MAX_FACTOR_INPUT_LENGTH
    ):
        return JsonResponse({"detail": "Invalid authentication code."}, status=400)
    return code, recovery_code


def _authenticated(request: HttpRequest) -> bool:
    return request.user.is_authenticated


@never_cache
def totp_status(request: HttpRequest) -> JsonResponse:
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if not _authenticated(request):
        return JsonResponse({"detail": "Authentication required."}, status=401)
    return JsonResponse(
        {
            "enabled": request.user.totp_enabled,
            "recoveryCodesRemaining": len(request.user.totp_recovery_code_hashes),
        }
    )


@never_cache
@csrf_protect
def totp_setup(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if not _authenticated(request):
        return JsonResponse({"detail": "Authentication required."}, status=401)
    payload = _json_payload(request, allowed_fields={"password"})
    if isinstance(payload, JsonResponse):
        return payload

    password = payload.get("password")
    if not isinstance(password, str) or not password or len(password) > 1024:
        return JsonResponse({"detail": "Password is required."}, status=400)

    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if not user.check_password(password):
            return JsonResponse({"detail": "Invalid password."}, status=401)
        if user.totp_enabled:
            return JsonResponse({"detail": "TOTP is already enabled."}, status=409)
        secret = generate_totp_secret()
        encrypted_secret = encrypt_totp_secret(secret)
        user.totp_pending_secret_encrypted = encrypted_secret
        user.totp_pending_expires_at = timezone.now() + TOTP_PENDING_LIFETIME
        user.save(
            update_fields=[
                "totp_pending_secret_encrypted",
                "totp_pending_expires_at",
            ]
        )
        record_event(
            actor=user,
            action="auth.totp_setup_started",
            target_type="user",
            target_id=user.pk,
            target_label=user.get_username(),
        )
    return JsonResponse(
        {
            "secret": secret,
            "provisioningUri": provisioning_uri(secret, user.get_username()),
            "expiresIn": int(TOTP_PENDING_LIFETIME.total_seconds()),
        },
        status=201,
    )


@never_cache
@csrf_protect
def totp_enable(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if not _authenticated(request):
        return JsonResponse({"detail": "Authentication required."}, status=401)
    payload = _json_payload(request, allowed_fields={"code"})
    if isinstance(payload, JsonResponse):
        return payload
    factor = _factor_input(payload, allow_recovery_code=False)
    if isinstance(factor, JsonResponse):
        return factor
    code, _ = factor
    if code is None:
        return JsonResponse({"detail": "Invalid authenticator code."}, status=400)
    if totp_is_locked(request, request.user):
        return JsonResponse(
            {"detail": "Authentication temporarily locked."}, status=429
        )

    failure = False
    expired = False
    recovery_codes: list[str] = []
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        pending_expires_at = user.totp_pending_expires_at
        if user.totp_enabled:
            return JsonResponse({"detail": "TOTP is already enabled."}, status=409)
        if (
            not user.totp_pending_secret_encrypted
            or pending_expires_at is None
            or pending_expires_at <= timezone.now()
        ):
            user.totp_pending_secret_encrypted = ""
            user.totp_pending_expires_at = None
            user.save(
                update_fields=[
                    "totp_pending_secret_encrypted",
                    "totp_pending_expires_at",
                ]
            )
            expired = True
        else:
            step = verify_totp_code(
                decrypt_totp_secret(user.totp_pending_secret_encrypted),
                code,
            )
            if step is None:
                failure = True
            else:
                recovery_codes, recovery_hashes = generate_recovery_codes()
                user.totp_secret_encrypted = user.totp_pending_secret_encrypted
                user.totp_pending_secret_encrypted = ""
                user.totp_pending_expires_at = None
                user.totp_last_step = step
                user.totp_recovery_code_hashes = recovery_hashes
                user.save(
                    update_fields=[
                        "totp_secret_encrypted",
                        "totp_pending_secret_encrypted",
                        "totp_pending_expires_at",
                        "totp_last_step",
                        "totp_recovery_code_hashes",
                    ]
                )
                clear_totp_failures(request, user)
                record_event(
                    actor=user,
                    action="auth.totp_enabled",
                    target_type="user",
                    target_id=user.pk,
                    target_label=user.get_username(),
                    details={"recovery_code_count": RECOVERY_CODE_COUNT},
                )

    if expired:
        return JsonResponse(
            {"detail": "The setup expired. Start TOTP setup again."},
            status=400,
        )
    if failure:
        record_totp_failure(request, request.user)
        return JsonResponse({"detail": "Invalid authenticator code."}, status=401)
    return JsonResponse({"enabled": True, "recoveryCodes": recovery_codes})


@never_cache
@csrf_protect
def verify_login_totp(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    payload = _json_payload(request, allowed_fields={"code", "recoveryCode"})
    if isinstance(payload, JsonResponse):
        return payload
    factor = _factor_input(payload, allow_recovery_code=True)
    if isinstance(factor, JsonResponse):
        return factor
    code, recovery_code = factor
    user = pending_totp_user(request)
    if user is None:
        return JsonResponse(
            {"detail": "Invalid or expired authentication."}, status=401
        )
    if totp_is_locked(request, user):
        return JsonResponse(
            {"detail": "Authentication temporarily locked."},
            status=429,
        )

    factor_used: str | None = None
    with transaction.atomic():
        try:
            user = User.objects.select_for_update().get(pk=user.pk, is_active=True)
        except User.DoesNotExist:
            clear_totp_challenge(request)
            return JsonResponse(
                {"detail": "Invalid or expired authentication."},
                status=401,
            )
        if user.totp_enabled:
            factor_used = consume_authentication_factor(
                user,
                code=code,
                recovery_code=recovery_code,
            )
        if factor_used is not None:
            clear_totp_failures(request, user)
            record_event(
                actor=user,
                action="auth.login",
                target_type="user",
                target_id=user.pk,
                target_label=user.get_username(),
                details={"factor": factor_used},
            )

    if factor_used is None:
        record_totp_failure(request, user)
        return JsonResponse(
            {"detail": "Invalid or expired authentication code."},
            status=401,
        )

    clear_totp_challenge(request)
    request.session.set_expiry(None)
    login(request, user)
    return JsonResponse(
        {"user": {"id": user.pk, "username": user.get_username()}},
    )


@never_cache
@csrf_protect
def totp_disable(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if not _authenticated(request):
        return JsonResponse({"detail": "Authentication required."}, status=401)
    payload = _json_payload(
        request,
        allowed_fields={"password", "code", "recoveryCode"},
    )
    if isinstance(payload, JsonResponse):
        return payload
    password = payload.get("password")
    if not isinstance(password, str) or not password or len(password) > 1024:
        return JsonResponse({"detail": "Password is required."}, status=400)
    factor = _factor_input(payload, allow_recovery_code=True)
    if isinstance(factor, JsonResponse):
        return factor
    code, recovery_code = factor
    if totp_is_locked(request, request.user):
        return JsonResponse(
            {"detail": "Authentication temporarily locked."},
            status=429,
        )

    failure = False
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if not user.totp_enabled:
            return JsonResponse({"detail": "TOTP is not enabled."}, status=409)
        if not user.check_password(password):
            return JsonResponse({"detail": "Invalid credentials."}, status=401)
        factor_used = consume_authentication_factor(
            user,
            code=code,
            recovery_code=recovery_code,
        )
        if factor_used is None:
            failure = True
        else:
            user.totp_secret_encrypted = ""
            user.totp_pending_secret_encrypted = ""
            user.totp_pending_expires_at = None
            user.totp_last_step = None
            user.totp_recovery_code_hashes = []
            user.save(
                update_fields=[
                    "totp_secret_encrypted",
                    "totp_pending_secret_encrypted",
                    "totp_pending_expires_at",
                    "totp_last_step",
                    "totp_recovery_code_hashes",
                ]
            )
            clear_totp_failures(request, user)
            record_event(
                actor=user,
                action="auth.totp_disabled",
                target_type="user",
                target_id=user.pk,
                target_label=user.get_username(),
                details={"factor": factor_used},
            )

    if failure:
        record_totp_failure(request, request.user)
        return JsonResponse({"detail": "Invalid credentials."}, status=401)
    return JsonResponse({"enabled": False})
