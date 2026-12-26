import json
from json import JSONDecodeError

from django.contrib.auth import authenticate, login, logout
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie

from apps.accounts.mfa import begin_totp_challenge, clear_totp_challenge
from apps.accounts.models import User
from apps.accounts.permissions import Capability, has_capability
from apps.audit.services import record_event

MAX_IDENTIFIER_LENGTH = 254
MAX_PASSWORD_LENGTH = 1024


@never_cache
@ensure_csrf_cookie
def csrf_token(request: HttpRequest) -> JsonResponse:
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    return JsonResponse({"csrfToken": get_token(request)})


@never_cache
def session_view(request: HttpRequest) -> JsonResponse:
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Authentication required."}, status=401)

    user: User = request.user
    return JsonResponse(
        {
            "user": {
                "id": user.pk,
                "username": user.get_username(),
                "email": user.email,
                "firstName": user.first_name,
                "lastName": user.last_name,
                "role": user.role,
                "roleLabel": user.get_role_display(),
                "canManageUsers": has_capability(user, Capability.USER_MANAGE),
                "canViewDevices": has_capability(user, Capability.DEVICE_VIEW),
                "canManageDevices": has_capability(user, Capability.DEVICE_MANAGE),
                "canViewAlerts": has_capability(user, Capability.ALERT_VIEW),
                "canManageAlerts": has_capability(user, Capability.ALERT_MANAGE),
                "canManageSystem": has_capability(user, Capability.SYSTEM_MANAGE),
            }
        }
    )


@never_cache
@csrf_protect
def login_view(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    if request.content_type != "application/json":
        return JsonResponse({"detail": "Expected a JSON request."}, status=415)

    try:
        payload = json.loads(request.body)
    except (JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"detail": "Invalid request body."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Invalid request body."}, status=400)

    identifier = payload.get("identifier")
    password = payload.get("password")
    if (
        not isinstance(identifier, str)
        or not identifier.strip()
        or len(identifier) > MAX_IDENTIFIER_LENGTH
        or not isinstance(password, str)
        or not password
        or len(password) > MAX_PASSWORD_LENGTH
    ):
        return JsonResponse(
            {"detail": "Identifier and password are required."},
            status=400,
        )

    user = authenticate(request, username=identifier.strip(), password=password)
    if user is None:
        return JsonResponse(
            {"detail": "Invalid username/email or password."},
            status=401,
        )

    if user.totp_enabled:
        if request.user.is_authenticated:
            previous_user = request.user
            record_event(
                actor=previous_user,
                action="auth.logout",
                target_type="user",
                target_id=previous_user.pk,
                target_label=previous_user.get_username(),
            )
            logout(request)
        begin_totp_challenge(request, user)
        return JsonResponse({"totpRequired": True})

    clear_totp_challenge(request)
    record_event(
        actor=user,
        action="auth.login",
        target_type="user",
        target_id=user.pk,
        target_label=user.get_username(),
    )
    login(request, user)
    return JsonResponse(
        {"user": {"id": user.pk, "username": user.get_username()}},
    )


@never_cache
@csrf_protect
def logout_view(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    user = request.user if request.user.is_authenticated else None
    if user is not None:
        record_event(
            actor=user,
            action="auth.logout",
            target_type="user",
            target_id=user.pk,
            target_label=user.get_username(),
        )
    logout(request)
    return HttpResponse(status=204)
