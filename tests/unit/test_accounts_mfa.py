import base64
import json
import time

import pytest
from apps.accounts.mfa import TOTP_PENDING_EXPIRY_SESSION_KEY
from apps.accounts.models import User, UserRole
from apps.accounts.totp import decrypt_totp_secret, generate_totp_code
from apps.audit.models import AuditEvent
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

PASSWORD = "a-strong-password"


@pytest.fixture
def totp_encryption_key(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.urlsafe_b64encode(bytes(range(32))).decode("ascii")
    monkeypatch.setenv("TOTP_ENCRYPTION_KEY", key)


def _post_json(
    client: Client,
    url_name: str,
    payload: dict[str, str],
    csrf_token: str | None = None,
) -> HttpResponse:
    headers = {"HTTP_X_CSRFTOKEN": csrf_token} if csrf_token else {}
    return client.post(
        reverse(url_name),
        data=json.dumps(payload),
        content_type="application/json",
        **headers,
    )


def _create_user(
    username: str = "operator",
    role: UserRole = UserRole.READ_ONLY_VIEWER,
) -> User:
    return User.objects.create_user(
        username=username,
        email="",
        password=PASSWORD,
        role=role,
    )


def _enroll_user(user: User) -> tuple[Client, list[str]]:
    client = Client()
    client.force_login(user)

    setup_response = _post_json(
        client,
        "accounts:totp-setup",
        {"password": PASSWORD},
    )
    assert setup_response.status_code == 201
    secret = setup_response.json()["secret"]
    user.refresh_from_db()
    assert secret not in user.totp_pending_secret_encrypted

    step = int(time.time() // 30)
    enable_response = _post_json(
        client,
        "accounts:totp-enable",
        {"code": generate_totp_code(secret, step)},
    )
    assert enable_response.status_code == 200
    user.refresh_from_db()
    assert user.totp_enabled
    assert secret not in user.totp_secret_encrypted
    assert len(user.totp_recovery_code_hashes) == 8
    return client, enable_response.json()["recoveryCodes"]


def _login_with_password(client: Client, username: str = "operator"):
    return _post_json(
        client,
        "accounts:login",
        {"identifier": username, "password": PASSWORD},
    )


def test_totp_enrollment_requires_authentication_password_and_csrf(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    anonymous_client = Client()
    denied = _post_json(
        anonymous_client,
        "accounts:totp-setup",
        {"password": PASSWORD},
    )
    assert denied.status_code == 401

    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    rejected = _post_json(client, "accounts:totp-setup", {"password": PASSWORD})
    assert rejected.status_code == 403

    csrf_response = client.get(reverse("accounts:csrf"))
    csrf_token = csrf_response.json()["csrfToken"]
    wrong_password = _post_json(
        client,
        "accounts:totp-setup",
        {"password": "wrong-password"},
        csrf_token,
    )
    assert wrong_password.status_code == 401

    unexpected_field = _post_json(
        client,
        "accounts:totp-setup",
        {"password": PASSWORD, "extra": "unexpected"},
        csrf_token,
    )
    assert unexpected_field.status_code == 400

    setup_response = _post_json(
        client,
        "accounts:totp-setup",
        {"password": PASSWORD},
        csrf_token,
    )
    assert setup_response.status_code == 201
    assert setup_response["Cache-Control"].find("no-store") >= 0


def test_totp_is_opt_in_even_for_super_admin() -> None:
    user = _create_user(role=UserRole.SUPER_ADMIN)
    client = Client()

    response = _login_with_password(client)

    assert response.status_code == 200
    assert response.json() == {"user": {"id": user.pk, "username": "operator"}}
    assert client.session["_auth_user_id"] == str(user.pk)


def test_totp_cannot_be_bypassed_through_django_admin_login(
    totp_encryption_key: None,
) -> None:
    user = _create_user(role=UserRole.SUPER_ADMIN)
    user.is_staff = True
    user.save(update_fields=["is_staff"])
    _enroll_user(user)
    user.refresh_from_db()
    code = generate_totp_code(
        decrypt_totp_secret(user.totp_secret_encrypted),
        user.totp_last_step + 1,
    )
    client = Client()
    credentials = {
        "username": user.username,
        "password": PASSWORD,
        "next": reverse("admin:index"),
    }

    login_page = client.get(reverse("admin:login"))
    assert login_page.status_code == 200
    assert b"Authenticator code" in login_page.content
    assert b"Recovery code" in login_page.content

    password_only = client.post(reverse("admin:login"), credentials)
    assert password_only.status_code == 200
    assert "_auth_user_id" not in client.session

    complete_login = client.post(
        reverse("admin:login"),
        {**credentials, "totp_code": code},
    )
    assert complete_login.status_code == 302
    assert client.session["_auth_user_id"] == str(user.pk)


def test_totp_login_requires_second_factor_and_rejects_reuse(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    _enroll_user(user)
    user.refresh_from_db()
    step = user.totp_last_step + 1
    code = generate_totp_code(decrypt_totp_secret(user.totp_secret_encrypted), step)
    client = Client()

    password_response = _login_with_password(client)
    assert password_response.status_code == 200
    assert password_response.json() == {"totpRequired": True}
    assert "_auth_user_id" not in client.session

    invalid_code = _post_json(client, "accounts:login-totp", {"code": "not-a-code"})
    assert invalid_code.status_code == 401
    success = _post_json(client, "accounts:login-totp", {"code": code})
    assert success.status_code == 200
    assert client.session["_auth_user_id"] == str(user.pk)
    assert AuditEvent.objects.filter(
        action="auth.login",
        actor_id=str(user.pk),
        details={"factor": "totp"},
    ).exists()

    _post_json(client, "accounts:logout", {})
    assert "_auth_user_id" not in client.session
    assert _login_with_password(client).json() == {"totpRequired": True}
    reused_code = _post_json(client, "accounts:login-totp", {"code": code})
    assert reused_code.status_code == 401
    assert "_auth_user_id" not in client.session


def test_totp_login_challenge_requires_csrf(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    _enroll_user(user)
    user.refresh_from_db()
    code = generate_totp_code(
        decrypt_totp_secret(user.totp_secret_encrypted),
        user.totp_last_step + 1,
    )
    client = Client(enforce_csrf_checks=True)
    csrf_token = client.get(reverse("accounts:csrf")).json()["csrfToken"]

    password_response = _post_json(
        client,
        "accounts:login",
        {"identifier": user.username, "password": PASSWORD},
        csrf_token,
    )
    assert password_response.json() == {"totpRequired": True}

    rejected = _post_json(client, "accounts:login-totp", {"code": code})
    assert rejected.status_code == 403
    verified = _post_json(
        client,
        "accounts:login-totp",
        {"code": code},
        csrf_token,
    )
    assert verified.status_code == 200
    assert client.session["_auth_user_id"] == str(user.pk)


def test_totp_login_challenge_expires(totp_encryption_key: None) -> None:
    user = _create_user()
    _enroll_user(user)
    client = Client()

    assert _login_with_password(client).json() == {"totpRequired": True}
    session = client.session
    session[TOTP_PENDING_EXPIRY_SESSION_KEY] = int(time.time()) - 1
    session.save()

    response = _post_json(client, "accounts:login-totp", {"code": "000000"})

    assert response.status_code == 401
    assert "_auth_user_id" not in client.session


def test_totp_login_limits_invalid_codes_and_accepts_recovery_once(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    _, recovery_codes = _enroll_user(user)
    client = Client()
    assert _login_with_password(client).json() == {"totpRequired": True}

    for _ in range(5):
        response = _post_json(
            client,
            "accounts:login-totp",
            {"code": "not-a-code"},
        )
        assert response.status_code == 401
    correct_code = _post_json(
        client,
        "accounts:login-totp",
        {"recoveryCode": recovery_codes[0]},
    )
    assert correct_code.status_code == 429


def test_recovery_code_completes_login_only_once(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    _, recovery_codes = _enroll_user(user)
    client = Client()

    assert _login_with_password(client).json() == {"totpRequired": True}
    success = _post_json(
        client,
        "accounts:login-totp",
        {"recoveryCode": recovery_codes[0]},
    )
    assert success.status_code == 200
    user.refresh_from_db()
    assert len(user.totp_recovery_code_hashes) == 7
    assert AuditEvent.objects.filter(
        action="auth.login",
        actor_id=str(user.pk),
        details={"factor": "recovery_code"},
    ).exists()

    _post_json(client, "accounts:logout", {})
    assert _login_with_password(client).json() == {"totpRequired": True}
    reused = _post_json(
        client,
        "accounts:login-totp",
        {"recoveryCode": recovery_codes[0]},
    )
    assert reused.status_code == 401


def test_user_can_disable_totp_with_password_and_valid_code(
    totp_encryption_key: None,
) -> None:
    user = _create_user()
    client, _ = _enroll_user(user)
    user.refresh_from_db()
    secret = decrypt_totp_secret(user.totp_secret_encrypted)
    code = generate_totp_code(secret, user.totp_last_step + 1)

    response = _post_json(
        client,
        "accounts:totp-disable",
        {"password": PASSWORD, "code": code},
    )

    assert response.status_code == 200
    assert response.json() == {"enabled": False}
    user.refresh_from_db()
    assert not user.totp_enabled
    assert user.totp_recovery_code_hashes == []
